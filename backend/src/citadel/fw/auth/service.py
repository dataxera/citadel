# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import logging
from pathlib import Path
import time
from typing import Optional

from fastapi import HTTPException, Request, WebSocketException
from starlette.requests import HTTPConnection
import httpx
import jwt
from sqlmodel import select

from citadel.config import settings
from citadel.fw.hash import get_password_hash, verify_password
from citadel.fw.model import AsyncSession
from .api_key import API_KEY_PREFIX, authenticate_api_key
from .model import Token, User

logger = logging.getLogger(__name__)

_oidc_config_cache: Optional[dict] = None
_oidc_last_fetched: float = 0
_oidc_fetch_lock = asyncio.Lock()


async def get_oidc_config(client: httpx.AsyncClient) -> dict:
    """Fetch or return cached OIDC discovery configuration."""
    global _oidc_config_cache, _oidc_last_fetched

    now = time.monotonic()
    # First check (unlocked)
    if _oidc_config_cache and (now - _oidc_last_fetched < 3600):
        return _oidc_config_cache

    async with _oidc_fetch_lock:
        # Second check (locked)
        if _oidc_config_cache and (now - _oidc_last_fetched < 3600):
            return _oidc_config_cache

        issuer = settings.oidc_issuer.rstrip("/")
        discovery_url = f"{issuer}/.well-known/openid-configuration"
        resp = await client.get(discovery_url)
        resp.raise_for_status()
        _oidc_config_cache = resp.json()
        _oidc_last_fetched = time.monotonic()
        return _oidc_config_cache


async def get_current_user(request: Request, session: AsyncSession) -> User:
    """Retrieve the current authenticated user from session/token, API key, or fallback if auth disabled."""
    if not settings.enable_auth:
        # If auth is disabled, return the first superadmin (or any available user).
        # This is mainly for testing purposes.
        result = await session.exec(
            select(User).order_by(User.is_superadmin.desc(), User.id)
        )
        user = result.first()
        if user:
            return user

    cached_user = getattr(getattr(request, "state", None), "user", None)
    if cached_user is not None:
        return cached_user

    token: Optional[str] = None
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    elif request.headers.get("X-API-Key"):
        token = request.headers.get("X-API-Key", "").strip()

    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    if token.startswith(API_KEY_PREFIX):
        auth_result = await authenticate_api_key(session, token)
        if not auth_result:
            raise HTTPException(status_code=401, detail="Invalid or expired API key")
        user, api_key = auth_result
        if hasattr(request, "state"):
            request.state.api_key = api_key
            request.state.api_key_read_only = api_key.read_only
        return user

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        user_email = payload.get("sub")
        if not user_email:
            raise HTTPException(status_code=401, detail="Invalid token")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")

    statement = select(User).where(User.email == user_email)
    result = await session.exec(statement)
    user = result.first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if hasattr(request, "state"):
        request.state.api_key_read_only = False
    return user


async def get_superadmin(request: Request, session: AsyncSession) -> Optional[User]:
    """Verify that current user is a superadmin."""
    if not settings.enable_auth:
        return None

    user = await get_current_user(request, session)
    if user.is_superadmin:
        return user
    raise HTTPException(status_code=403, detail="Superadmin privileges required")


async def verify_token(
    request: HTTPConnection,
    session: AsyncSession,
):
    """Verify bearer token for incoming requests unless exempt or auth is disabled."""
    if not settings.enable_auth:
        return

    path = request.url.path
    # WebSocket upgrades do not carry Authorization headers; exempt only ticket-authenticated exec sockets.
    if request.scope.get("type") == "websocket":
        if path.startswith("/api/v1/k8s_clusters/") and path.endswith("/_exec"):
            return
        raise WebSocketException(code=4401, reason="Not authenticated")

    # Exemptions
    if path in ["/health", "/feature-flags", "/api/v1/_brand"]:
        return
    if (
        "/api/v1/auth/login" in path
        or "/api/v1/auth/callback" in path
        or "/api/v1/auth/oidc/register" in path
        or "/api/v1/auth/_license" in path
    ):
        return

    user = await get_current_user(request, session)
    if hasattr(request, "state"):
        request.state.user = user
        if (
            getattr(request.state, "api_key_read_only", False)
            and not path.startswith("/api/v1/mcp")
            and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
        ):
            raise HTTPException(status_code=403, detail="API key is read-only")


async def has_any_users(session: AsyncSession) -> bool:
    """Return True if at least one user exists in the database."""
    result = await session.exec(select(User.id).limit(1))
    return result.first() is not None


def create_access_token(user: User) -> Token:
    """Issue a signed JWT access token for the given user."""
    app_token_payload = {
        "sub": user.email,
        "user_id": user.id,
        "exp": time.time() + 24 * 3600,  # 1 day
    }
    app_token = jwt.encode(
        app_token_payload, settings.jwt_secret, algorithm="HS256"
    )
    return Token(access_token=app_token, token_type="bearer")


def get_active_license(edition: Optional[str] = None) -> dict[str, str]:
    """Return metadata and full text of the license corresponding to the effective edition."""
    licenses_dir = Path(__file__).resolve().parents[2] / "resources" / "licenses"
    effective_edition = edition or settings.edition
    if effective_edition == "enterprise":
        filename = "enterprise-v1.0.0.txt"
        title = "KOSLAB Enterprise License Agreement (v1.0.0)"
        version = "1.0.0"
    else:
        filename = "agpl-3.0.txt"
        title = "GNU Affero General Public License v3 (AGPLv3)"
        version = "3.0"

    license_path = licenses_dir / filename
    content = license_path.read_text(encoding="utf-8") if license_path.is_file() else ""
    return {
        "edition": effective_edition,
        "title": title,
        "version": version,
        "content": content,
    }


def redact_user(user: User, edition: Optional[str] = None) -> User:
    """Return a copy of user with password redacted and edition-scoped license status."""
    effective_edition = edition or settings.edition
    user_dict = user.model_dump()
    if user.password:
        user_dict["password"] = "__REDACTED__"
    user_dict["license_accepted"] = bool(
        user.license_accepted and user.license_accepted_edition == effective_edition
    )
    return User.model_validate(user_dict)


class _AuthServiceMeta(type):
    """Metaclass for AuthService to lazy-load permissions attribute."""

    @property
    def permissions(cls):
        """Lazy-load permissions module."""
        from . import permission
        return permission


class AuthService(metaclass=_AuthServiceMeta):
    """Service providing authentication operations and permissions."""

    @classmethod
    def model_class(cls) -> type[User]:
        """Return User SQLModel class."""
        return User

    @classmethod
    def router(cls):
        """Return auth API router."""
        from .views import router
        return router
