# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Unit tests verifying that all cert-manager Certificate templates default to ECDSA P-384."""

from pathlib import Path

import jinja2
import pytest
import yaml

CITADEL_SRC = Path(__file__).resolve().parents[3] / "src" / "citadel"

CERT_TEMPLATES = [
    CITADEL_SRC / "service" / "project" / "templates" / "02-self-signed-issuer.yml.j2",
    CITADEL_SRC / "service" / "project" / "templates" / "30-wildcard-certificate.yml.j2",
    CITADEL_SRC / "platform_service" / "pgsql" / "templates" / "05-certificate.yml.j2",
    CITADEL_SRC / "platform_service" / "kafka" / "templates" / "05-certificate.yml.j2",
    CITADEL_SRC / "platform_service" / "trino" / "templates" / "05-certificate.yml.j2",
    CITADEL_SRC / "platform_service" / "airflow" / "templates" / "05-certificate.yml.j2",
    CITADEL_SRC / "platform_service" / "superset" / "templates" / "05-certificate.yml.j2",
]


def _render_certificate_docs(template_path: Path) -> list[dict]:
    """Render a Jinja2 certificate template with minimal dummy context and return Certificate docs."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(template_path.parent)),
        undefined=jinja2.Undefined,
    )
    template = env.get_template(template_path.name)
    rendered = template.render(
        name="test-svc",
        namespace="test-ns",
        project_name="test-proj",
        ingress_domain="test.example.com",
        enable_loadbalancer=False,
    )
    return [
        doc
        for doc in yaml.safe_load_all(rendered)
        if isinstance(doc, dict) and doc.get("kind") == "Certificate"
    ]


@pytest.mark.parametrize(
    "template_path",
    CERT_TEMPLATES,
    ids=[str(p.relative_to(CITADEL_SRC)) for p in CERT_TEMPLATES],
)
def test_certificate_template_uses_ecdsa_p384(template_path: Path) -> None:
    """Verify every Certificate resource in the template defaults to ECDSA P-384 PKCS8."""
    assert template_path.exists(), f"Template missing: {template_path}"
    cert_docs = _render_certificate_docs(template_path)
    assert cert_docs, f"No Certificate documents rendered from {template_path}"

    for doc in cert_docs:
        private_key = doc.get("spec", {}).get("privateKey", {})
        assert private_key.get("algorithm") == "ECDSA"
        assert private_key.get("size") == 384
        assert private_key.get("encoding") == "PKCS8"
