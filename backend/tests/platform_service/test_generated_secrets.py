# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import jinja2
import pytest
from cryptography.fernet import Fernet

from citadel.config import Settings, validate_required_secrets
from citadel.crypto import encrypt_password
from citadel.fw.util import generate_alphanumeric_secret
from citadel.platform_service.doris.model import DorisPlatform
from citadel.platform_service.doris.service import DorisPlatformService
from citadel.platform_service.nifi.model import NifiPlatform
from citadel.platform_service.nifi.service import NifiPlatformService
from citadel.platform_service.trino.model import TrinoPlatform
from citadel.platform_service.trino.service import TrinoPlatformService
from citadel.platform_service.trino.state import TrinoState


def test_generate_alphanumeric_secret():
    """Alphanumeric secret generator produces unique strings of the requested length."""
    s1 = generate_alphanumeric_secret(32)
    s2 = generate_alphanumeric_secret(32)
    assert len(s1) == 32
    assert s1.isalnum()
    assert s1 != s2
    with pytest.raises(ValueError):
        generate_alphanumeric_secret(4)


def test_validate_required_secrets_rejects_missing_and_insecure():
    """Startup secret validator rejects missing, short, placeholder, or invalid keys."""
    valid_fernet = Fernet.generate_key().decode("utf-8")
    valid_jwt = "a" * 40

    # Valid configuration passes
    validate_required_secrets(Settings(jwt_secret=valid_jwt, fernet_key=valid_fernet))

    # Missing/empty JWT secret
    with pytest.raises(RuntimeError, match="CITADEL_JWT_SECRET"):
        validate_required_secrets(Settings(jwt_secret="", fernet_key=valid_fernet))

    # Placeholder JWT secret
    with pytest.raises(RuntimeError, match="insecure default"):
        validate_required_secrets(
            Settings(jwt_secret="unsafe-secret-key-change-me", fernet_key=valid_fernet)
        )
    with pytest.raises(RuntimeError, match="insecure default"):
        validate_required_secrets(
            Settings(
                jwt_secret="unsafe-jwt-secret-key-that-is-at-least-32-bytes-long",
                fernet_key=valid_fernet,
            )
        )

    # Short JWT secret
    with pytest.raises(RuntimeError, match="at least 32"):
        validate_required_secrets(Settings(jwt_secret="short", fernet_key=valid_fernet))

    # Missing Fernet key
    with pytest.raises(RuntimeError, match="CITADEL_FERNET_KEY"):
        validate_required_secrets(Settings(jwt_secret=valid_jwt, fernet_key=None))

    # Invalid Fernet key
    with pytest.raises(RuntimeError, match="invalid"):
        validate_required_secrets(Settings(jwt_secret=valid_jwt, fernet_key="not-a-valid-key"))


def test_secret_fields_are_internal_and_redacted():
    """Newly added secret fields are registered as internal and redacted."""
    assert "admin_password" in NifiPlatformService.internal_fields()
    assert "admin_password" in NifiPlatformService.hidden_fields()
    assert "admin_password" in NifiPlatformService.redacted_fields()
    assert "sensitive_props_key" in NifiPlatformService.internal_fields()
    assert "sensitive_props_key" in NifiPlatformService.redacted_fields()

    assert "jks_password" in TrinoPlatformService.internal_fields()
    assert "jks_password" in TrinoPlatformService.redacted_fields()

    assert "jks_password" in DorisPlatformService.internal_fields()
    assert "pkcs12_password" in DorisPlatformService.internal_fields()
    assert "jks_password" in DorisPlatformService.redacted_fields()
    assert "pkcs12_password" in DorisPlatformService.redacted_fields()


@pytest.mark.asyncio
async def test_nifi_deploy_generates_and_persists_secrets(test_project):
    """NiFi deploy generates encrypted admin_password and sensitive_props_key when missing."""
    model = NifiPlatform(
        name="nifi-sec",
        title="NiFi Sec",
        project_id=test_project["id"],
        sensitive_props_key=None,
        admin_password=None,
    )
    session = MagicMock()
    session.flush = AsyncMock()
    svc = NifiPlatformService(request=MagicMock(), session=session)

    with patch(
        "citadel.platform_service.base.PlatformService.deploy",
        new_callable=AsyncMock,
    ):
        await svc.deploy(model)

    assert model.sensitive_props_key is not None
    assert model.admin_password is not None
    assert "thisIsABadSensitiveKeyPassword" not in model.sensitive_props_key
    assert "admin-password-123" not in model.admin_password
    session.add.assert_called_once_with(model)
    session.flush.assert_awaited_once()


