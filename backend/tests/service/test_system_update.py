# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from citadel.config import settings
from citadel.fw.auth.model import User


def test_semver_parsing_and_ordering():
    """SemVer 2.0.0 parser orders alpha < beta < patch < rc < stable and numeric pre-releases."""
    from citadel.service.system_update.semver import parse_semver

    v_alpha = parse_semver("v0.2.1-alpha.20261205120000")
    v_beta = parse_semver("0.2.1-beta.1")
    v_rc2 = parse_semver("0.2.1-rc.2")
    v_rc10 = parse_semver("0.2.1-rc.10")
    v_patch = parse_semver("0.2.1-patch.1")
    v_ga = parse_semver("0.2.1")
    v_next = parse_semver("0.2.2")

    assert v_alpha < v_beta < v_patch < v_rc2 < v_rc10 < v_ga < v_next


def test_channel_filtering_with_intermediate_patches():
    """Tiered channels filter pre-releases and suffixed intermediate non-GA patches."""
    from citadel.service.system_update.semver import is_version_eligible_for_channel

    # GA release
    assert is_version_eligible_for_channel("0.2.1", "stable")
    assert is_version_eligible_for_channel("0.2.1", "rc")
    assert is_version_eligible_for_channel("0.2.1", "beta")
    assert is_version_eligible_for_channel("0.2.1", "alpha")

    # RC build
    assert not is_version_eligible_for_channel("0.2.1-rc.1", "stable")
    assert is_version_eligible_for_channel("0.2.1-rc.1", "rc")
    assert is_version_eligible_for_channel("0.2.1-rc.1", "beta")
    assert is_version_eligible_for_channel("0.2.1-rc.1", "alpha")

    # Beta build
    assert not is_version_eligible_for_channel("0.2.1-beta.1", "stable")
    assert not is_version_eligible_for_channel("0.2.1-beta.1", "rc")
    assert is_version_eligible_for_channel("0.2.1-beta.1", "beta")
    assert is_version_eligible_for_channel("0.2.1-beta.1", "alpha")

    # Alpha / intermediate patch / hotfix suffixed builds
    assert not is_version_eligible_for_channel("0.2.1-alpha.123", "beta")
    assert is_version_eligible_for_channel("0.2.1-alpha.123", "alpha")
    assert not is_version_eligible_for_channel("0.2.1-patch.1", "stable")
    assert is_version_eligible_for_channel("0.2.1-patch.1", "alpha")


@pytest.mark.asyncio
async def test_checker_disabled_makes_no_network_calls():
    """Airgapped mode with update_check_enabled=False performs zero HTTP requests."""
    from citadel.service.system_update.checker import check_latest_release

    with (
        patch.object(settings, "update_check_enabled", False),
        patch("citadel.service.system_update.checker.httpx.AsyncClient") as mock_client,
    ):
        result = await check_latest_release(current_version="0.2.0", channel="stable", force=True)

    mock_client.assert_not_called()
    assert result["check_status"] == "disabled"
    assert result["update_available"] is False


