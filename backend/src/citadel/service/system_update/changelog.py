# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Optional

import httpx
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.config import get_current_version, logger, settings
from .checker import _parse_oci_reference
from .model import SystemUpdateChangelog
from .semver import parse_semver

DEFAULT_GITHUB_REPO = "dataxera/citadel"
NOT_FOUND_CACHE_TTL_SECONDS = 300
GITHUB_API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "citadel-system-update",
}
_VERSION_HEADING_RE = re.compile(
    r"^##\s+\[?v?([^\s\]\)]+)\]?(?:\s*-\s*(.+))?$", re.MULTILINE
)


def resolve_github_repo(chart_oci: Optional[str] = None) -> str:
    """Derive GitHub 'owner/repo' from a GHCR OCI chart URL with default fallback."""
    oci_ref = chart_oci or settings.update_chart_oci
    if oci_ref:
        registry, repo_path = _parse_oci_reference(oci_ref)
        if registry == "ghcr.io":
            parts = [p for p in repo_path.split("/") if p]
            if len(parts) >= 2:
                return f"{parts[0]}/{parts[1]}"
    return DEFAULT_GITHUB_REPO


def extract_changelog_section(
    markdown: str, target_version: str
) -> tuple[str, Optional[str]]:
    """Extract the body and optional release date for target_version from CHANGELOG.md."""
    normalized = target_version.lstrip("v")
    matches = list(_VERSION_HEADING_RE.finditer(markdown))
    for idx, match in enumerate(matches):
        heading_ver = match.group(1).lstrip("v")
        if heading_ver != normalized:
            continue
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown)
        body = markdown[start:end].strip()
        raw_date = (match.group(2) or "").strip()
        release_date = raw_date if raw_date else None
        return body, release_date
    return "", None


def _serialize_cached_entry(row: SystemUpdateChangelog) -> dict[str, Any]:
    """Convert a SystemUpdateChangelog database row to the API response payload."""
    return {
        "version": row.version,
        "source": row.source,
        "title": row.title or f"v{row.version}",
        "body": row.body or "",
        "release_date": row.release_date,
        "html_url": row.html_url,
        "status": row.status,
        "error": None,
    }


def _is_cache_entry_fresh(row: SystemUpdateChangelog) -> bool:
    """Return True if a cached changelog row is still valid to serve."""
    if row.status == "ok":
        return True
    if row.status == "not_found" and row.fetched_at is not None:
        fetched = row.fetched_at
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - fetched).total_seconds()
        return age < NOT_FOUND_CACHE_TTL_SECONDS
    return False


async def _get_cached_changelog(
    session: Optional[AsyncSession],
    version: str,
    repo: str,
) -> Optional[dict[str, Any]]:
    """Retrieve a fresh cached changelog entry from the database."""
    if session is None:
        return None
    stmt = select(SystemUpdateChangelog).where(
        SystemUpdateChangelog.version == version,
        SystemUpdateChangelog.repo == repo,
    )
    row = (await session.exec(stmt)).first()
    if row is None or not _is_cache_entry_fresh(row):
        return None
    return _serialize_cached_entry(row)


async def _save_cached_changelog(
    session: Optional[AsyncSession],
    payload: dict[str, Any],
    repo: str,
) -> None:
    """Insert or update a fetched changelog entry in the database."""
    if session is None:
        return
    if payload.get("status") not in ("ok", "not_found"):
        return

    now = datetime.now(timezone.utc)
    stmt = select(SystemUpdateChangelog).where(
        SystemUpdateChangelog.version == payload["version"]
    )
    existing = (await session.exec(stmt)).first()
    if existing is None:
        existing = SystemUpdateChangelog(
            version=payload["version"],
            repo=repo,
            source=payload.get("source") or "none",
            title=payload.get("title"),
            body=payload.get("body") or "",
            release_date=payload.get("release_date"),
            html_url=payload.get("html_url"),
            status=payload["status"],
            fetched_at=now,
        )
        session.add(existing)
    else:
        existing.repo = repo
        existing.source = payload.get("source") or "none"
        existing.title = payload.get("title")
        existing.body = payload.get("body") or ""
        existing.release_date = payload.get("release_date")
        existing.html_url = payload.get("html_url")
        existing.status = payload["status"]
        existing.fetched_at = now
    await session.flush()


async def _fetch_github_release(
    http: httpx.AsyncClient, repo: str, version: str
) -> Optional[dict[str, Any]]:
    """Try fetching release notes for version from GitHub Releases API."""
    for tag in (f"v{version}", version):
        url = f"https://api.github.com/repos/{repo}/releases/tags/{tag}"
        resp = await http.get(url, headers=GITHUB_API_HEADERS)
        if resp.status_code == 404:
            continue
        resp.raise_for_status()
        data = resp.json()
        body = (data.get("body") or "").strip()
        if not body:
            continue
        published_at = data.get("published_at") or ""
        release_date = published_at.split("T", 1)[0] if published_at else None
        return {
            "version": version,
            "source": "github_release",
            "title": data.get("name") or f"v{version}",
            "body": body,
            "release_date": release_date,
            "html_url": data.get("html_url")
            or f"https://github.com/{repo}/releases/tag/{tag}",
            "status": "ok",
            "error": None,
        }
    return None