def test_nifi_template_has_no_hardcoded_admin_password():
    """NiFi application template renders dynamic admin_password, never admin-password-123."""
    tpl_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "citadel"
        / "platform_service"
        / "nifi"
        / "templates"
        / "10-application.yml.j2"
    )
    content = tpl_path.read_text(encoding="utf-8")
    assert "admin-password-123" not in content
    assert '{{ admin_password }}' in content


@pytest.mark.asyncio
async def test_trino_state_no_hardcoded_admin_fallback():
    """TrinoState.get() does not fall back to literal 'admin' when admin_password is missing."""
    model = TrinoPlatform(
        name="trino-sec",
        title="Trino Sec",
        project_id=1,
        database_source_ids=[1],
        admin_password=None,
    )
    svc = MagicMock()
    state_handler = TrinoState(model, svc)
    with patch(
        "citadel.platform_service.base.DefaultPlatformState.get",
        new_callable=AsyncMock,
        return_value={"status": "online"},
    ):
        result = await state_handler.get()
    assert result["db_pass"] is None


@pytest.mark.asyncio
async def test_trino_deploy_generates_and_persists_jks_password(test_project):
    """Trino deploy generates encrypted admin_password and jks_password when missing."""
    model = TrinoPlatform(
        name="trino-sec",
        title="Trino Sec",
        project_id=test_project["id"],
        database_source_ids=[1],
        admin_password=None,
        jks_password=None,
    )
    session = MagicMock()
    session.flush = AsyncMock()
    svc = TrinoPlatformService(request=MagicMock(), session=session)

    with patch(
        "citadel.platform_service.base.PlatformService.deploy",
        new_callable=AsyncMock,
    ):
        await svc.deploy(model)

    assert model.admin_password is not None
    assert model.jks_password is not None
    assert "changeit" not in model.jks_password
    session.add.assert_called_once_with(model)
    session.flush.assert_awaited_once()


def test_trino_and_doris_templates_have_no_hardcoded_changeit():
    """Trino and Doris secret/application templates contain no hardcoded changeit defaults."""
    base = Path(__file__).resolve().parents[2] / "src" / "citadel" / "platform_service"
    for rel in [
        "trino/templates/01-secret.yml.j2",
        "trino/templates/10-application.yml.j2",
        "doris/templates/01-secret.yml.j2",
        "doris/templates/10-application.yml.j2",
    ]:
        text = (base / rel).read_text(encoding="utf-8")
        assert "changeit" not in text, f"Found hardcoded changeit in {rel}"
        assert "Y2hhbmdlaXQ=" not in text, f"Found hardcoded base64 changeit in {rel}"


def test_trusted_cert_pod_template_uses_jks_password_secret():
    """Shared prepare-tls init container reads JKS_PASSWORD from secretKeyRef and re-keys truststore."""
    tpl_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "citadel"
        / "resources"
        / "templates"
        / "trusted_cert_pod.yml.j2"
    )
    env = jinja2.Environment()
    rendered = env.from_string(tpl_path.read_text(encoding="utf-8")).render(
        name="my-trino",
        prepare_tls_image="eclipse-temurin:17-jre-alpine",
        ranger_enabled=True,
        trusted_certs=[],
    )
    assert "secretKeyRef:" in rendered
    assert "my-trino-passwords" in rendered
    assert "keytool -storepasswd" in rendered
    assert 'STORE_PASS="${JKS_PASSWORD:-changeit}"' in rendered


@pytest.mark.asyncio
async def test_doris_deploy_generates_and_persists_keystore_passwords(test_project):
    """Doris deploy generates encrypted jks_password and pkcs12_password when missing."""
    model = DorisPlatform(
        name="doris-sec",
        title="Doris Sec",
        project_id=test_project["id"],
        jks_password=None,
        pkcs12_password=None,
    )
    session = MagicMock()
    session.flush = AsyncMock()
    svc = DorisPlatformService(request=MagicMock(), session=session)

    with patch(
        "citadel.platform_service.base.PlatformService.deploy",
        new_callable=AsyncMock,
    ):
        await svc.deploy(model)

    assert model.jks_password is not None
    assert model.pkcs12_password is not None
    session.add.assert_called_once_with(model)
    session.flush.assert_awaited_once()
