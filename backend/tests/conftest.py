# SPDX-FileCopyrightText: Copyright © 2025 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import os

os.environ["CITADEL_EXPERIMENTAL_AI_AGENT"] = "true"
os.environ["CITADEL_EXPERIMENTAL_KNOWLEDGE_DB"] = "true"
os.environ["CITADEL_EXPERIMENTAL_S3_STORAGE"] = "true"
os.environ["CITADEL_EXPERIMENTAL_INGESTION"] = "true"
os.environ["CITADEL_EXPERIMENTAL_CHAT"] = "true"
os.environ["CITADEL_ENABLE_TEST_VIEWS"] = "true"
os.environ["CITADEL_ENABLE_AUTH"] = "false"

import pytest
import pytest_postgresql
from pytest_postgresql.executor import PostgreSQLExecutor
from psycopg.connection import Connection
from fastapi.testclient import TestClient
from citadel.fw.service import Service
from citadel.fw.model import NamedBase, clear_engine
from citadel.service.base import ProjectScopedNamedBase, ProjectScopedService
from pathlib import Path
import yaml
from sqlmodel import SQLModel, Session, create_engine, Field
from citadel.config import settings


from citadel.app import app
from citadel.service.project import ProjectService
from citadel.celery_app import app as celery_app
celery_app.conf.task_always_eager = True


class Model(NamedBase, table=True):
    __tablename__ = "crud_test"


class ModelService(Service[Model]):

    @classmethod
    def model_class(cls):
        return Model


class ProjectScopedModel(ProjectScopedNamedBase, table=True):
    __tablename__ = "project_scoped_crud_test"


class ProjectScopedModelService(ProjectScopedService[ProjectScopedModel]):

    @classmethod
    def model_class(cls):
        return ProjectScopedModel


# Register routers at the module level
app.include_router(ModelService.router(), prefix="/api/v1")
app.include_router(ProjectService.router(), prefix="/api/v1")
app.include_router(ProjectScopedModelService.router(), prefix="/api/v1")


@pytest.fixture(scope="function")
def client(postgresql_proc: PostgreSQLExecutor, postgresql: Connection):
    clear_engine()
    settings.db_host = postgresql_proc.host
    settings.db_port = postgresql_proc.port
    settings.db_name = postgresql_proc.dbname
    settings.db_user = postgresql_proc.user
    settings.db_pass = postgresql_proc.password
    # Set a test encryption key for password encryption
    settings.fernet_key = "EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU="
    engine = create_engine(settings.db_uri)
    SQLModel.metadata.create_all(engine)
    from citadel.service.stack.model import Stack

    stack_path = Path(__file__).resolve().parent / "resources" / "test-stack.yml"
    stack_data = yaml.safe_load(stack_path.read_text())
    with Session(engine) as s:
        s.add(
            Stack(
                name=stack_data.get("name", "test-stack"),
                title=stack_data.get("title", "Test Stack"),
                version=str(stack_data.get("version", "0.1.0")),
                configuration=stack_data.get("configuration", stack_data),
            )
        )
        s.commit()
    yield TestClient(app=app)
    SQLModel.metadata.drop_all(engine)


@pytest.fixture(scope="function")
def test_cluster(client: TestClient):
    """Create a default test cluster for use in tests."""
    cluster_resp = client.post(
        "/api/v1/k8s_clusters",
        json={
            "name": "default-cluster",
            "title": "Default Cluster",
            "type": "remote",
            "kubeconfig": "dummy config",
        },
    )
    assert cluster_resp.status_code == 200, cluster_resp.json()
    return cluster_resp.json()["data"]


@pytest.fixture(scope="function")
def test_project(client: TestClient, test_cluster: dict):
    """Create a test project for use in tests."""
    response = client.post(
        "/api/v1/projects",
        json={
            "name": "test-project",
            "title": "Test Project",
            "description": "A test project for unit tests",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "test.example.com",
        },
    )
    assert response.status_code == 200, response.json()
    return response.json()["data"]


@pytest.fixture(scope="function")
def crud_client(postgresql_proc: PostgreSQLExecutor, postgresql: Connection):
    clear_engine()
    settings.db_host = postgresql_proc.host
    settings.db_port = postgresql_proc.port
    settings.db_name = postgresql_proc.dbname
    settings.db_user = postgresql_proc.user
    settings.db_pass = postgresql_proc.password

    engine = create_engine(settings.db_uri)
    SQLModel.metadata.create_all(engine)
    from citadel.service.stack.model import Stack

    stack_path = Path(__file__).resolve().parent / "resources" / "test-stack.yml"
    stack_data = yaml.safe_load(stack_path.read_text())
    with Session(engine) as s:
        s.add(
            Stack(
                name=stack_data.get("name", "test-stack"),
                title=stack_data.get("title", "Test Stack"),
                version=str(stack_data.get("version", "0.1.0")),
                configuration=stack_data.get("configuration", stack_data),
            )
        )
        s.commit()
    yield TestClient(app=app)
    SQLModel.metadata.drop_all(engine)


@pytest.fixture(scope="function")
def project_scoped_crud_client(
    postgresql_proc: PostgreSQLExecutor, postgresql: Connection
):
    clear_engine()
    """Create a test client with a ProjectScopedNamedBase model for CRUD testing."""
    from citadel.service.project import ProjectService

    settings.db_host = postgresql_proc.host
    settings.db_port = postgresql_proc.port
    settings.db_name = postgresql_proc.dbname
    settings.db_user = postgresql_proc.user
    settings.db_pass = postgresql_proc.password
    # Set a test encryption key for password encryption
    settings.fernet_key = "EFw4cCjDgHhGuZAGlwXmQhXg134ZdHjb9SeqcszWeSU="

    engine = create_engine(settings.db_uri)
    SQLModel.metadata.create_all(engine)
    from citadel.service.stack.model import Stack

    stack_path = Path(__file__).resolve().parent / "resources" / "test-stack.yml"
    stack_data = yaml.safe_load(stack_path.read_text())
    with Session(engine) as s:
        s.add(
            Stack(
                name=stack_data.get("name", "test-stack"),
                title=stack_data.get("title", "Test Stack"),
                version=str(stack_data.get("version", "0.1.0")),
                configuration=stack_data.get("configuration", stack_data),
            )
        )
        s.commit()
    yield TestClient(app=app)
    SQLModel.metadata.drop_all(engine)


@pytest.fixture(scope="function")
def test_stack():
    """Load the dedicated unit-test stack YAML into a Stack model."""
    from pathlib import Path
    import yaml
    from citadel.service.stack.model import Stack

    stack_path = Path(__file__).resolve().parent / "resources" / "test-stack.yml"
    data = yaml.safe_load(stack_path.read_text())
    return Stack(
        id=1,
        name=data["name"],
        title=data.get("title", data["name"]),
        version=data["version"],
        configuration=data["configuration"],
    )


@pytest.fixture(scope="function")
def test_stack_session(test_stack):
    """Return a minimal async session stub that resolves queries to test_stack."""
    class _FakeResult:
        def one_or_none(self):
            return test_stack

        def first(self):
            return test_stack

    class _FakeSession:
        async def exec(self, stmt):
            return _FakeResult()

    return _FakeSession()
