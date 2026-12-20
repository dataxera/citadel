# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import re
from collections.abc import Sequence
from typing import Any
from sqlmodel import Field, Column
from sqlalchemy import text
from sqlalchemy_utils import JSONType
from citadel.fw.model import NamedBase

_K8S_VERSION_SPEC_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$")

CLUSTER_INTEGRATION_COMPONENT_MAP: dict[str, str] = {
    "argocd": "argocd",
    "cert_manager": "cert-manager",
    "cnpg": "cnpg",
    "envoy_gateway": "envoy-gateway",
    "kafka_operator": "kafka-operator",
    "nifikop": "nifikop-operator",
    "doris_operator": "doris-operator",
    "fdb_operator": "fdb-operator",
    "kube_prometheus_stack": "kube-prometheus-stack",
}


def parse_k8s_version(version_str: str | None) -> tuple[int, int, int | None] | None:
    """Parse a Kubernetes version string into (major, minor, patch | None).

    Accepts spec strings like ``1.31`` or ``v1.31.2`` as well as cluster
    ``git_version`` strings with distro/build suffixes like ``v1.31.4+k3s1``
    or ``v1.30.8-eks-a1b2c3``.
    """
    if not version_str or not isinstance(version_str, str):
        return None
    cleaned = version_str.strip()
    if not cleaned:
        return None
    if cleaned[0] in ("v", "V"):
        cleaned = cleaned[1:]
    base = re.split(r"[+\-]", cleaned, maxsplit=1)[0]
    match = _K8S_VERSION_SPEC_RE.match(base)
    if not match:
        return None
    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3)) if match.group(3) is not None else None
    return major, minor, patch


class Stack(NamedBase, table=True):
    __tablename__ = "dxc_stack"

    version: str = Field(sa_column_kwargs={"unique": True})
    supported_k8s_versions: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSONType(), nullable=False, server_default=text("'[]'")),
    )
    configuration: dict[str, Any] = Field(default_factory=dict, sa_type=JSONType())

    def is_k8s_version_compatible(self, k8s_version: str | None) -> bool:
        """Return True if k8s_version satisfies supported_k8s_versions.

        An empty ``supported_k8s_versions`` list is unconstrained and compatible
        with any Kubernetes version. A missing/unknown ``k8s_version`` also
        returns True because compatibility cannot be disproven yet.
        """
        if not self.supported_k8s_versions:
            return True
        if not k8s_version:
            return True

        parsed_cluster = parse_k8s_version(k8s_version)
        if parsed_cluster is None:
            return False
        c_major, c_minor, c_patch = parsed_cluster

        for spec in self.supported_k8s_versions:
            parsed_spec = parse_k8s_version(spec)
            if parsed_spec is None:
                continue
            s_major, s_minor, s_patch = parsed_spec
            if s_patch is None:
                if (c_major, c_minor) == (s_major, s_minor):
                    return True
            elif (c_major, c_minor, c_patch) == (s_major, s_minor, s_patch):
                return True
        return False

    def get_image_for_component(self, component_name: str, image_key: str = "main") -> tuple[str | None, str | None]:
        """
        Returns (image_repository, image_tag) for the given component and image key.
        """
        components = self.configuration.get("components", {})
        comp = components.get(component_name)
        if not comp:
            return None, None
        images = comp.get("images", {})
        img_info = images.get(image_key)
        if not img_info:
            return None, None
        return img_info.get("repository"), img_info.get("tag")

    def get_package_type_for_component(self, component_name: str) -> str | None:
        """
        Returns the package type ('helm' or 'yml') for the given component, or None if not found.
        """
        components = self.configuration.get("components", {})
        comp = components.get(component_name)
        if not comp:
            return None
        package_type = comp.get("package_type")
        if package_type in ("helm", "yml"):
            return package_type
        if comp.get("charts") or comp.get("chart_version"):
            return "helm"
        return "yml"

    def get_custom_config(self, component_name: str) -> dict[str, Any]:
        """
        Returns custom configuration dict for the given component.
        """
        components = self.configuration.get("components", {})
        comp = components.get(component_name)
        if not comp:
            return {}
        return comp.get("custom_config", {})

    def get_chart_version_for_component(self, component_name: str) -> str | None:
        """
        Returns the chart version for the given component.
        """
        components = self.configuration.get("components", {})
        comp = components.get(component_name)
        if not comp:
            return None
        version = comp.get("chart_version")
        if not version:
            charts = comp.get("charts", {})
            main_chart = charts.get("main", {})
            version = main_chart.get("version")
        return version

    def get_chart_for_component(
        self, component_name: str, chart_key: str = "main"
    ) -> tuple[str | None, str | None, str | None]:
        """
        Returns (repo_url, chart_name, chart_version) for the given component and chart key.
        """
        components = self.configuration.get("components", {})
        comp = components.get(component_name)
        if not comp:
            return None, None, None
        charts = comp.get("charts", {})
        chart_info = charts.get(chart_key)
        if not chart_info:
            return None, None, None
        return chart_info.get("repo"), chart_info.get("chart"), chart_info.get("version")

    def get_cluster_integrations(self, known_keys: Sequence[str] | None = None) -> list[str]:
        """Return cluster integration keys supported by this stack.

        Uses explicit ``configuration.cluster_integrations`` when present. For legacy
        stacks that define ``configuration.components`` without an explicit list,
        infers supported integrations from the component definitions. Returns an empty
        list when neither is specified so callers can apply their default set.
        """
        config = self.configuration if isinstance(self.configuration, dict) else {}
        explicit = config.get("cluster_integrations")
        if isinstance(explicit, list):
            cleaned = [str(item) for item in explicit if isinstance(item, str) and item.strip()]
            if known_keys is not None:
                allowed = set(cleaned)
                return [key for key in known_keys if key in allowed]
            return cleaned

        components = config.get("components")
        if isinstance(components, dict) and components:
            inferred = [
                key
                for key, comp_name in CLUSTER_INTEGRATION_COMPONENT_MAP.items()
                if comp_name in components
            ]
            if known_keys is not None:
                allowed = set(inferred)
                return [key for key in known_keys if key in allowed]
            return inferred

        return []

    def supports_cluster_integration(self, key: str) -> bool:
        """Return True if this stack supports the given cluster integration key."""
        supported = self.get_cluster_integrations()
        if not supported:
            return key != "fdb_operator"
        return key in supported

    def get_project_integrations(self, known_keys: Sequence[str] | None = None) -> list[str]:
        """Return project integration keys supported by this stack.

        Uses explicit ``configuration.project_integrations`` when present. Returns an
        empty list when unspecified so callers can apply the full default set.
        """
        config = self.configuration if isinstance(self.configuration, dict) else {}
        explicit = config.get("project_integrations")
        if isinstance(explicit, list):
            cleaned = [str(item) for item in explicit if isinstance(item, str) and item.strip()]
            if known_keys is not None:
                allowed = set(cleaned)
                return [key for key in known_keys if key in allowed]
            return cleaned
        return []

    def supports_project_integration(self, key: str) -> bool:
        """Return True if this stack supports the given project integration key."""
        supported = self.get_project_integrations()
        if not supported:
            return True
        return key in supported