@pytest.mark.asyncio
async def test_checker_oci_finds_newer_stable_release():
    """OCI checker lists tags from GHCR, filters by channel, and picks highest SemVer."""
    from citadel.service.system_update.checker import check_latest_release

    async def fake_get(url, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = MagicMock()
        if "ghcr.io/token" in url:
            resp.json.return_value = {"token": "anon-token"}
        elif "/tags/list" in url:
            resp.json.return_value = {
                "tags": [
                    "0.1.9",
                    "0.2.0",
                    "0.2.1",
                    "0.2.2",
                    "0.2.3-alpha.20261205",
                    "0.2.3-rc.1",
                    "latest",
                ]
            }
        return resp

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.side_effect = fake_get

    with (
        patch.object(settings, "update_check_enabled", True),
        patch.object(settings, "update_chart_oci", "oci://ghcr.io/dataxera/citadel/charts/citadel"),
        patch("citadel.service.system_update.checker._get_cached_check", AsyncMock(return_value=None)),
        patch("citadel.service.system_update.checker._set_cached_check", AsyncMock()),
        patch("citadel.service.system_update.checker.httpx.AsyncClient", return_value=mock_http),
    ):
        result = await check_latest_release(current_version="0.2.0", channel="stable", force=True)

    assert result["check_status"] == "ok"
    assert result["update_available"] is True
    assert result["latest_release"]["version"] == "0.2.2"
    assert result["latest_release"]["channel"] == "stable"
    assert [rel["version"] for rel in result["available_releases"]] == ["0.2.2", "0.2.1"]


@pytest.mark.asyncio
async def test_checker_oci_internal_airgapped_mirror():
    """OCI checker works against internal airgapped OCI mirrors (e.g., Harbor)."""
    from citadel.service.system_update.checker import check_latest_release

    async def fake_get(url, **kwargs):
        assert "harbor.internal" in url
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = MagicMock()
        resp.json.return_value = {"tags": ["0.2.0", "0.2.1-rc.1", "0.2.1"]}
        return resp

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.side_effect = fake_get

    with (
        patch.object(settings, "update_check_enabled", True),
        patch.object(settings, "update_chart_oci", "oci://harbor.internal/citadel/charts/citadel"),
        patch("citadel.service.system_update.checker._get_cached_check", AsyncMock(return_value=None)),
        patch("citadel.service.system_update.checker._set_cached_check", AsyncMock()),
        patch("citadel.service.system_update.checker.httpx.AsyncClient", return_value=mock_http),
    ):
        result = await check_latest_release(current_version="0.2.0", channel="rc", force=True)

    assert result["check_status"] == "ok"
    assert result["update_available"] is True
    assert result["latest_release"]["version"] == "0.2.1"


@pytest.mark.asyncio
async def test_checker_network_error_returns_offline_gracefully():
    """Network errors/timeouts return check_status='offline' without raising."""
    from citadel.service.system_update.checker import check_latest_release

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.side_effect = httpx.ConnectError("DNS resolution failed")

    with (
        patch.object(settings, "update_check_enabled", True),
        patch("citadel.service.system_update.checker._get_cached_check", AsyncMock(return_value=None)),
        patch("citadel.service.system_update.checker._set_cached_check", AsyncMock()),
        patch("citadel.service.system_update.checker.httpx.AsyncClient", return_value=mock_http),
    ):
        result = await check_latest_release(current_version="0.2.0", channel="stable", force=True)

    assert result["check_status"] == "offline"
    assert result["update_available"] is False
    assert "DNS" in (result.get("error") or "")


def test_api_status_and_force_check(client: TestClient):
    """GET /status returns version metadata; POST /_check forces a release check; PUT /settings is removed."""
    status_payload = {
        "check_status": "ok",
        "update_available": False,
        "latest_release": None,
        "available_releases": [],
        "checked_at": "2026-12-05T15:00:00Z",
        "error": None,
    }
    force_check_payload = {
        "check_status": "ok",
        "update_available": True,
        "latest_release": {
            "version": "0.2.1",
            "tag_name": "0.2.1",
            "channel": "stable",
            "prerelease": False,
            "chart_verified": True,
        },
        "available_releases": [
            {
                "version": "0.2.1",
                "tag_name": "0.2.1",
                "channel": "stable",
                "prerelease": False,
                "chart_verified": True,
            }
        ],
        "checked_at": "2026-12-05T15:05:00Z",
        "error": None,
    }
    mock_check = AsyncMock(side_effect=[status_payload, force_check_payload])

    with (
        patch("citadel.service.system_update.router.check_latest_release", mock_check),
        patch("citadel.service.system_update.router.check_rate_limit", AsyncMock(return_value=True)),
    ):
        resp = client.get("/api/v1/system/updates/status")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["current_version"]
        assert data["deployment_mode"] in ("helm", "standalone")
        assert "channel" not in data["config"]

        # Force check triggers check_latest_release with force=True
        check_resp = client.post("/api/v1/system/updates/_check")
        assert check_resp.status_code == 200, check_resp.text
        check_data = check_resp.json()["data"]
        assert check_data["update_available"] is True
        assert check_data["latest_release"]["version"] == "0.2.1"
        assert mock_check.await_args_list[1].kwargs["force"] is True

        # Channel settings endpoint is removed
        put_resp = client.put("/api/v1/system/updates/settings", json={"channel": "rc"})
        assert put_resp.status_code in (404, 405)

    # Rate-limited force check returns 429
    with patch("citadel.service.system_update.router.check_rate_limit", AsyncMock(return_value=False)):
        limited_resp = client.post("/api/v1/system/updates/_check")
        assert limited_resp.status_code == 429


def test_api_superadmin_required_when_auth_enabled(client: TestClient):
    """Non-superadmin users get 403 on mutating/admin update endpoints."""
    from citadel.app import app as fastapi_app
    from citadel.fw.auth import verify_token

    non_admin = User(id=99, name="viewer", title="Viewer", email="v@example.com", is_superadmin=False)
    super_admin = User(id=1, name="admin", title="Admin", email="a@example.com", is_superadmin=True)

    async def _allow_token():
        return None

    fastapi_app.dependency_overrides[verify_token] = _allow_token
    try:
        with (
            patch.object(settings, "enable_auth", True),
            patch("citadel.service.system_update.router.get_current_user", AsyncMock(return_value=non_admin)),
        ):
            for method, path, body in [
                ("POST", "/api/v1/system/updates/_check", None),
                ("POST", "/api/v1/system/updates/_upgrade", {"target_version": "0.2.1"}),
                ("GET", "/api/v1/system/updates/jobs/citadel-upgrade-1/logs", None),
            ]:
                resp = client.request(method, path, json=body)
                assert resp.status_code == 403, f"{method} {path} returned {resp.status_code}"

        with (
            patch.object(settings, "enable_auth", True),
            patch("citadel.service.system_update.router.get_current_user", AsyncMock(return_value=super_admin)),
            patch("citadel.service.system_update.router.check_rate_limit", AsyncMock(return_value=True)),
            patch(
                "citadel.service.system_update.router.check_latest_release",
                AsyncMock(
                    return_value={
                        "check_status": "ok",
                        "update_available": False,
                        "latest_release": None,
                        "available_releases": [],
                        "checked_at": "2026-12-05T15:00:00Z",
                        "error": None,
                    }
                ),
            ),
        ):
            resp = client.post("/api/v1/system/updates/_check")
            assert resp.status_code == 200, resp.text
    finally:
        fastapi_app.dependency_overrides.pop(verify_token, None)


def test_upgrade_standalone_rejected_and_helm_spawns_job(client: TestClient):
    """Standalone mode rejects in-cluster upgrade; Helm mode creates detached batch/v1 Job."""
    with (
        patch.object(settings, "helm_release_name", None),
        patch.object(settings, "helm_namespace", None),
    ):
        resp = client.post("/api/v1/system/updates/_upgrade", json={"target_version": "0.2.1"})
        assert resp.status_code == 400

    mock_batch_api = MagicMock()
    mock_batch_api.list_namespaced_job.return_value = SimpleNamespace(items=[])
    mock_batch_api.create_namespaced_job.return_value = SimpleNamespace(
        metadata=SimpleNamespace(name="citadel-upgrade-0-2-1-12345")
    )

    with (
        patch.object(settings, "helm_release_name", "citadel"),
        patch.object(settings, "helm_namespace", "citadel-ns"),
        patch.object(settings, "service_account", "citadel-sa"),
        patch("citadel.service.system_update.upgrader.k8s_config.load_incluster_config"),
        patch("citadel.service.system_update.upgrader.k8s_client.BatchV1Api", return_value=mock_batch_api),
        patch("citadel.service.system_update.upgrader._acquire_upgrade_lock", AsyncMock(return_value=True)),
        patch("citadel.service.system_update.upgrader._release_upgrade_lock", AsyncMock()),
        patch("citadel.service.system_update.router.is_chart_version_available", AsyncMock(return_value=True)),
    ):
        resp = client.post("/api/v1/system/updates/_upgrade", json={"target_version": "0.2.1"})
        assert resp.status_code == 200, resp.text
        record = resp.json()["data"]
        assert record["target_version"] == "0.2.1"
        assert record["status"] == "running"
        assert record["job_name"].startswith("citadel-upgrade-")
        mock_batch_api.create_namespaced_job.assert_called_once()
        created_job = mock_batch_api.create_namespaced_job.call_args.kwargs["body"]
        container_cmd = " ".join(created_job.spec.template.spec.containers[0].args)
        assert "helm upgrade" in container_cmd
        assert "--reuse-values" in container_cmd
        assert "0.2.1" in container_cmd


@pytest.mark.asyncio
async def test_celery_task_checks_only_never_auto_upgrades(client: TestClient):
    """Scheduled Celery task only checks versions and reconciles jobs; never launches upgrades."""
    from citadel.tasks.system_update import run_check_for_updates

    with (
        patch("citadel.tasks.system_update.check_latest_release", AsyncMock(return_value={"check_status": "ok", "update_available": True})) as mock_check,
        patch("citadel.tasks.system_update.reconcile_running_upgrades", AsyncMock()) as mock_reconcile,
    ):
        await run_check_for_updates()

    mock_check.assert_awaited_once()
    mock_reconcile.assert_awaited_once()


def test_resolve_github_repo_from_oci():
    """Derives GitHub owner/repo from GHCR OCI chart URL with fallback."""
    from citadel.service.system_update.changelog import resolve_github_repo

    assert resolve_github_repo("oci://ghcr.io/dataxera/citadel/charts/citadel") == "dataxera/citadel"
    assert resolve_github_repo("oci://ghcr.io/acme/my-app/charts/app") == "acme/my-app"
    assert resolve_github_repo("oci://harbor.internal/citadel/charts/citadel") == "dataxera/citadel"


def test_extract_changelog_section_from_markdown():
    """Extracts the matching version section and release date from Keep-a-Changelog markdown."""
    from citadel.service.system_update.changelog import extract_changelog_section

    md = (
        "# Changelog\n\n"
        "## [0.5.1-alpha] - Unreleased\n\n"
        "### Added\n- New VPN feature.\n\n"
        "## [0.5.0] - 2026-12-23\n\n"
        "### Breaking Changes\n- Cluster-level FDB operator.\n\n"
        "### Added\n- Global backup service.\n\n"
        "## [0.4.0] - 2026-12-01\n\n"
        "### Fixed\n- Older fix.\n"
    )

    body, release_date = extract_changelog_section(md, "0.5.0")
    assert release_date == "2026-12-23"
    assert "Cluster-level FDB operator." in body
    assert "Global backup service." in body
    assert "New VPN feature." not in body
    assert "Older fix." not in body

    body_alpha, date_alpha = extract_changelog_section(md, "0.5.1-alpha")
    assert date_alpha == "Unreleased"
    assert "New VPN feature." in body_alpha

    missing_body, missing_date = extract_changelog_section(md, "9.9.9")
    assert missing_body == ""
    assert missing_date is None


@pytest.mark.asyncio
async def test_fetch_changelog_disabled_makes_no_network_calls():
    """Airgapped mode with update_check_enabled=False performs zero HTTP calls."""
    from citadel.service.system_update.changelog import fetch_release_changelog

    with (
        patch.object(settings, "update_check_enabled", False),
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.4.0"),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient") as mock_client,
    ):
        result = await fetch_release_changelog("0.5.0")

    mock_client.assert_not_called()
    assert result["status"] == "disabled"
    assert result["source"] == "none"
    assert result["body"] == ""


