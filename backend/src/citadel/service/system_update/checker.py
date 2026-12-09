# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import json
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
import redis.asyncio as aioredis

from citadel.config import get_current_version, logger, settings
from .semver import (
    classify_release_channel,
    is_version_eligible_for_channel,
    parse_semver,
)

CACHE_KEY_PREFIX = "citadel:system_update:latest"
RATE_LIMIT_KEY = "citadel:system_update:check_ratelimit"
MANUAL_CHECK_COOLDOWN_SECONDS = 60


def _cache_key(channel: str) -> str:
    return f"{CACHE_KEY_PREFIX}:{channel}"


async def _get_cached_check(channel: str) -> Optional[dict[str, Any]]:
    """Retrieve cached version check payload from Redis."""
    try:
        client = aioredis.from_url(settings.celery_broker_url, decode_responses=True)
        try:
            raw = await client.get(_cache_key(channel))
            return json.loads(raw) if raw else None
        finally:
            await client.aclose()
    except Exception as exc:
        logger.debug(f"Redis cache read skipped for system update check: {exc}")
        return None


async def get_cached_release_check(
    channel: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Return cached release check payload without making network requests."""
    if not settings.update_check_enabled:
        return None
    resolved_channel = channel or settings.update_channel
    return await _get_cached_check(resolved_channel)


async def _set_cached_check(channel: str, payload: dict[str, Any]) -> None:
    """Store version check payload in Redis with configured TTL."""
    try:
        client = aioredis.from_url(settings.celery_broker_url, decode_responses=True)
        try:
            await client.setex(
                _cache_key(channel),
                settings.update_check_interval_seconds,
                json.dumps(payload),
            )
        finally:
            await client.aclose()
    except Exception as exc:
        logger.debug(f"Redis cache write skipped for system update check: {exc}")


async def check_rate_limit() -> bool:
    """Return True if a manual check is allowed, False if still within cooldown."""
    try:
        client = aioredis.from_url(settings.celery_broker_url, decode_responses=True)
        try:
            acquired = await client.set(
                RATE_LIMIT_KEY, "1", ex=MANUAL_CHECK_COOLDOWN_SECONDS, nx=True
            )
            return bool(acquired)
        finally:
            await client.aclose()
    except Exception:
        return True


def _parse_oci_reference(chart_oci: str) -> tuple[str, str]:
    """Split 'oci://registry/repo/chart' into (registry_host, repository_path)."""
    stripped = chart_oci.removeprefix("oci://")
    parsed = urlparse(f"https://{stripped}")
    registry = parsed.netloc
    repo_path = parsed.path.lstrip("/")
    return registry, repo_path


def _extract_auth_param(header: str, key: str) -> Optional[str]:
    """Extract a quoted key=\"value\" parameter from a WWW-Authenticate header."""
    marker = f'{key}="'
    idx = header.find(marker)
    if idx == -1:
        return None
    start = idx + len(marker)
    end = header.find('"', start)
    return header[start:end] if end != -1 else None


async def _fetch_oci_tags(http: httpx.AsyncClient, chart_oci: str) -> set[str]:
    """Fetch available Helm chart tags from an OCI Distribution v2 registry."""
    registry, repo_path = _parse_oci_reference(chart_oci)
    headers: dict[str, str] = {"Accept": "application/json"}

    if registry == "ghcr.io":
        token_resp = await http.get(
            f"https://ghcr.io/token?scope=repository:{repo_path}:pull"
        )
        token_resp.raise_for_status()
        token = token_resp.json().get("token")
        if token:
            headers["Authorization"] = f"Bearer {token}"

    tags_url = f"https://{registry}/v2/{repo_path}/tags/list"
    tags_resp = await http.get(tags_url, headers=headers)
    if tags_resp.status_code == 401 and "www-authenticate" in tags_resp.headers:
        auth_header = tags_resp.headers["www-authenticate"]
        realm = _extract_auth_param(auth_header, "realm")
        service = _extract_auth_param(auth_header, "service")
        scope = _extract_auth_param(auth_header, "scope") or f"repository:{repo_path}:pull"
        if realm:
            params = {"scope": scope}
            if service:
                params["service"] = service
            t_resp = await http.get(realm, params=params)
            t_resp.raise_for_status()
            token = t_resp.json().get("token") or t_resp.json().get("access_token")
            if token:
                headers["Authorization"] = f"Bearer {token}"
                tags_resp = await http.get(tags_url, headers=headers)

    tags_resp.raise_for_status()
    return set(tags_resp.json().get("tags") or [])


async def is_chart_version_available(target_version: str) -> bool:
    """Verify whether target_version exists in the configured OCI chart registry."""
    if not settings.update_check_enabled:
        return True
    try:
        async with httpx.AsyncClient(
            timeout=10.0,
            verify=not settings.update_oci_insecure,
        ) as http:
            tags = await _fetch_oci_tags(http, settings.update_chart_oci)
            return target_version.lstrip("v") in tags
    except Exception as exc:
        logger.warning(f"Unable to verify OCI chart tag {target_version}: {exc}")
        return False


async def _check_oci_registry(
    http: httpx.AsyncClient, current_sv, channel: str
) -> dict[str, Any]:
    """Query the configured OCI Helm chart registry for eligible releases."""
    tags = await _fetch_oci_tags(http, settings.update_chart_oci)
    eligible: list[tuple[Any, dict[str, Any]]] = []
    for tag in tags:
        try:
            sv = parse_semver(tag)
        except ValueError:
            continue
        if not is_version_eligible_for_channel(sv.raw, channel):
            continue
        tier = classify_release_channel(sv.raw)
        eligible.append(
            (
                sv,
                {
                    "version": sv.raw,
                    "tag_name": tag,
                    "channel": tier,
                    "prerelease": sv.prerelease is not None,
                    "chart_verified": True,
                },
            )
        )

    eligible.sort(key=lambda item: item[0], reverse=True)
    newer = [entry for sv, entry in eligible if sv > current_sv]
    update_available = bool(newer)

    return {
        "check_status": "ok",
        "update_available": update_available,
        "latest_release": newer[0] if newer else None,
        "available_releases": [entry for _, entry in eligible[:10]],
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "error": None,
    }


async def check_latest_release(
    *,
    current_version: Optional[str] = None,
    channel: Optional[str] = None,
    force: bool = False,
) -> dict[str, Any]:
    """Check the OCI Helm chart registry for newer Citadel releases."""
    resolved_version = (current_version or get_current_version()).lstrip("v")
    resolved_channel = channel or settings.update_channel

    if not settings.update_check_enabled:
        return {
            "check_status": "disabled",
            "update_available": False,
            "latest_release": None,
            "available_releases": [],
            "checked_at": None,
            "error": None,
        }

    if not force:
        cached = await _get_cached_check(resolved_channel)
        if cached is not None:
            return cached

    try:
        current_sv = parse_semver(resolved_version)
    except ValueError:
        current_sv = parse_semver("0.0.0")

    try:
        async with httpx.AsyncClient(
            timeout=10.0,
            verify=not settings.update_oci_insecure,
        ) as http:
            result = await _check_oci_registry(http, current_sv, resolved_channel)
        await _set_cached_check(resolved_channel, result)
        return result
    except (httpx.RequestError, httpx.HTTPStatusError) as exc:
        logger.info(f"OCI update check unreachable (offline/airgapped): {exc}")
        return {
            "check_status": "offline",
            "update_available": False,
            "latest_release": None,
            "available_releases": [],
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "error": str(exc),
        }
