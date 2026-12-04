# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import smtplib
import ssl
from typing import Annotated, Optional

from fastapi import Depends
from pydantic import BaseModel

from citadel.config import settings
from citadel.crypto import EncryptionError, decrypt_password
from citadel.fw.exc import CitadelError, FieldValidationError
from citadel.fw.permission import require
from citadel.service.project.probe_client import (
    ProbeClientError,
    probe_smtp,
    resolve_project_cluster_namespace,
)

from .model import ALLOWED_ENCRYPTION_MODES, SmtpConfig
from .permission import TestConnection
from .service import SmtpConfigService

DEFAULT_PORTS = {
    "none": 25,
    "starttls": 587,
    "tls": 465,
}


class VerifyEncryptedRequest(BaseModel):
    """Request body for verifying an encrypted SMTP password in test mode."""

    password: str


class TestConnectionRequest(BaseModel):
    """Request body for testing an SMTP server connection."""

    host: Optional[str] = None
    port: Optional[int] = None
    username: Optional[str] = None
    password: Optional[str] = None
    encryption: Optional[str] = None
    verify_ssl: Optional[bool] = None
    config_id: Optional[int] = None
    project_id: Optional[int] = None


def _build_ssl_context(verify_ssl: bool) -> ssl.SSLContext:
    """Create an SSL context honoring the certificate verification setting."""
    if verify_ssl:
        return ssl.create_default_context()
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _probe_smtp_sync(
    host: str,
    port: int,
    encryption: str,
    verify_ssl: bool,
    username: Optional[str],
    password: Optional[str],
) -> None:
    """Connect to the SMTP server synchronously, negotiate TLS if configured, and authenticate."""
    ssl_context = _build_ssl_context(verify_ssl)
    if encryption == "tls":
        server: smtplib.SMTP = smtplib.SMTP_SSL(
            host, port, timeout=5, context=ssl_context
        )
    else:
        server = smtplib.SMTP(host, port, timeout=5)
        if encryption == "starttls":
            server.starttls(context=ssl_context)

    try:
        if username and password:
            server.login(username, password)
        server.noop()
    finally:
        try:
            server.quit()
        except Exception:
            pass


if settings.enable_test_views:

    @SmtpConfigService.model_view(
        method="POST",
        path="/_verify-encrypted",
        operation_id=f"dxc-verify-encrypted-{SmtpConfigService.entity_type()}",
    )
    async def verify_encrypted(
        svc: Annotated[SmtpConfigService, Depends(SmtpConfigService.get_service)],
        model: Annotated[SmtpConfig, Depends(SmtpConfigService.get_model)],
        data: VerifyEncryptedRequest,
    ) -> bool:
        """Verify plaintext password against the stored encrypted password."""
        return svc.verify_password(model, data.password)


@SmtpConfigService.service_view(
    method="POST",
    path="/_test-connection",
    dependencies=[require(TestConnection)],
)
async def test_connection(
    data: TestConnectionRequest,
    svc: SmtpConfigService = Depends(SmtpConfigService.get_service),
):
    """Test connection and optional authentication against an SMTP server."""
    host = data.host
    port = data.port
    username = data.username
    password = data.password
    encryption = data.encryption
    verify_ssl = data.verify_ssl

    if data.config_id:
        existing = await svc.get(data.config_id)
        if existing:
            if not host:
                host = existing.host
            if port is None:
                port = existing.port
            if username is None:
                username = existing.username
            if encryption is None:
                encryption = existing.encryption
            if verify_ssl is None:
                verify_ssl = existing.verify_ssl
            if existing.password and (not password or password == "__REDACTED__"):
                try:
                    password = decrypt_password(existing.password)
                except EncryptionError:
                    pass

    try:
        if not host or not host.strip():
            raise ValueError("SMTP host is required")
        host = host.strip()

        encryption = (encryption or "starttls").strip().lower()
        if encryption not in ALLOWED_ENCRYPTION_MODES:
            raise ValueError("Encryption must be one of: none, starttls, tls")

        if port is None:
            port = DEFAULT_PORTS[encryption]
        if port < 1 or port > 65535:
            raise ValueError("SMTP port must be between 1 and 65535")

        if verify_ssl is None:
            verify_ssl = True

        if data.project_id is not None:
            cluster, namespace = await resolve_project_cluster_namespace(
                svc.session, data.project_id
            )
            probe_resp = await probe_smtp(
                cluster,
                namespace,
                {
                    "host": host,
                    "port": port,
                    "encryption": encryption,
                    "verify_ssl": verify_ssl,
                    "username": username,
                    "password": password,
                },
            )
            if probe_resp.get("status") != "success":
                raise FieldValidationError(
                    message=probe_resp.get("message") or "In-cluster SMTP probe failed"
                )
            return probe_resp

        await asyncio.to_thread(
            _probe_smtp_sync,
            host,
            port,
            encryption,
            verify_ssl,
            username,
            password,
        )

        return {
            "status": "success",
            "message": f"Successfully connected to SMTP server at '{host}:{port}'",
        }
    except CitadelError:
        raise
    except Exception as e:
        raise FieldValidationError(message=str(e))