@pytest.mark.asyncio
async def test_fetch_changelog_from_github_release():
    """Fetches release notes from GitHub Releases API when available."""
    from citadel.service.system_update.changelog import fetch_release_changelog

    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "name": "Citadel v0.5.0",
        "body": "### Added\n- Awesome feature",
        "published_at": "2026-12-23T10:00:00Z",
        "html_url": "https://github.com/dataxera/citadel/releases/tag/v0.5.0",
    }

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.return_value = resp

    with (
        patch.object(settings, "update_check_enabled", True),
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.4.0"),
        patch("citadel.service.system_update.changelog._get_cached_changelog", AsyncMock(return_value=None)),
        patch("citadel.service.system_update.changelog._save_cached_changelog", AsyncMock()),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient", return_value=mock_http),
    ):
        result = await fetch_release_changelog("0.5.0")

    assert result["status"] == "ok"
    assert result["source"] == "github_release"
    assert result["version"] == "0.5.0"
    assert result["title"] == "Citadel v0.5.0"
    assert result["release_date"] == "2026-12-23"
    assert "Awesome feature" in result["body"]
    assert result["html_url"] == "https://github.com/dataxera/citadel/releases/tag/v0.5.0"


@pytest.mark.asyncio
async def test_fetch_changelog_falls_back_to_changelog_md():
    """Falls back to raw CHANGELOG.md on GitHub when no GitHub Release exists."""
    from citadel.service.system_update.changelog import fetch_release_changelog

    async def fake_get(url, **kwargs):
        resp = MagicMock()
        if "api.github.com" in url:
            resp.status_code = 404
        elif "/v0.5.0/CHANGELOG.md" in url:
            resp.status_code = 200
            resp.text = "## [0.5.0] - 2026-12-23\n\n### Added\n- From CHANGELOG.md\n"
        else:
            resp.status_code = 404
        return resp

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.side_effect = fake_get

    with (
        patch.object(settings, "update_check_enabled", True),
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.4.0"),
        patch("citadel.service.system_update.changelog._get_cached_changelog", AsyncMock(return_value=None)),
        patch("citadel.service.system_update.changelog._save_cached_changelog", AsyncMock()),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient", return_value=mock_http),
    ):
        result = await fetch_release_changelog("v0.5.0")

    assert result["status"] == "ok"
    assert result["source"] == "changelog_md"
    assert result["version"] == "0.5.0"
    assert result["release_date"] == "2026-12-23"
    assert "From CHANGELOG.md" in result["body"]


