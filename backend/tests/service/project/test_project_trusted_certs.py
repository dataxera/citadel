# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
import datetime
from unittest.mock import MagicMock

import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.fw.model import get_engine
from citadel.service.project.actions import SyncProjectIntegrationsAction
from citadel.service.project.model import Project
from citadel.service.project.service import ProjectService


def _generate_valid_cert_pem() -> str:
    """Generate a self-signed PEM certificate for testing."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-ca")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1))
        .not_valid_after(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=10))
        .sign(private_key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")


VALID_CERT = _generate_valid_cert_pem()


def _create_cert(client: TestClient, name: str) -> dict:
    """Helper to create a global trusted certificate via API."""
    resp = client.post(
        "/api/v1/trusted_certs",
        json={
            "name": name,
            "title": name.replace("-", " ").title(),
            "certificate": VALID_CERT,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_project_select_multiple_trusted_certs(client: TestClient, test_cluster: dict):
    """Project can select one or many global trusted certificates and update them."""
    cert1 = _create_cert(client, "global-ca-1")
    cert2 = _create_cert(client, "global-ca-2")

    resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-multi-cert",
            "title": "Project Multi Cert",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "tc1.example.com",
            "trusted_cert_ids": [cert1["id"], cert2["id"]],
        },
    )
    assert resp.status_code == 200, resp.text
    project = resp.json()["data"]
    assert project["trusted_cert_ids"] == [cert1["id"], cert2["id"]]

    update_resp = client.put(
        f"/api/v1/projects/{project['id']}",
        json={
            "name": "proj-multi-cert",
            "title": "Project Multi Cert",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "tc1.example.com",
            "trusted_cert_ids": [cert2["id"]],
        },
    )
    assert update_resp.status_code == 200, update_resp.text
    assert update_resp.json()["data"]["trusted_cert_ids"] == [cert2["id"]]


def test_project_rejects_invalid_trusted_cert_id(client: TestClient, test_cluster: dict):
    """Creating a project with a non-existent trusted cert ID fails with 422."""
    resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-bad-cert",
            "title": "Project Bad Cert",
            "k8s_cluster_id": test_cluster["id"],
            "ingress_domain": "tc2.example.com",
            "trusted_cert_ids": [999999],
        },
    )
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_sync_renders_only_selected_trusted_certs(client: TestClient, test_cluster: dict):
    """SyncProjectIntegrationsAction renders only trusted certs selected by the project."""
    cert1 = _create_cert(client, "selected-ca")
    _create_cert(client, "unselected-ca")

    p_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "proj-sync-cert",
            "title": "Proj Sync Cert",
            "k8s_cluster_id": test_cluster["id"],
            "k8s_namespace": "proj-sync-cert-ns",
            "ingress_domain": "tc3.example.com",
            "trusted_cert_ids": [cert1["id"]],
        },
    )
    assert p_resp.status_code == 200, p_resp.text
    proj_id = p_resp.json()["data"]["id"]

    engine = get_engine()
    async with AsyncSession(engine) as session:
        project = await session.get(Project, proj_id)
        svc = ProjectService(MagicMock(), session)
        action = SyncProjectIntegrationsAction(project, svc)
        manifest, skip_msg = await action._render_integration_manifest("trusted_certs")

    assert skip_msg is None
    secret = yaml.safe_load(manifest)
    assert secret["kind"] == "Secret"
    assert secret["metadata"]["name"] == "trusted-certs"
    assert secret["metadata"]["namespace"] == "proj-sync-cert-ns"
    assert "selected-ca.crt" in secret["data"]
    assert "unselected-ca.crt" not in secret["data"]
    assert base64.b64decode(secret["data"]["selected-ca.crt"]).decode("utf-8") == VALID_CERT
