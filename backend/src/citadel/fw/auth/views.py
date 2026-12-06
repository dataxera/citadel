# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import secrets
import time
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
import httpx
import jwt
from sqlmodel import select

from citadel.config import settings
from citadel.fw.hash import get_password_hash
from citadel.fw.model import AsyncSession, ts_now
from citadel.fw.permission import require
from citadel.service.system_license.views import get_effective_edition

from .model import (
    LicenseInfoResponse,
    LoginRequest,
    OidcCallbackResponse,
    OidcRegisterRequest,
    Token,
    User,
    UserProfileUpdate,
)
from .permission import Me, UpdateMe
from .service import (
    create_access_token,
    get_active_license,
    get_current_user,
    get_oidc_config,
    has_any_users,
    redact_user,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=Token)
async def login(credentials: LoginRequest, session: AsyncSession):
    """Authenticate user with username and password, or create first admin if no users exist."""
    if not await has_any_users(session):
        username = credentials.username.strip()
        if not username or not credentials.password:
            raise HTTPException(
                status_code=400, detail="Username and password are required"
            )
        email = (
            str(credentials.email).strip()
            if credentials.email
            else f"{username}@local"
        )
        user = User(
            name=username,
            title=username,
            email=email,
            password=get_password_hash(credentials.password),
            display_name=username,
            is_superadmin=True,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return create_access_token(user)

    statement = select(User).where(User.name == credentials.username)
    result = await session.exec(statement)
    user = result.first()
    if not user or not user.password:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not verify_password(credentials.password, user.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    return create_access_token(user)


@router.get("/login")
async def login_oidc(redirect_url: str):
    """
    Redirects the user to the OIDC provider's authorization endpoint.
    The redirect_uri passed to the provider will point to `redirect_url`
    (which should be the frontend callback page).
    """
    if not settings.oidc_issuer or not settings.oidc_client_id:
        raise HTTPException(status_code=500, detail="OIDC not configured")

    # Discover OIDC endpoints
    async with httpx.AsyncClient() as client:
        try:
            oidc_config = await get_oidc_config(client)
            auth_endpoint = oidc_config.get("authorization_endpoint")
            if not auth_endpoint:
                raise HTTPException(
                    status_code=500,
                    detail="Do discovery: authorization_endpoint not found",
                )
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"OIDC discovery failed: {e}"
            )

    scope = "openid profile email"
    state = "random_state"

    params = {
        "client_id": settings.oidc_client_id,
        "response_type": "code",
        "scope": scope,
        "redirect_uri": redirect_url,
        "state": state,
    }
    url = f"{auth_endpoint}?{urlencode(params)}"
    return RedirectResponse(url)


@router.post("/callback", response_model=OidcCallbackResponse)
async def callback(code: str, redirect_url: str, session: AsyncSession):
    """
    Exchange auth code for token.
    Frontend sends code and the original redirect_url.
    """
    if (
        not settings.oidc_issuer
        or not settings.oidc_client_id
        or not settings.oidc_client_secret
    ):
        raise HTTPException(status_code=500, detail="OIDC not configured")

    async with httpx.AsyncClient() as client:
        try:
            oidc_config = await get_oidc_config(client)
            token_endpoint = oidc_config.get("token_endpoint")
            if not token_endpoint:
                raise HTTPException(
                    status_code=500,
                    detail="Do discovery: token_endpoint not found",
                )
        except Exception as e:
            raise HTTPException(
                status_code=500, detail=f"OIDC discovery failed: {e}"
            )

        resp = await client.post(
            token_endpoint,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_url,
                "client_id": settings.oidc_client_id,
                "client_secret": settings.oidc_client_secret,
            },
        )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=400, detail=f"OIDC exchange failed: {resp.text}"
            )

        token_data = resp.json()
        id_token = token_data.get("id_token")

        try:
            payload = jwt.decode(id_token, options={"verify_signature": False})
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid ID Token")

        email = payload.get("email")
        if not email:
            raise HTTPException(
                status_code=400, detail="Email not found in token"
            )

        # Get User or prompt for username on first registration
        statement = select(User).where(User.email == email)
        result = await session.exec(statement)
        user = result.first()
        if not user:
            user_display_name = payload.get("name") or email.split("@")[0]
            base_username = payload.get("preferred_username") or email.split("@")[0]
            suggested_username = base_username
            while True:
                existing = (
                    await session.exec(
                        select(User.id).where(User.name == suggested_username)
                    )
                ).first()
                if not existing:
                    break
                suggested_username = f"{base_username}-{secrets.randbelow(9000) + 1000}"
            is_first_user = not await has_any_users(session)

            reg_payload = {
                "purpose": "oidc_registration",
                "email": email,
                "display_name": user_display_name,
                "suggested_username": suggested_username,
                "exp": time.time() + 600,  # 10 minutes
            }
            registration_token = jwt.encode(
                reg_payload, settings.jwt_secret, algorithm="HS256"
            )
            return OidcCallbackResponse(
                requires_registration=True,
                registration_token=registration_token,
                suggested_username=suggested_username,
                email=email,
                display_name=user_display_name,
                is_first_user=is_first_user,
            )

        changed = False
        if payload.get("name") and user.display_name != payload.get("name"):
            user.display_name = payload.get("name")
            changed = True
        if changed:
            session.add(user)
            await session.commit()
            await session.refresh(user)

        token = create_access_token(user)
        return OidcCallbackResponse(
            access_token=token.access_token,
            token_type=token.token_type,
            requires_registration=False,
        )