@pytest.mark.asyncio
async def test_fetch_changelog_offline_returns_gracefully():
    """Network errors when contacting GitHub return status='offline' without raising."""
    from citadel.service.system_update.changelog import fetch_release_changelog

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.side_effect = httpx.ConnectError("GitHub unreachable")

    with (
        patch.object(settings, "update_check_enabled", True),
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.4.0"),
        patch("citadel.service.system_update.changelog._get_cached_changelog", AsyncMock(return_value=None)),
        patch("citadel.service.system_update.changelog._save_cached_changelog", AsyncMock()),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient", return_value=mock_http),
    ):
        result = await fetch_release_changelog("0.5.0")

    assert result["status"] == "offline"
    assert result["source"] == "none"
    assert "GitHub unreachable" in (result.get("error") or "")


def test_api_changelog_endpoint_and_validation(client: TestClient):
    """GET /changelog returns fetched changelog and rejects invalid semver versions."""
    mock_fetch = AsyncMock(
        return_value={
            "version": "0.5.0",
            "source": "github_release",
            "title": "v0.5.0",
            "body": "### Added\n- Feature X",
            "release_date": "2026-12-23",
            "html_url": "https://github.com/dataxera/citadel/releases/tag/v0.5.0",
            "status": "ok",
            "error": None,
        }
    )

    with patch("citadel.service.system_update.router.fetch_release_changelog", mock_fetch):
        resp = client.get("/api/v1/system/updates/changelog?version=0.5.0")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["version"] == "0.5.0"
        assert data["source"] == "github_release"
        assert "Feature X" in data["body"]
        assert mock_fetch.await_args.args == ("0.5.0",)
        assert "session" in mock_fetch.await_args.kwargs

    bad_resp = client.get("/api/v1/system/updates/changelog?version=../../etc/passwd")
    assert bad_resp.status_code == 400


