# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from pydantic_settings import BaseSettings, SettingsConfigDict
from urllib.parse import quote as urlquote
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
    jwt_secret: str = "unsafe-jwt-secret-key-that-is-at-least-32-bytes-long"

    enable_dex: bool = False

    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/0"
    embedded_worker: bool = True
    status_polling_expiry: int = 60
    status_polling_interval: int = 3
    platform_version_retention_days: int = 365

    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    default_admin_username: str | None = None
    default_admin_password: str | None = None
    allow_delete_final_admin: bool = False

    brand_name: str = "Citadel"
    brand_logo: str = "logo.svg"
    brand_bgcolor: str | None = None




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
