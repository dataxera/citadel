# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
import gzip
import json
from typing import Any

import yaml


def normalize_argo_source(source: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize an ArgoCD Application spec.source dict for drift comparison."""
    if not isinstance(source, dict):
        return {}
    helm_cfg = source.get("helm") if isinstance(source.get("helm"), dict) else {}
    raw_values = helm_cfg.get("values")
    parsed_values: Any = {}
    if isinstance(raw_values, str) and raw_values.strip():
        try:
            parsed_values = yaml.safe_load(raw_values) or {}
        except yaml.YAMLError:
            parsed_values = raw_values.strip()
    elif isinstance(helm_cfg.get("valuesObject"), dict):
        parsed_values = helm_cfg["valuesObject"]
    return {
        "repoURL": str(source.get("repoURL") or "").rstrip("/"),
        "chart": str(source.get("chart") or ""),
        "path": str(source.get("path") or ""),
        "targetRevision": str(source.get("targetRevision") or ""),
        "values": parsed_values,
        "parameters": helm_cfg.get("parameters") or [],
    }


def has_argo_source_drift(
    expected_source: dict[str, Any] | None,
    app_obj: dict[str, Any] | None,
) -> bool:
    """Return True when a live ArgoCD Application spec.source differs from expected."""
    if not expected_source or not isinstance(app_obj, dict):
        return False
    live_source = app_obj.get("spec", {}).get("source")
    if not isinstance(live_source, dict):
        return False
    return normalize_argo_source(expected_source) != normalize_argo_source(live_source)


def extract_argo_app_sources(manifest: str) -> dict[str, dict[str, Any]]:
    """Extract {app_name: spec.source} for all ArgoCD Applications in a YAML manifest."""
    sources: dict[str, dict[str, Any]] = {}
    if not manifest or not manifest.strip():
        return sources
    for doc in yaml.safe_load_all(manifest):
        if not isinstance(doc, dict):
            continue
        api_version = str(doc.get("apiVersion") or "")
        if doc.get("kind") != "Application" or not api_version.startswith("argoproj.io/"):
            continue
        app_name = doc.get("metadata", {}).get("name")
        source = doc.get("spec", {}).get("source")
        if app_name and isinstance(source, dict):
            sources[app_name] = source
    return sources


def extract_helm_chart_version(secrets_items: list[Any] | None, release_name: str) -> str | None:
    """Extract the deployed Helm chart version from sh.helm.release.v1.<release>.v* secrets."""
    if not secrets_items:
        return None

    prefix = f"sh.helm.release.v1.{release_name}.v"
    best_rev = -1
    best_secret = None
    for secret in secrets_items:
        name = getattr(getattr(secret, "metadata", None), "name", "") or ""
        if not name.startswith(prefix):
            continue
        try:
            rev = int(name[len(prefix):])
        except ValueError:
            rev = 0
        if rev >= best_rev:
            best_rev = rev
            best_secret = secret

    if best_secret is None:
        return None

    data = getattr(best_secret, "data", None)
    if not isinstance(data, dict):
        return None
    raw_release = data.get("release")
    if not isinstance(raw_release, str) or not raw_release:
        return None

    try:
        # Kubernetes secret data is base64-encoded, and Helm v3 wraps gzipped JSON in base64.
        decoded_k8s = base64.b64decode(raw_release)
        decoded_helm = base64.b64decode(decoded_k8s)
        release_json = json.loads(gzip.decompress(decoded_helm).decode("utf-8"))
        version = release_json.get("chart", {}).get("metadata", {}).get("version")
        return str(version) if version else None
    except Exception:
        return None