def test_api_changelog_caches_in_database(client: TestClient):
    """GET /changelog persists fetched GitHub changelog in DB and serves subsequent requests from cache."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "name": "Citadel v0.5.0",
        "body": "### Added\n- Cached in database",
        "published_at": "2026-12-23T10:00:00Z",
        "html_url": "https://github.com/dataxera/citadel/releases/tag/v0.5.0",
    }

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.return_value = resp

    with (
        patch.object(settings, "update_check_enabled", True),
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.4.0"),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient", return_value=mock_http),
    ):
        first = client.get("/api/v1/system/updates/changelog?version=0.5.0")
        assert first.status_code == 200, first.text
        assert first.json()["data"]["status"] == "ok"
        assert "Cached in database" in first.json()["data"]["body"]
        assert mock_http.get.await_count == 1

        # Second call should serve directly from DB without hitting GitHub again
        second = client.get("/api/v1/system/updates/changelog?version=0.5.0")
        assert second.status_code == 200, second.text
        assert second.json()["data"]["status"] == "ok"
        assert "Cached in database" in second.json()["data"]["body"]
        assert mock_http.get.await_count == 1


def test_api_changelog_serves_db_cache_when_airgapped(client: TestClient):
    """When update_check_enabled=False, previously DB-cached changelog is still returned without HTTP calls."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "name": "Citadel v0.5.1",
        "body": "### Fixed\n- Previously cached release note",
        "published_at": "2026-12-28T10:00:00Z",
        "html_url": "https://github.com/dataxera/citadel/releases/tag/v0.5.1",
    }

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.__aexit__.return_value = False
    mock_http.get.return_value = resp

    with (
        patch.object(settings, "update_check_enabled", True),
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.4.0"),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient", return_value=mock_http),
    ):
        first = client.get("/api/v1/system/updates/changelog?version=0.5.1")
        assert first.status_code == 200, first.text
        assert mock_http.get.await_count == 1

    with (
        patch.object(settings, "update_check_enabled", False),
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.4.0"),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient") as disabled_client,
    ):
        second = client.get("/api/v1/system/updates/changelog?version=0.5.1")
        assert second.status_code == 200, second.text
        assert second.json()["data"]["status"] == "ok"
        assert "Previously cached release note" in second.json()["data"]["body"]
        disabled_client.assert_not_called()


@pytest.mark.asyncio
async def test_fetch_changelog_uses_local_file_for_current_version():
    """Current and older versions read the bundled local CHANGELOG.md without calling GitHub."""
    from citadel.service.system_update.changelog import fetch_release_changelog

    with (
        patch("citadel.service.system_update.changelog.get_current_version", return_value="0.5.0"),
        patch("citadel.service.system_update.changelog.httpx.AsyncClient") as mock_client,
    ):
        result = await fetch_release_changelog("0.5.0")

    mock_client.assert_not_called()
    assert result["status"] == "ok"
    assert result["source"] == "local_changelog"
    assert result["version"] == "0.5.0"
    assert result["body"]
