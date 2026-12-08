# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import ssl
from typing import Any, Callable
from fastapi import HTTPException
from pymongo import MongoClient
import requests
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
import trino
from citadel.fw.service import Service
from ..base import DataSourceServiceBase, DEFAULT_ENGINE_PORTS
from .model import DatabaseSource


SUPPORTED_DATABASE_ENGINES: frozenset[str] = frozenset(
    {"postgresql", "mysql", "mariadb", "trino", "mssql", "oracle", "mongodb"}
)

_SQLALCHEMY_DRIVERS: dict[str, tuple[str, str]] = {
    "postgresql": ("postgresql+psycopg2", "SELECT 1"),
    "mysql": ("mysql+pymysql", "SELECT 1"),
    "mariadb": ("mysql+pymysql", "SELECT 1"),
    "mssql": ("mssql+pymssql", "SELECT 1"),
    "oracle": ("oracle+oracledb", "SELECT 1 FROM DUAL"),
}


def _build_sqlalchemy_connect_args(
    engine_name: str,
    enable_ssl: bool,
    verify_ssl: bool,
    timeout_secs: int,
) -> dict[str, Any]:
    """Build engine-specific SQLAlchemy connect_args with timeouts and TLS options."""
    if engine_name == "postgresql":
        args: dict[str, Any] = {"connect_timeout": timeout_secs}
        if enable_ssl:
            args["sslmode"] = "verify-full" if verify_ssl else "require"
        return args

    if engine_name in ("mysql", "mariadb"):
        args = {"connect_timeout": timeout_secs}
        if enable_ssl:
            if verify_ssl:
                args["ssl"] = ssl.create_default_context()
            else:
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                args["ssl"] = ctx
        return args

    if engine_name == "mssql":
        return {"login_timeout": timeout_secs, "timeout": timeout_secs}

    if engine_name == "oracle":
        args = {"tcp_connect_timeout": timeout_secs}
        if enable_ssl:
            args["protocol"] = "tcps"
        return args

    return {}


def _probe_sqlalchemy_sync(
    engine_name: str, config: dict[str, Any], timeout_secs: int = 10
) -> None:
    """Execute a synchronous SQLAlchemy connectivity check for SQL engines."""
    sa_driver, test_query = _SQLALCHEMY_DRIVERS[engine_name]
    url_kwargs = {
        "username": config.get("login"),
        "password": config.get("password"),
        "host": config.get("host"),
        "port": int(config["port"]),
        "database": config.get("database"),
    }
    url_kwargs = {k: v for k, v in url_kwargs.items() if v is not None}

    url = URL.create(drivername=sa_driver, **url_kwargs)
    if config.get("parameters"):
        url = url.update_query_dict(config["parameters"])

    connect_args = _build_sqlalchemy_connect_args(
        engine_name=engine_name,
        enable_ssl=bool(config.get("enable_ssl", False)),
        verify_ssl=bool(config.get("verify_ssl", False)),
        timeout_secs=timeout_secs,
    )
    engine = create_engine(url, connect_args=connect_args)
    try:
        with engine.connect() as conn:
            conn.execute(text(test_query))
    finally:
        engine.dispose()


def _probe_trino_sync(
    _engine_name: str, config: dict[str, Any], timeout_secs: int = 10
) -> None:
    """Execute a synchronous Trino DBAPI connectivity check."""
    enable_ssl = bool(config.get("enable_ssl", False))
    verify_ssl = bool(config.get("verify_ssl", False))
    login = config.get("login")
    password = config.get("password")

    auth = (
        trino.auth.BasicAuthentication(login, password)
        if login and password
        else None
    )
    http_session = None
    if config["host"] in ("localhost", "127.0.0.1", "::1"):
        http_session = requests.Session()
        http_session.trust_env = False

    conn = trino.dbapi.connect(
        host=config["host"],
        port=int(config["port"]),
        user=login or "citadel",
        catalog=config.get("database") or None,
        schema=config.get("schema_name") or None,
        http_scheme="https" if enable_ssl else "http",
        verify=verify_ssl if enable_ssl else True,
        auth=auth,
        http_session=http_session,
        request_timeout=timeout_secs,
    )
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.fetchall()
    finally:
        conn.close()