async def _fetch_changelog_md(
    http: httpx.AsyncClient, repo: str, version: str
) -> Optional[dict[str, Any]]:
    """Try extracting version notes from raw CHANGELOG.md on GitHub."""
    candidates = (
        (f"v{version}", f"https://github.com/{repo}/blob/v{version}/CHANGELOG.md"),
        (version, f"https://github.com/{repo}/blob/{version}/CHANGELOG.md"),
        ("main", f"https://github.com/{repo}/blob/main/CHANGELOG.md"),
    )
    for ref, html_url in candidates:
        raw_url = f"https://raw.githubusercontent.com/{repo}/{ref}/CHANGELOG.md"
        resp = await http.get(raw_url, headers={"User-Agent": "citadel-system-update"})
        if resp.status_code == 404:
            continue
        resp.raise_for_status()
        body, release_date = extract_changelog_section(resp.text, version)
        if body:
            return {
                "version": version,
                "source": "changelog_md",
                "title": f"v{version}",
                "body": body,
                "release_date": release_date,
                "html_url": html_url,
                "status": "ok",
                "error": None,
            }
    return None


def read_local_changelog(
    target_version: str,
    *,
    repo: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Read changelog notes for target_version from the bundled local CHANGELOG.md."""
    normalized = target_version.lstrip("v")
    resolved_repo = repo or resolve_github_repo()
    for candidate in (
        Path("/app/CHANGELOG.md"),
        Path(__file__).resolve().parents[5] / "CHANGELOG.md",
        Path("CHANGELOG.md"),
    ):
        if not candidate.is_file():
            continue
        try:
            markdown = candidate.read_text(encoding="utf-8")
        except OSError as exc:
            logger.debug(f"Unable to read local changelog {candidate}: {exc}")
            continue
        body, release_date = extract_changelog_section(markdown, normalized)
        if body:
            return {
                "version": normalized,
                "source": "local_changelog",
                "title": f"v{normalized}",
                "body": body,
                "release_date": release_date,
                "html_url": f"https://github.com/{resolved_repo}/blob/main/CHANGELOG.md",
                "status": "ok",
                "error": None,
            }
    return None


async def fetch_release_changelog(
    version: str,
    *,
    repo: Optional[str] = None,
    session: Optional[AsyncSession] = None,
) -> dict[str, Any]:
    """Return local CHANGELOG.md for current/older versions; fetch from GitHub and DB-cache for upcoming upgrades."""
    sv = parse_semver(version)
    resolved_version = sv.raw
    resolved_repo = repo or resolve_github_repo()

    try:
        current_sv = parse_semver(get_current_version())
        is_upcoming = sv > current_sv
    except ValueError:
        is_upcoming = True

    if not is_upcoming:
        local_entry = read_local_changelog(resolved_version, repo=resolved_repo)
        if local_entry is not None:
            return local_entry

    cached = await _get_cached_changelog(session, resolved_version, resolved_repo)
    if cached is not None:
        return cached

    if not settings.update_check_enabled:
        return {
            "version": resolved_version,
            "source": "none",
            "title": f"v{resolved_version}",
            "body": "",
            "release_date": None,
            "html_url": None,
            "status": "disabled",
            "error": None,
        }

    try:
        async with httpx.AsyncClient(
            timeout=10.0,
            follow_redirects=True,
        ) as http:
            release = await _fetch_github_release(http, resolved_repo, resolved_version)
            if release is not None:
                await _save_cached_changelog(session, release, resolved_repo)
                return release

            md_entry = await _fetch_changelog_md(http, resolved_repo, resolved_version)
            if md_entry is not None:
                await _save_cached_changelog(session, md_entry, resolved_repo)
                return md_entry

        not_found = {
            "version": resolved_version,
            "source": "none",
            "title": f"v{resolved_version}",
            "body": "",
            "release_date": None,
            "html_url": f"https://github.com/{resolved_repo}/releases",
            "status": "not_found",
            "error": None,
        }
        await _save_cached_changelog(session, not_found, resolved_repo)
        return not_found
    except (httpx.RequestError, httpx.HTTPStatusError) as exc:
        logger.info(
            f"Unable to fetch GitHub changelog for v{resolved_version}: {exc}"
        )
        return {
            "version": resolved_version,
            "source": "none",
            "title": f"v{resolved_version}",
            "body": "",
            "release_date": None,
            "html_url": f"https://github.com/{resolved_repo}/releases",
            "status": "offline",
            "error": str(exc),
        }
