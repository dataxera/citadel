# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import pytest
from unittest.mock import MagicMock, AsyncMock
from fastapi import Request
from sqlmodel import Session
from citadel.platform_service.pgsql import PgSqlPlatform, PgSqlPlatformService
from pydantic import ValidationError


@pytest.fixture
def mock_service_dependencies():
    request = MagicMock(spec=Request)
    session = MagicMock(spec=Session)
    return request, session


def test_pgsql_resource_defaults():
    """Test default values for resource limits and 1GB metadata DB tuning."""
    model = PgSqlPlatform(name="test-pgsql", project_id=1)
    assert model.storage_size == "5Gi"
    assert model.cpu_request == 0.5
    assert model.cpu_limit == 1.0
    assert model.mem_request == 2.0
    assert model.mem_limit == 2.0
    assert model.pg_shared_buffers == "512MB"
    assert model.pg_effective_cache_size == "1536MB"
    assert model.pg_work_mem == "8MB"
    assert model.pg_maintenance_work_mem == "128MB"
    assert model.pg_max_connections == 100


def test_pgsql_resource_validation():
    """Test validation logic for resource limits"""
    # Valid case
    model = PgSqlPlatform.model_validate(
        {
            "name": "test-pgsql",
            "title": "Test PGSQL",
            "project_id": 1,
            "cpu_request": 1.0,
            "cpu_limit": 2.0,
            "mem_request": 2.0,
            "mem_limit": 4.0,
        }
    )
    assert model.cpu_request == 1.0

    # Invalid CPU: request > limit
    with pytest.raises(ValidationError) as excinfo:
        PgSqlPlatform.model_validate(
            {
                "name": "test-pgsql",
                "title": "Test PGSQL",
                "project_id": 1,
                "cpu_request": 2.0,
                "cpu_limit": 1.0,
            }
        )
    assert "CPU request cannot be greater than CPU limit" in str(excinfo.value)

    # Invalid Memory: request > limit
    with pytest.raises(ValidationError) as excinfo:
        PgSqlPlatform.model_validate(
            {
                "name": "test-pgsql",
                "title": "Test PGSQL",
                "project_id": 1,
                "mem_request": 5.0,
                "mem_limit": 4.0,
            }
        )
    assert "Memory request cannot be greater than Memory limit" in str(excinfo.value)

    # Invalid shared_buffers > 50% of mem_limit
    with pytest.raises(ValidationError) as excinfo:
        PgSqlPlatform.model_validate(
            {
                "name": "test-pgsql",
                "title": "Test PGSQL",
                "project_id": 1,
                "mem_request": 2.0,
                "mem_limit": 2.0,
                "pg_shared_buffers": "1536MB",
            }
        )
    assert "shared_buffers" in str(excinfo.value)


@pytest.mark.asyncio
async def test_pgsql_template_rendering(mock_service_dependencies):
    """Test that the template renders with the correct resource values"""
    request, session = mock_service_dependencies
    svc = PgSqlPlatformService(request, session)

    model = PgSqlPlatform(
        name="test-db",
        project_id=1,
        cpu_request=0.5,
        cpu_limit=1.0,
        mem_request=2.0,
        mem_limit=4.0,
        storage_size="10Gi",
        enable_backup=True,
        backup_schedule="0 1 * * *",
    )

    # Mock _resolve_namespace
    svc._resolve_namespace = AsyncMock(return_value="test-ns")

    # Get template variables
    vars = await svc.template_vars(model)

    assert vars["cpu_request"] == 0.5
    assert vars["cpu_limit"] == 1.0
    assert vars["mem_request"] == 2.0
    assert vars["mem_limit"] == 4.0
    assert vars["namespace"] == "test-ns"
    assert vars["backup_schedule"] == "0 1 * * *"

    # Basic check against the template file content to ensure placeholders exist
    import os

    template_path = os.path.join(svc.template_directory, "10-cluster.yml.j2")
    with open(template_path, "r") as f:
        content = f.read()

    assert "kind: Application" in content
    assert "repoURL: {{ chart_repo }}" in content
    assert "chart: {{ chart_name }}" in content
    assert "namespace: {{ namespace }}" in content
    assert 'schedule: "{{ backup_schedule }}"' in content
    assert "poolers:" in content
    assert "type: rw" in content
    assert "shared_buffers:" in content
    assert "work_mem:" in content


@pytest.mark.asyncio
async def test_pgsql_images_default_and_manifest(mock_service_dependencies):
    """Test that PgSql template_vars and manifest populate main and pgbouncer images by default."""
    request, session = mock_service_dependencies
    svc = PgSqlPlatformService(request, session)

    model = PgSqlPlatform(
        name="test-db",
        project_id=1,
    )

    svc._resolve_namespace = AsyncMock(return_value="test-ns")
    mock_project = MagicMock()
    mock_project.name = "myproject"
    mock_project.title = "My Project"
    svc.project = AsyncMock(return_value=mock_project)

    vars = await svc.template_vars(model)
    assert vars["image_name"]
    assert vars["pgbouncer_image"]

    manifest = await svc.render_manifests(model)
    assert f"imageName: {vars['image_name']}" in manifest
    assert f"image: {vars['pgbouncer_image']}" in manifest


@pytest.mark.asyncio
async def test_pgsql_images_resolved_from_stack(test_stack_session):
    """Test that PgSql resolves both main and pgbouncer images from test_stack."""
    request = MagicMock(spec=Request)
    svc = PgSqlPlatformService(request, test_stack_session)
    model = PgSqlPlatform(name="test-db", project_id=1)

    svc._resolve_namespace = AsyncMock(return_value="test-ns")
    mock_project = MagicMock()
    mock_project.name = "myproject"
    mock_project.title = "My Project"
    mock_project.k8s_cluster_id = 1
    svc.project = AsyncMock(return_value=mock_project)

    vars = await svc.template_vars(model)
    assert vars["image_name"] == "test.registry/cloudnative-pg/postgresql:18.99"
    assert vars["pgbouncer_image"] == "test.registry/cloudnative-pg/pgbouncer:1.99.1"

    manifest = await svc.render_manifests(model)
    assert "imageName: test.registry/cloudnative-pg/postgresql:18.99" in manifest
    assert "image: test.registry/cloudnative-pg/pgbouncer:1.99.1" in manifest