def _probe_mongodb_sync(
    _engine_name: str, config: dict[str, Any], timeout_secs: int = 10
) -> None:
    """Execute a synchronous MongoDB ping connectivity check."""
    client_kwargs: dict[str, Any] = {
        "host": config["host"],
        "port": int(config["port"]),
        "serverSelectionTimeoutMS": timeout_secs * 1000,
        "connectTimeoutMS": timeout_secs * 1000,
        "socketTimeoutMS": timeout_secs * 1000,
    }
    if config.get("login"):
        client_kwargs["username"] = config["login"]
    if config.get("password") is not None:
        client_kwargs["password"] = config["password"]
    if config.get("database"):
        client_kwargs["authSource"] = config["database"]
    if config.get("enable_ssl"):
        client_kwargs["tls"] = True
        client_kwargs["tlsAllowInvalidCertificates"] = not bool(
            config.get("verify_ssl", False)
        )
    if config.get("parameters"):
        client_kwargs.update(config["parameters"])

    client = MongoClient(**client_kwargs)
    try:
        client.admin.command("ping")
    finally:
        client.close()


_DIRECT_PROBE_HANDLERS: dict[str, Callable[[str, dict[str, Any], int], None]] = {
    "postgresql": _probe_sqlalchemy_sync,
    "mysql": _probe_sqlalchemy_sync,
    "mariadb": _probe_sqlalchemy_sync,
    "mssql": _probe_sqlalchemy_sync,
    "oracle": _probe_sqlalchemy_sync,
    "trino": _probe_trino_sync,
    "mongodb": _probe_mongodb_sync,
}


class DatabaseSourceService(DataSourceServiceBase, Service[DatabaseSource]):
    @classmethod
    def model_class(cls) -> type[DatabaseSource]:
        return DatabaseSource

    @classmethod
    def service_path(cls) -> str:
        return ""

    @classmethod
    def model_path(cls) -> str:
        return "/{id}"

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        widgets = super().widgets()
        widgets.update({
            "engine": {
                "type": "select",
                "order": 20,
                "label": "Engine",
                "options": [
                    {"label": "PostgreSQL", "value": "postgresql"},
                    {"label": "MySQL", "value": "mysql"},
                    {"label": "MariaDB", "value": "mariadb"},
                    {"label": "Trino", "value": "trino"},
                    {"label": "Microsoft SQL Server", "value": "mssql"},
                    {"label": "Oracle", "value": "oracle"},
                    {"label": "MongoDB", "value": "mongodb"},
                ],
            },
            "host": {"order": 21},
            "port": {"order": 22},
            "database": {"order": 23, "label": "Database"},
            "schema_name": {"order": 24, "label": "Schema"},
        })
        return widgets

    async def perform_test_connection(self, config: dict[str, Any]) -> dict[str, Any]:
        """Run a direct database connectivity probe from the Citadel backend."""
        engine_name = (config.get("engine") or "").strip().lower()
        if not engine_name:
            raise HTTPException(status_code=422, detail="Engine is required")
        if engine_name not in SUPPORTED_DATABASE_ENGINES:
            raise HTTPException(
                status_code=422, detail=f"Unsupported database engine: {engine_name}"
            )

        host = (config.get("host") or "").strip()
        if not host:
            raise HTTPException(status_code=422, detail="Host is required")

        port = config.get("port") or DEFAULT_ENGINE_PORTS.get(engine_name)
        if not port:
            raise HTTPException(status_code=422, detail="Port is required")

        resolved_config = {**config, "host": host, "port": int(port)}
        handler = _DIRECT_PROBE_HANDLERS[engine_name]

        try:
            await asyncio.to_thread(handler, engine_name, resolved_config, 10)
            return {
                "status": "success",
                "message": f"Successfully connected to {engine_name}",
            }
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(
                status_code=422, detail=f"Connection failed: {str(e)}"
            )