@router.post("/oidc/register", response_model=Token)
async def oidc_register(payload: OidcRegisterRequest, session: AsyncSession):
    """Complete first-time OIDC user registration with the user-chosen username."""
    try:
        reg_data = jwt.decode(
            payload.registration_token,
            settings.jwt_secret,
            algorithms=["HS256"],
        )
    except Exception:
        raise HTTPException(
            status_code=400, detail="Invalid or expired registration token"
        )

    if reg_data.get("purpose") != "oidc_registration":
        raise HTTPException(status_code=400, detail="Invalid registration token")

    email = reg_data.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Invalid registration token")

    username = payload.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="Username is required")

    existing_email_user = (
        await session.exec(select(User).where(User.email == email))
    ).first()
    if existing_email_user:
        raise HTTPException(
            status_code=409, detail="An account with this email already exists"
        )

    existing_name_user = (
        await session.exec(select(User).where(User.name == username))
    ).first()
    if existing_name_user:
        raise HTTPException(
            status_code=409,
            detail="Username is already taken. Please choose another username.",
        )

    display_name = reg_data.get("display_name") or username
    is_first_user = not await has_any_users(session)

    user = User(
        name=username,
        title=display_name,
        email=email,
        display_name=display_name,
        is_superadmin=is_first_user,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)

    return create_access_token(user)


@router.get("/me", response_model=User, dependencies=[require(Me)])
async def me(
    request: Request,
    session: AsyncSession,
    user: User = Depends(get_current_user),
):
    """Retrieve current authenticated user profile."""
    edition = await get_effective_edition(session)
    return redact_user(user, edition=edition)


@router.put("/me", response_model=User, dependencies=[require(UpdateMe)])
async def update_me(
    data: UserProfileUpdate,
    request: Request,
    session: AsyncSession,
    user: User = Depends(get_current_user),
):
    """Update current authenticated user profile."""
    if data.display_name is not None:
        user.display_name = data.display_name
    if data.title is not None:
        user.title = data.title

    session.add(user)
    await session.commit()
    await session.refresh(user)

    edition = await get_effective_edition(session)
    return redact_user(user, edition=edition)


@router.get("/_license", response_model=LicenseInfoResponse)
async def get_license(session: AsyncSession):
    """Return the active software license text and metadata for the current effective edition."""
    edition = await get_effective_edition(session)
    return get_active_license(edition=edition)


@router.post("/_accept-license", response_model=User)
async def accept_license(
    session: AsyncSession,
    user: User = Depends(get_current_user),
):
    """Record the authenticated user's acceptance of the active software license."""
    edition = await get_effective_edition(session)
    user.license_accepted = True
    user.license_accepted_at = ts_now()
    user.license_accepted_edition = edition

    session.add(user)
    await session.commit()
    await session.refresh(user)

    return redact_user(user, edition=edition)
