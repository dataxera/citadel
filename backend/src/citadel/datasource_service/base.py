# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from typing import Any, Optional, Annotated, Union
from pydantic import BaseModel
from sqlalchemy import String, Text, Boolean
from sqlalchemy_utils import JSONType
from sqlmodel import Field
from fastapi import Depends
from citadel.service import NamedBase
from citadel.crypto import decrypt_password, EncryptionError
from citadel.fw.exc import FieldValidationError
from citadel.service.project.probe_client import (
    ProbeClientError,
    probe_db,
    probe_tcp,
    resolve_project_cluster_namespace,
)


class DataSourceBase(NamedBase):
    """Base class for all data sources."""
    description: Optional[str] = Field(default=None, sa_type=Text)
    login: Optional[str] = Field(
        default=None, 
        sa_type=String(length=255)
    )
    password: Optional[str] = Field(
        default=None,
        sa_type=String(length=500),
    )
    enable_ssl: bool = Field(default=False, sa_type=Boolean)
    verify_ssl: bool = Field(default=False, sa_type=Boolean)
    parameters: dict[str, Any] = Field(
        default={},
        sa_type=JSONType(),
        description="Extra parameters (querystring format)",
    )


class DataSourceServiceBase:
    """Base mixin for data source services."""

    @classmethod
    def redacted_fields(cls) -> list[str]:
        return ["password"]

    @classmethod
    def widgets(cls) -> dict[str, Any]:
        return {
            "description": {"order": 5, "column_span": 2},
            "login": {"order": 50},
            "password": {"order": 51, "type": "password"},
            "enable_ssl": {"order": 60},
            "verify_ssl": {"order": 61},
            "parameters": {"order": 100, "type": "key-value"},
        }


class TestConnectionRequest(BaseModel):
    """Generic request for connection testing with optional overrides."""
    # Common fields
    host: Optional[str] = None
    port: Optional[int] = None
    login: Optional[str] = None
    password: Optional[str] = None
    enable_ssl: Optional[bool] = None
    verify_ssl: Optional[bool] = None
    parameters: Optional[dict[str, Any]] = None
    
    # Specific fields
    engine: Optional[str] = None
    database: Optional[str] = None
    schema_name: Optional[str] = None
    url: Optional[str] = None
    base_url: Optional[str] = None
    api_type: Optional[str] = None
    auth_type: Optional[str] = None
    broker_type: Optional[str] = None
    bootstrap_servers: Optional[str] = None
    probe_project_id: Optional[int] = None


DEFAULT_ENGINE_PORTS: dict[str, int] = {
    "postgresql": 5432,
    "mysql": 3306,
    "mariadb": 3306,
    "mssql": 1433,
    "oracle": 1521,
    "trino": 8080,
    "mongodb": 27017,
}
_DEFAULT_ENGINE_PORTS = DEFAULT_ENGINE_PORTS


async def _run_in_cluster_db_probe(
    svc, config: dict[str, Any], probe_project_id: int
) -> dict[str, Any]:
    """Run an in-cluster database probe for a data source configuration."""
    engine_name = (config.get("engine") or "").strip().lower()
    if not engine_name:
        raise FieldValidationError(field_location=["engine"], message="Engine is required")
    host = (config.get("host") or "").strip()
    if not host:
        raise FieldValidationError(field_location=["host"], message="Host is required")
    port = config.get("port") or DEFAULT_ENGINE_PORTS.get(engine_name)
    if not port:
        raise FieldValidationError(field_location=["port"], message="Port is required")

    try:
        cluster, namespace = await resolve_project_cluster_namespace(
            svc.session, probe_project_id
        )
        probe_resp = await probe_db(
            cluster,
            namespace,
            {
                "engine": engine_name,
                "host": host,
                "port": int(port),
                "database": config.get("database"),
                "schema_name": config.get("schema_name"),
                "login": config.get("login"),
                "password": config.get("password"),
                "enable_ssl": bool(config.get("enable_ssl", False)),
                "verify_ssl": bool(config.get("verify_ssl", False)),
                "parameters": config.get("parameters") or {},
            },
        )
    except ProbeClientError as exc:
        raise FieldValidationError(message=str(exc)) from exc
    if probe_resp.get("status") != "success":
        raise FieldValidationError(
            message=probe_resp.get("message") or "In-cluster data source probe failed"
        )
    return probe_resp


async def _run_in_cluster_tcp_probe(
    svc, config: dict[str, Any], probe_project_id: int
) -> dict[str, Any]:
    """Run an in-cluster TCP/TLS probe for a data source configuration."""
    host = config.get("host")
    if not host:
        raise FieldValidationError(field_location=["host"], message="Host is required")
    engine_name = (config.get("engine") or "").lower()
    port = config.get("port") or _DEFAULT_ENGINE_PORTS.get(engine_name)
    if not port:
        raise FieldValidationError(field_location=["port"], message="Port is required")

    cluster, namespace = await resolve_project_cluster_namespace(
        svc.session, probe_project_id
    )
    probe_resp = await probe_tcp(
        cluster,
        namespace,
        {
            "host": host,
            "port": int(port),
            "tls": bool(config.get("enable_ssl", False)),
            "verify_ssl": bool(config.get("verify_ssl", True)),
        },
    )
    if probe_resp.get("status") != "success":
        raise FieldValidationError(
            message=probe_resp.get("message") or "In-cluster data source probe failed"
        )
    return probe_resp


async def handle_test_connection(svc, model, data: Optional[TestConnectionRequest]):
    """Helper to merge model with overrides and test connection."""
    config = model.model_dump(exclude={"id", "uuid", "created", "modified", "project_id"})
    
    if data:
        overrides = data.model_dump(exclude_unset=True)
        for k, v in overrides.items():
            if v is not None:
                config[k] = v

    # Decrypt password if it's from DB and hasn't been overridden
    is_using_stored_password = (
        not data or data.password is None or data.password == "__REDACTED__"
    )
    if is_using_stored_password and model.password:
        try:
            config["password"] = decrypt_password(model.password)
        except EncryptionError:
            pass

    if data and data.probe_project_id is not None:
        return await _run_in_cluster_db_probe(svc, config, data.probe_project_id)

    return await svc.perform_test_connection(config)


async def handle_test_connection_no_id(svc, data: TestConnectionRequest):
    """Helper for connection test without a saved record."""
    config = data.model_dump(exclude_unset=True)
    if data.probe_project_id is not None:
        return await _run_in_cluster_db_probe(svc, config, data.probe_project_id)
    return await svc.perform_test_connection(config)
