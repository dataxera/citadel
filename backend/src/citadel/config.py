# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from cryptography.fernet import Fernet
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from urllib.parse import quote as urlquote
from pathlib import Path
from importlib import metadata as importlib_metadata
import logging


class Settings(BaseSettings):
    db_type: str = "postgresql"
    db_driver: str = "postgresql+psycopg2"
    db_async_driver: str = "postgresql+asyncpg"
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "citadel"
    db_user: str = "postgres"
    db_pass: str = "password"
    db_pool_size: int = 20
    db_max_overflow: int = 20
    db_pool_recycle: int = 1800
    db_pool_pre_ping: bool = True
    db_pool_timeout: float = 30.0
    timezone: str = "Asia/Kuala_Lumpur"
    enable_db_reset: bool = False
    enable_test_views: bool = False
    enable_auth: bool = True
    fernet_key: str | None = None
    jwt_secret: str | None = None

    enable_dex: bool = False

    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/0"
    celery_worker_pool: str = "prefork"
    celery_worker_concurrency: int | None = None
    embedded_worker: bool = True
    status_polling_expiry: int = 60
    status_polling_interval: int = 3
    enable_background_poller: bool = True
    background_poller_interval: int = 30
    platform_version_retention_days: int = 365

    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    allow_delete_final_admin: bool = False

    brand_name: str = "Citadel"
    brand_logo: str = "logo.svg"
    brand_bgcolor: str | None = None

    app_version: str | None = None
    chart_version: str | None = None
    helm_release_name: str | None = None
    helm_namespace: str | None = None
    service_account: str | None = None
    image_repository: str = "ghcr.io/dataxera/citadel/citadel"

    update_check_enabled: bool = True
    update_chart_oci: str = "oci://ghcr.io/dataxera/citadel/charts/citadel"
    update_channel: str = "stable"  # "stable" | "rc" | "beta" | "alpha"
    update_check_interval_seconds: int = 21600
    update_oci_insecure: bool = False

    edition: str = "community"  # "community" | "enterprise"
    # Must be an Ed25519 public key (PEM string or path to a .pem file)
    license_public_key: str | None = None

    enable_doris_disaggregated: bool = False

    @field_validator("edition", mode="before")
    @classmethod
    def validate_edition(cls, v: str) -> str:
        """Normalize and validate the deployment edition ('community' or 'enterprise')."""
        if not isinstance(v, str):
            raise ValueError("edition must be 'community' or 'enterprise'")
        normalized = v.strip().lower()
        if normalized not in ("community", "enterprise"):
            raise ValueError("edition must be 'community' or 'enterprise'")
        return normalized

    @field_validator("celery_worker_pool", mode="before")
    @classmethod
    def validate_celery_worker_pool(cls, v: str) -> str:
        """Normalize and validate Celery worker pool (rejects 'threads' due to shared asyncpg engine)."""
        if not isinstance(v, str):
            raise ValueError("celery_worker_pool must be a string")
        normalized = v.strip().lower()
        if normalized == "threads":
            raise ValueError(
                "celery_worker_pool 'threads' is not supported because the shared asyncpg engine requires separate processes or 'solo'."
            )
        if normalized not in ("prefork", "solo", "gevent", "eventlet"):
            raise ValueError(
                "celery_worker_pool must be one of: 'prefork', 'solo', 'gevent', 'eventlet'"
            )
        return normalized

    @field_validator("celery_worker_concurrency")
    @classmethod
    def validate_celery_worker_concurrency(cls, v: int | None) -> int | None:
        """Validate Celery worker concurrency is positive when explicitly configured."""
        if v is not None and v < 1:
            raise ValueError("celery_worker_concurrency must be at least 1")
        return v




    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="citadel_", extra="allow"
    )

    @property
    def db_uri(self):
        login = None
        if self.db_user:
            login = urlquote(self.db_user)
            if self.db_pass:
                login = f"{login}:{urlquote(self.db_pass)}"
        if login:
            return f"{self.db_driver}://{login}@{self.db_host}:{self.db_port}/{self.db_name}"
        return f"{self.db_driver}://{self.db_host}:{self.db_port}/{self.db_name}"

    @property
    def db_async_uri(self):
        login = None
        if self.db_user:
            login = urlquote(self.db_user)
            if self.db_pass:
                login = f"{login}:{urlquote(self.db_pass)}"
        if login:
            return f"{self.db_async_driver}://{login}@{self.db_host}:{self.db_port}/{self.db_name}"
        return f"{self.db_async_driver}://{self.db_host}:{self.db_port}/{self.db_name}"


logger = logging.getLogger("citadel")
settings = Settings()


_INSECURE_JWT_PLACEHOLDERS: frozenset[str] = frozenset(
    {
        "unsafe-secret-key-change-me",
        "unsafe-jwt-secret-key-that-is-at-least-32-bytes-long",
    }
)


def validate_required_secrets(cfg: Settings | None = None) -> None:
    """Validate that CITADEL_JWT_SECRET and CITADEL_FERNET_KEY are present, strong, and valid."""
    target = cfg or settings
    jwt_secret = (target.jwt_secret or "").strip()
    if not jwt_secret:
        raise RuntimeError(
            "CITADEL_JWT_SECRET is required and cannot be empty."
        )
    if jwt_secret in _INSECURE_JWT_PLACEHOLDERS:
        raise RuntimeError(
            "CITADEL_JWT_SECRET is set to an insecure default placeholder. Set a random secret."
        )
    if len(jwt_secret) < 32:
        raise RuntimeError(
            "CITADEL_JWT_SECRET must be at least 32 characters long."
        )

    fernet_key = (target.fernet_key or "").strip()
    if not fernet_key:
        raise RuntimeError(
            "CITADEL_FERNET_KEY is required and cannot be empty."
        )
    try:
        Fernet(fernet_key.encode("utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"CITADEL_FERNET_KEY is invalid: {exc}"
        ) from exc


def get_current_version() -> str:
    """Resolve the running Citadel application version from env, VERSION.txt, or package metadata."""
    if settings.app_version:
        return settings.app_version.strip().lstrip("v")

    for candidate in (
        Path("/app/VERSION.txt"),
        Path(__file__).resolve().parents[3] / "VERSION.txt",
        Path("VERSION.txt"),
    ):
        if candidate.is_file():
            content = candidate.read_text(encoding="utf-8").strip()
            if content:
                return content.lstrip("v")

    try:
        return importlib_metadata.version("citadel")
    except importlib_metadata.PackageNotFoundError:
        return "0.0.0"
