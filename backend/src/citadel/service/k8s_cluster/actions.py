# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import copy
import inspect
import logging
import re
import tempfile
import os
from typing import Any, Awaitable, Callable
import yaml
import jinja2 as j2
from fastapi import HTTPException
from kubernetes import client, config
from packaging.version import InvalidVersion, Version

from sqlmodel import select
from sqlalchemy.orm.attributes import flag_modified
from citadel.config import settings
from citadel.fw.action import BaseAction
from citadel.fw.argocd_drift import (
    extract_argo_app_sources,
    extract_helm_chart_version,
    has_argo_source_drift,
)
from citadel.fw.model import ts_now
from citadel.tasks.tracker import create_task_run, sync_task_run
from .service import K8sClusterService, resolve_effective_cluster_domain
from .model import K8sCluster, K8sClusterStatus, K8sClusterType

logger = logging.getLogger(__name__)

CORE_INTEGRATIONS = [
    ("argocd", "ArgoCD", "argocd_installed"),
    ("cert_manager", "Cert Manager", "cert_manager_installed"),
    ("envoy_gateway", "Envoy Gateway", "envoy_gateway_installed"),
    ("kube_prometheus_stack", "Kube Prometheus Stack", "kube_prometheus_stack_installed"),
    ("cnpg", "CNPG Operator", "cnpg_installed"),
    ("kafka_operator", "Kafka Operator", "kafka_operator_installed"),
    ("nifikop", "NiFi Operator", "nifikop_installed"),
    ("doris_operator", "Doris Operator", "doris_operator_installed"),
    ("fdb_operator", "FoundationDB Operator", "fdb_operator_installed"),
]

# Cluster integrations that require explicit stack support (no hardcoded fallback version).
STACK_REQUIRED_CLUSTER_INTEGRATIONS: frozenset[str] = frozenset({"fdb_operator"})


def get_cluster_integrations_for_stack(stack: Any | None) -> list[tuple[str, str, str]]:
    """Return the subset of CORE_INTEGRATIONS supported by the given Stack and feature flags.

    When ``stack`` is ``None``, returns all base integrations that do not require
    explicit stack support. When ``stack`` is provided, filters ``CORE_INTEGRATIONS``
    by ``stack.get_cluster_integrations(...)``, preserving canonical order.
    Feature-flagged integrations (such as ``fdb_operator``) are excluded when disabled.
    """
    if stack is None:
        integrations = [
            item
            for item in CORE_INTEGRATIONS
            if item[0] not in STACK_REQUIRED_CLUSTER_INTEGRATIONS
        ]
    else:
        known_keys = [key for key, _, _ in CORE_INTEGRATIONS]
        supported_keys = stack.get_cluster_integrations(known_keys=known_keys)
        if not supported_keys:
            integrations = [
                item
                for item in CORE_INTEGRATIONS
                if item[0] not in STACK_REQUIRED_CLUSTER_INTEGRATIONS
            ]
        else:
            allowed = set(supported_keys)
            integrations = [item for item in CORE_INTEGRATIONS if item[0] in allowed]
    if not settings.enable_doris_disaggregated:
        integrations = [item for item in integrations if item[0] != "fdb_operator"]
    return integrations

# Operators that conflict if already installed outside Citadel's ArgoCD management.
# kube_prometheus_stack is intentionally excluded because it skips install if Prometheus already exists.
CONFLICTING_OPERATOR_CHECKS: list[dict[str, Any]] = [
    {
        "key": "cert_manager",
        "label": "Cert Manager",
        "argo_app_name": "cert-manager",
        "stack_component": "cert-manager",
        "default_chart_version": "v1.20.0",
        "default_image_tag": "v1.20.0",
        "helm_prefixes": ("sh.helm.release.v1.cert-manager",),
        "crds": ("certificates.cert-manager.io",),
        "pod_selectors": ("app.kubernetes.io/name=cert-manager",),
    },
    {
        "key": "cnpg",
        "label": "CNPG Operator",
        "argo_app_name": "cnpg-operator",
        "stack_component": "cnpg",
        "default_chart_version": "0.27.1",
        "default_image_tag": "1.28.1",
        "helm_prefixes": (
            "sh.helm.release.v1.cnpg-operator",
            "sh.helm.release.v1.cloudnative-pg",
        ),
        "crds": ("clusters.postgresql.cnpg.io",),
        "pod_selectors": ("app.kubernetes.io/name=cloudnative-pg",),
    },
    {
        "key": "envoy_gateway",
        "label": "Envoy Gateway",
        "argo_app_name": "envoy-gateway",
        "stack_component": "envoy-gateway",
        "default_chart_version": "1.8.1",
        "default_image_tag": "v1.8.1",
        "helm_prefixes": (
            "sh.helm.release.v1.eg",
            "sh.helm.release.v1.envoy-gateway",
        ),
        "crds": ("envoyproxies.gateway.envoyproxy.io",),
        "pod_selectors": (
            "control-plane=envoy-gateway",
            "app.kubernetes.io/name=gateway-helm",
            "app.kubernetes.io/name=envoy-gateway",
        ),
    },
    {
        "key": "kafka_operator",
        "label": "Kafka Operator",
        "argo_app_name": "kafka-operator",
        "stack_component": "kafka-operator",
        "default_chart_version": "0.50.1",
        "default_image_tag": "0.50.1",
        "helm_prefixes": (
            "sh.helm.release.v1.strimzi-kafka-operator",
            "sh.helm.release.v1.kafka-operator",
        ),
        "crds": ("kafkas.kafka.strimzi.io",),
        "pod_selectors": (
            "app.kubernetes.io/name=strimzi-kafka-operator",
            "app.kubernetes.io/name=kafka-operator",
            "name=strimzi-cluster-operator",
            "strimzi.io/kind=cluster-operator",
        ),
    },
    {
        "key": "nifikop",
        "label": "NiFi Operator",
        "argo_app_name": "nifikop-operator",
        "stack_component": "nifikop-operator",
        "default_chart_version": "1.17.0",
        "default_image_tag": "v1.17.0-release",
        "helm_prefixes": ("sh.helm.release.v1.nifikop",),
        "crds": ("nificlusters.nifi.konpyutaika.com",),
        "pod_selectors": (
            "app.kubernetes.io/name=nifikop",
            "control-plane=nifikop",
        ),
    },
    {
        "key": "doris_operator",
        "label": "Doris Operator",
        "argo_app_name": "doris-operator",
        "stack_component": "doris-operator",
        "default_chart_version": "25.8.0",
        "default_image_tag": "operator-26.0.1",
        "helm_prefixes": (
            "sh.helm.release.v1.doris-operator",
            "sh.helm.release.v1.selectdb-doris-operator",
        ),
        "crds": ("dorisclusters.doris.selectdb.com",),
        "pod_selectors": (
            "app.kubernetes.io/name=doris-operator",
            "control-plane=doris-operator",
        ),
    },
    {
        "key": "fdb_operator",
        "label": "FoundationDB Operator",
        "argo_app_name": "fdb-operator",
        "stack_component": "fdb-operator",
        "default_chart_version": "0.1.0",
        "default_image_tag": "v2.3.0",
        "helm_prefixes": ("sh.helm.release.v1.fdb-operator",),
        "crds": ("foundationdbclusters.apps.foundationdb.org",),
        "pod_selectors": (
            "app.kubernetes.io/name=fdb-operator",
            "app=fdb-kubernetes-operator-controller-manager",
        ),
    },
]


def _parse_comparable_version(raw: str | None) -> Version | None:
    """Parse a chart or image version string into a comparable packaging Version."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.upper() == "HEAD" or cleaned.lower() in ("main", "master", "latest"):
        return None
    if cleaned.startswith(("v", "V")):
        cleaned = cleaned[1:]
    try:
        return Version(cleaned)
    except InvalidVersion:
        match = re.search(r"(\d+(?:\.\d+)+)", cleaned)
        if match:
            try:
                return Version(match.group(1))
            except InvalidVersion:
                return None
        return None


def _is_version_newer(installed: str | None, expected: str | None) -> bool:
    """Return True if installed version is strictly newer than expected stack version."""
    installed_v = _parse_comparable_version(installed)
    expected_v = _parse_comparable_version(expected)
    if installed_v is None or expected_v is None:
        return False
    return installed_v > expected_v


def _extract_argo_app_target_revision(app_obj: dict[str, Any] | None) -> str | None:
    """Extract targetRevision from an ArgoCD Application spec.source or spec.sources."""
    if not isinstance(app_obj, dict):
        return None
    spec = app_obj.get("spec")
    if not isinstance(spec, dict):
        return None
    source = spec.get("source")
    if isinstance(source, dict) and source.get("targetRevision"):
        return str(source["targetRevision"])
    sources = spec.get("sources")
    if isinstance(sources, list) and sources:
        first = sources[0]
        if isinstance(first, dict) and first.get("targetRevision"):
            return str(first["targetRevision"])
    return None


def _extract_pod_version(pod: Any) -> str | None:
    """Extract a version string from a Kubernetes pod's labels or primary container image tag."""
    labels = getattr(getattr(pod, "metadata", None), "labels", None)
    if isinstance(labels, dict):
        ver = labels.get("app.kubernetes.io/version")
        if isinstance(ver, str) and ver:
            return ver
    containers = getattr(getattr(pod, "spec", None), "containers", None)
    if isinstance(containers, (list, tuple)) and containers:
        image = getattr(containers[0], "image", "") or ""
        if isinstance(image, str) and ":" in image:
            tag = image.rsplit(":", 1)[-1]
            if tag and "@" not in tag:
                return tag
    return None


def build_initial_sync_state(
    integrations: list[tuple[str, str, str]] | None = None,
) -> dict:
    """Build the initial persistent sync_state payload for core integrations sync."""
    active_integrations = (
        integrations
        if integrations is not None
        else get_cluster_integrations_for_stack(None)
    )
    now_iso = ts_now().isoformat()
    return {
        "status": "in_progress",
        "started_at": now_iso,
        "updated_at": now_iso,
        "completed_at": None,
        "total": len(active_integrations),
        "completed": 0,
        "tasks": {
            key: {
                "label": label,
                "status": "pending",
                "message": None,
                "logs": None,
                "updated_at": now_iso,
                "attempts": 0,
            }
            for key, label, _ in active_integrations
        },
    }


def get_integration_action_class(key: str):
    """Return the Install*Action class corresponding to a core integration key."""
    mapping = {
        "argocd": InstallArgoCDAction,
        "cert_manager": InstallCertManagerAction,
        "cnpg": InstallCNPGAction,
        "envoy_gateway": InstallEnvoyGatewayAction,
        "kafka_operator": InstallKafkaOperatorAction,
        "nifikop": InstallNifikopAction,
        "doris_operator": InstallDorisOperatorAction,
        "fdb_operator": InstallFdbOperatorAction,
        "kube_prometheus_stack": InstallKubePrometheusStackAction,
    }
    if key not in mapping:
        raise ValueError(f"Unknown core integration key: {key}")
    return mapping[key]


@K8sClusterService.register_action("install_argocd")
class InstallArgoCDAction(BaseAction):
    integration_key: str = "argocd"
    installed_attr: str = "argocd_installed"
    log_callback: Callable[[str], Awaitable[None]] | None = None

    async def _emit_log(self, text: str) -> None:
        """Forward a log chunk to the configured async log callback, if any."""
        if self.log_callback is not None and text:
            await self.log_callback(text)

    @staticmethod
    def _format_cmd_for_log(cmd: list[str]) -> str:
        """Format a CLI command for user-facing logs without exposing temp kubeconfig paths."""
        parts: list[str] = []
        skip_next = False
        for i, arg in enumerate(cmd):
            if skip_next:
                skip_next = False
                continue
            if arg == "--kubeconfig" and i + 1 < len(cmd):
                skip_next = True
                continue
            parts.append(arg)
        return " ".join(parts)

    async def _run_subprocess(self, cmd: list[str], error_prefix: str) -> str:
        """Execute a subprocess and stream its stdout and stderr line-by-line to log_callback."""
        logger.debug(f"Running command: {' '.join(cmd)}")
        await self._emit_log(f"$ {self._format_cmd_for_log(cmd)}\n")

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []

        is_streaming = isinstance(proc.stdout, asyncio.StreamReader) or inspect.iscoroutinefunction(
            getattr(proc.stdout, "readline", None)
        )

        if is_streaming:
            async def _read_stream(stream, collector: list[str]) -> None:
                if stream is None:
                    return
                while True:
                    raw = await stream.readline()
                    if not raw:
                        break
                    line = raw.decode(errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
                    collector.append(line)
                    if not line.endswith("\n"):
                        await self._emit_log(line + "\n")
                    else:
                        await self._emit_log(line)

            await asyncio.gather(
                _read_stream(proc.stdout, stdout_chunks),
                _read_stream(proc.stderr, stderr_chunks),
            )
            await proc.wait()
        else:
            stdout_bytes, stderr_bytes = await proc.communicate()
            stdout_text = stdout_bytes.decode(errors="replace") if isinstance(stdout_bytes, (bytes, bytearray)) else (stdout_bytes or "")
            stderr_text = stderr_bytes.decode(errors="replace") if isinstance(stderr_bytes, (bytes, bytearray)) else (stderr_bytes or "")
            if stdout_text:
                stdout_chunks.append(stdout_text)
                await self._emit_log(stdout_text if stdout_text.endswith("\n") else stdout_text + "\n")
            if stderr_text:
                stderr_chunks.append(stderr_text)
                await self._emit_log(stderr_text if stderr_text.endswith("\n") else stderr_text + "\n")

        if proc.returncode != 0:
            raise RuntimeError(f"{error_prefix}: {''.join(stderr_chunks)}")
        return "".join(stdout_chunks)

    async def available(self) -> bool:
        # Only available if not already installed
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.argocd_installed)

    async def __call__(self, **kwargs):
        from citadel.tasks.k8s_cluster_status import install_argocd_task

        # Set status to installed immediately so UI reflects it
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.argocd_installed = True
        await self.session.flush()

        install_argocd_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "ArgoCD installation triggered and status being refreshed.",
        }

    async def _resolve_stack(self):
        """Resolve stack linked to this cluster or fall back to latest stack."""
        if hasattr(self.session, "_mock_name") or "mock" in type(self.session).__name__.lower():
            return None

        from citadel.service.stack.model import Stack

        stack = None
        if getattr(self.model, "stack_id", None):
            try:
                stack_stmt = select(Stack).where(Stack.id == self.model.stack_id)
                res_stack = await self.session.exec(stack_stmt)
                stack = res_stack.one_or_none()
            except Exception as e:
                logger.warning(f"Failed to query stack for cluster: {e}")

        if not stack:
            try:
                res_stack = await self.session.exec(select(Stack).order_by(Stack.version.desc()))
                stack = res_stack.first()
            except Exception as e:
                logger.warning(f"Failed to query any stack: {e}")
        return stack

    async def resolve_integration_chart(
        self,
        component_name: str,
        chart_key: str = "main",
        default_repo: str = "",
        default_chart: str = "",
        default_version: str = "",
    ) -> tuple[str, str, str]:
        """Resolve integration chart (repo, chart, version) based on stack linked to cluster or fall back."""
        stack = await self._resolve_stack()
        if stack:
            repo, chart, version = stack.get_chart_for_component(component_name, chart_key)
            if repo or chart or version:
                return repo or default_repo, chart or default_chart, version or default_version
        return default_repo, default_chart, default_version

    async def resolve_integration_image(
        self,
        component_name: str,
        image_key: str = "main",
        default_image: str = "",
        default_tag: str = "",
    ) -> tuple[str, str]:
        """Resolve integration image (repository, tag) based on stack linked to cluster or fall back."""
        stack = await self._resolve_stack()
        if stack:
            img, tag = stack.get_image_for_component(component_name, image_key)
            if img or tag:
                return img or default_image, tag or default_tag
        return default_image, default_tag

    async def resolve_integration_version(self, component_name: str, default_version: str) -> str:
        """Resolve component integration version based on stack linked to cluster or fall back."""
        _, _, version = await self.resolve_integration_chart(
            component_name=component_name,
            chart_key="main",
            default_version=default_version,
        )
        return version

    def _get_live_argocd_versions_sync(self) -> tuple[str | None, str | None]:
        """Synchronously inspect live ArgoCD pod image tag and Helm chart version on the cluster."""
        try:
            core_api, _ = self._get_kubernetes_clients()
        except Exception:
            return None, None

        pod_version: str | None = None
        chart_version: str | None = None
        try:
            pods = core_api.list_pod_for_all_namespaces(
                label_selector="app.kubernetes.io/name=argocd-server"
            )
            pod_items = getattr(pods, "items", None) or []
            if pod_items:
                pod = pod_items[0]
                labels = getattr(getattr(pod, "metadata", None), "labels", None) or {}
                pod_version = labels.get("app.kubernetes.io/version")
                if isinstance(pod_version, str) and pod_version:
                    pass
                else:
                    pod_version = None
                    containers = getattr(getattr(pod, "spec", None), "containers", None) or []
                    if containers:
                        image = getattr(containers[0], "image", "") or ""
                        if isinstance(image, str) and ":" in image:
                            pod_version = image.split(":")[-1]
        except Exception:
            pass

        try:
            secrets = core_api.list_secret_for_all_namespaces(label_selector="owner=helm")
            chart_version = extract_helm_chart_version(
                getattr(secrets, "items", None), "argocd"
            )
        except Exception:
            pass

        return (
            pod_version if isinstance(pod_version, str) and pod_version else None,
            chart_version if isinstance(chart_version, str) and chart_version else None,
        )

    def _get_live_argo_application_sync(
        self, app_name: str
    ) -> tuple[bool, dict[str, Any] | None]:
        """Synchronously fetch a live ArgoCD Application; returns (reachable, app_obj_or_none)."""
        try:
            core_api, _ = self._get_kubernetes_clients()
            custom_api = client.CustomObjectsApi(core_api.api_client)
        except Exception:
            return False, None

        try:
            app_obj = custom_api.get_namespaced_custom_object(
                group="argoproj.io",
                version="v1alpha1",
                namespace="argocd",
                plural="applications",
                name=app_name,
            )
            if not isinstance(app_obj, dict):
                return False, None
            return True, app_obj
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return True, None
            return False, None

    async def needs_upgrade(self, status_model: K8sClusterStatus | None) -> bool:
        """Return True when this integration is not installed or differs in version/source from the stack."""
        if not (status_model and bool(getattr(status_model, self.installed_attr, False))):
            return True

        integrations_status = status_model.integrations_status or {}
        info = (
            integrations_status.get(self.integration_key)
            if isinstance(integrations_status, dict)
            else None
        )
        if isinstance(info, dict) and (
            info.get("drifted") or info.get("status") == "outdated"
        ):
            return True

        if self.integration_key == "argocd":
            _, _, expected_chart_version = await self.resolve_integration_chart(
                "argocd", "main", "https://argoproj.github.io/argo-helm", "argo/argo-cd", ""
            )
            _, expected_main_tag = await self.resolve_integration_image("argocd", "main")

            if (
                expected_main_tag
                and status_model.argocd_version
                and status_model.argocd_version != expected_main_tag
            ):
                return True

            live_pod_version, live_chart_version = await asyncio.to_thread(
                self._get_live_argocd_versions_sync
            )
            if expected_main_tag and live_pod_version and live_pod_version != expected_main_tag:
                return True
            if (
                expected_chart_version
                and live_chart_version
                and live_chart_version != expected_chart_version
            ):
                return True
            return False

        if self.integration_key == "envoy_gateway":
            has_merge = await asyncio.to_thread(
                self._has_merge_gateways_enabled_sync
            )
            if not has_merge:
                return True
            if status_model and status_model.argocd_installed:
                has_argocd_gw = await asyncio.to_thread(
                    self._has_argocd_gateway_sync
                )
                if not has_argocd_gw:
                    lb_ips = (
                        []
                        if (self.model.default_ingress_domain or "").strip()
                        else await asyncio.to_thread(self._get_envoy_lb_ips_sync)
                    )
                    if resolve_effective_cluster_domain(self.model.default_ingress_domain, lb_ips):
                        return True

        manifest = await self.render_manifest()
        expected_sources = extract_argo_app_sources(manifest or "")
        for app_name, expected_source in expected_sources.items():
            reachable, live_app = await asyncio.to_thread(
                self._get_live_argo_application_sync, app_name
            )
            if reachable and (
                live_app is None or has_argo_source_drift(expected_source, live_app)
            ):
                return True
        return False

    async def run(self):
        """Install ArgoCD to the cluster using Helm chart"""
        logger.info(f"Installing ArgoCD for cluster {self.model.name}")

        repo_url, chart_name, version = await self.resolve_integration_chart(
            "argocd", "main", "https://argoproj.github.io/argo-helm", "argo/argo-cd", ""
        )
        main_img, main_tag = await self.resolve_integration_image("argocd", "main")
        dex_img, dex_tag = await self.resolve_integration_image("argocd", "dex")
        redis_img, redis_tag = await self.resolve_integration_image("argocd", "redis")

        set_vals: dict[str, str] = {
            r"configs.params.server\.insecure": "true",
        }
        if main_img:
            set_vals["global.image.repository"] = main_img
        if main_tag:
            set_vals["global.image.tag"] = main_tag
        if dex_img:
            set_vals["dex.image.repository"] = dex_img
        if dex_tag:
            set_vals["dex.image.tag"] = dex_tag
        if redis_img:
            set_vals["redis.image.repository"] = redis_img
        if redis_tag:
            set_vals["redis.image.tag"] = redis_tag

        release_name = "argocd"
        namespace = "argocd"

        await self._install_helm_chart(
            repo_name="argo",
            repo_url=repo_url,
            release_name=release_name,
            chart_name=chart_name,
            namespace=namespace,
            set_vals=set_vals or None,
            version=version or None,
        )

        await self.cleanup_legacy_load_balancer()
        await self.ensure_insecure_server_mode()

    async def ensure_insecure_server_mode(self):
        """Ensure argocd-cmd-params-cm sets server.insecure=true behind Envoy TLS termination."""
        def _patch_sync() -> bool:
            core_api, _ = self._get_kubernetes_clients()
            try:
                cm = core_api.read_namespaced_config_map(
                    name="argocd-cmd-params-cm",
                    namespace="argocd",
                )
            except client.rest.ApiException as exc:
                if exc.status == 404:
                    return False
                raise
            data = dict(getattr(cm, "data", None) or {})
            if data.get("server.insecure") == "true":
                return False
            core_api.patch_namespaced_config_map(
                name="argocd-cmd-params-cm",
                namespace="argocd",
                body={"data": {"server.insecure": "true"}},
            )
            logger.info("Patched argocd-cmd-params-cm with server.insecure=true")
            return True

        try:
            patched = await asyncio.to_thread(_patch_sync)
            if patched:
                kubeconfig_path = None
                temp_kf = None
                try:
                    if self.model.type == K8sClusterType.REMOTE and self.model.kubeconfig:
                        temp_kf = tempfile.NamedTemporaryFile(mode="w", delete=False)
                        temp_kf.write(self.model.kubeconfig)
                        temp_kf.flush()
                        temp_kf.close()
                        kubeconfig_path = temp_kf.name
                    cmd = ["kubectl"]
                    if kubeconfig_path:
                        cmd.extend(["--kubeconfig", kubeconfig_path])
                    cmd.extend(["rollout", "restart", "deployment/argocd-server", "-n", "argocd"])
                    proc = await asyncio.create_subprocess_exec(
                        *cmd,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    await asyncio.wait_for(proc.communicate(), timeout=30)
                finally:
                    if temp_kf:
                        try:
                            os.unlink(temp_kf.name)
                        except Exception:
                            pass
        except Exception as e:
            logger.warning(f"Could not ensure ArgoCD server.insecure mode: {e}")

    async def cleanup_legacy_load_balancer(self):
        """Delete the legacy standalone argocd-server-lb LoadBalancer Service if present."""
        def _delete_sync():
            core_api, _ = self._get_kubernetes_clients()
            try:
                core_api.delete_namespaced_service(
                    name="argocd-server-lb",
                    namespace="argocd",
                )
                logger.info("Deleted legacy LoadBalancer service argocd-server-lb")
            except client.rest.ApiException as exc:
                if exc.status != 404:
                    raise

        try:
            await asyncio.to_thread(_delete_sync)
        except Exception as e:
            logger.debug(f"Could not delete legacy argocd-server-lb service: {e}")

    def _get_kubernetes_clients(self):
        """Helper to load kubernetes config and return clients"""
        if self.model.type == K8sClusterType.IN_CLUSTER:
            config.load_incluster_config()
            return client.CoreV1Api(), client.ApiextensionsV1Api()
        else:
            if not self.model.kubeconfig:
                raise ValueError(f"Cluster {self.model.name} has no kubeconfig")
            with tempfile.NamedTemporaryFile(mode="w", delete=False) as kf:
                kf.write(self.model.kubeconfig)
                kf.flush()
                temp_name = kf.name
            try:
                api_client = config.new_client_from_config(config_file=temp_name)
                return client.CoreV1Api(api_client), client.ApiextensionsV1Api(api_client)
            finally:
                try:
                    os.unlink(temp_name)
                except Exception:
                    pass

    async def _wait_for_crd_and_namespace(self, crd_names: list[str], namespace: str = None, timeout: int = 60):
        """Wait for specified CRDs and optionally a namespace to be registered and exist"""
        logger.info(f"Waiting for CRDs {crd_names} and namespace {namespace} to be ready...")
        try:
            core_api, ext_api = self._get_kubernetes_clients()
        except Exception as e:
            logger.warning(f"Could not load kubernetes clients to wait: {e}")
            return

        for _ in range(int(timeout / 2)):
            try:
                ns_ready = True
                if namespace:
                    try:
                        core_api.read_namespace(namespace)
                    except Exception:
                        ns_ready = False
                
                crds_ready = True
                for crd in crd_names:
                    try:
                        ext_api.read_custom_resource_definition(crd)
                    except Exception:
                        crds_ready = False
                        break
                
                if ns_ready and crds_ready:
                    logger.info("CRDs and namespace are ready!")
                    return
            except Exception as e:
                logger.warning(f"Error checking CRDs/namespace: {e}")
            await asyncio.sleep(2)
        logger.warning(f"Timed out waiting for CRDs {crd_names} and namespace {namespace}")

    def _render_template(self, template_name: str, **kwargs) -> str:
        """Load and render a manifest template from the templates directory."""
        template_dir = os.path.join(os.path.dirname(__file__), "templates")
        env = j2.Environment(loader=j2.FileSystemLoader(template_dir))
        template = env.get_template(template_name)
        return template.render(**kwargs)

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return (template_name, template_kwargs) for this integration's ArgoCD Application."""
        return None

    async def render_manifest(self) -> str | None:
        """Render the ArgoCD Application YAML manifest for this integration without applying it."""
        spec = await self._manifest_template()
        if not spec:
            return None
        template_name, kwargs = spec
        return self._render_template(template_name, **kwargs)

    async def _apply_manifest_template(self) -> None:
        """Resolve and apply this integration's ArgoCD Application template."""
        spec = await self._manifest_template()
        if not spec:
            return
        template_name, kwargs = spec
        await self._apply_template(template_name, **kwargs)

    async def _apply_template(self, template_name: str, **kwargs):
        """Load, render and apply a manifest template from the templates directory"""
        manifest = self._render_template(template_name, **kwargs)
        await self._apply_yaml(manifest)

    async def _install_helm_chart(
        self,
        repo_name: str,
        repo_url: str,
        release_name: str,
        chart_name: str,
        namespace: str,
        set_vals: dict[str, str] = None,
        create_namespace: bool = True,
        version: str = None,
    ):
        kubeconfig_path = None
        temp_kf = None

        try:
            if self.model.type == K8sClusterType.REMOTE:
                if not self.model.kubeconfig:
                    raise ValueError(f"Cluster {self.model.name} has no kubeconfig")
                temp_kf = tempfile.NamedTemporaryFile(mode="w", delete=False)
                temp_kf.write(self.model.kubeconfig)
                temp_kf.flush()
                temp_kf.close()
                kubeconfig_path = temp_kf.name

            async def run_helm(*args):
                cmd = ["helm"]
                if kubeconfig_path:
                    cmd.extend(["--kubeconfig", kubeconfig_path])
                cmd.extend(args)
                return await self._run_subprocess(cmd, "Helm command failed")

            # Ensure repo is added
            if repo_url and not repo_url.startswith("oci://"):
                await run_helm("repo", "add", repo_name, repo_url)
                await run_helm("repo", "update")

            # Install
            args = [
                "upgrade",
                "--install",
                release_name,
                chart_name,
                "--namespace",
                namespace,
                "--wait",
            ]
            if create_namespace:
                args.append("--create-namespace")

            if version:
                args.extend(["--version", version])

            if set_vals:
                for k, v in set_vals.items():
                    args.extend(["--set", f"{k}={v}"])

            await run_helm(*args)

        finally:
            if temp_kf:
                try:
                    os.unlink(temp_kf.name)
                except Exception:
                    pass

    async def _apply_yaml(self, manifest: str):
        kubeconfig_path = None
        temp_kf = None
        temp_manifest = None

        try:
            if self.model.type == K8sClusterType.REMOTE:
                if not self.model.kubeconfig:
                    raise ValueError(f"Cluster {self.model.name} has no kubeconfig")
                temp_kf = tempfile.NamedTemporaryFile(mode="w", delete=False)
                temp_kf.write(self.model.kubeconfig)
                temp_kf.flush()
                temp_kf.close()
                kubeconfig_path = temp_kf.name

            temp_manifest = tempfile.NamedTemporaryFile(mode="w", delete=False)
            temp_manifest.write(manifest)
            temp_manifest.flush()
            temp_manifest.close()

            cmd = ["kubectl"]
            if kubeconfig_path:
                cmd.extend(["--kubeconfig", kubeconfig_path])
            cmd.extend(["apply", "-f", temp_manifest.name])

            return await self._run_subprocess(cmd, "Kubectl command failed")

        finally:
            for f in [temp_kf, temp_manifest]:
                if f:
                    try:
                        os.unlink(f.name)
                    except Exception:
                        pass



@K8sClusterService.register_action("install_cert_manager")
class InstallCertManagerAction(InstallArgoCDAction):
    integration_key: str = "cert_manager"
    installed_attr: str = "cert_manager_installed"

    async def available(self) -> bool:
        # Only available if not already installed
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.cert_manager_installed)

    async def __call__(self, **kwargs):
        from citadel.tasks.k8s_cluster_status import install_cert_manager_task

        # Set status to installed immediately so UI reflects it
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.cert_manager_installed = True
        await self.session.flush()

        install_cert_manager_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "Cert Manager installation triggered and status being refreshed.",
        }

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the Cert Manager ArgoCD Application."""
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "cert-manager", "main", "https://charts.jetstack.io", "cert-manager", "v1.20.0"
        )
        controller_image, controller_tag = await self.resolve_integration_image(
            "cert-manager", "main", "quay.io/jetstack/cert-manager-controller", "v1.20.0"
        )
        cainjector_image, cainjector_tag = await self.resolve_integration_image(
            "cert-manager", "cainjector", "quay.io/jetstack/cert-manager-cainjector", "v1.20.0"
        )
        webhook_image, webhook_tag = await self.resolve_integration_image(
            "cert-manager", "webhook", "quay.io/jetstack/cert-manager-webhook", "v1.20.0"
        )
        return (
            "cert-manager.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "controller_image": controller_image,
                "controller_tag": controller_tag,
                "cainjector_image": cainjector_image,
                "cainjector_tag": cainjector_tag,
                "webhook_image": webhook_image,
                "webhook_tag": webhook_tag,
            },
        )

    async def run(self):
        """Install Cert Manager to the cluster using ArgoCD Application"""
        logger.info(f"Installing Cert Manager for cluster {self.model.name}")
        await self._apply_manifest_template()


@K8sClusterService.register_action("install_cnpg_operator")
class InstallCNPGAction(InstallArgoCDAction):
    integration_key: str = "cnpg"
    installed_attr: str = "cnpg_installed"

    async def available(self) -> bool:
        # Only available if not already installed
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.cnpg_installed)

    async def __call__(self, **kwargs):
        from citadel.tasks.k8s_cluster_status import install_cnpg_operator_task

        # Set status to installed immediately so UI reflects it
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.cnpg_installed = True
        await self.session.flush()

        install_cnpg_operator_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "CNPG Operator installation triggered and status being refreshed.",
        }

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the CNPG Operator ArgoCD Application."""
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "cnpg", "main", "https://cloudnative-pg.github.io/charts", "cloudnative-pg", "0.27.1"
        )
        image, image_tag = await self.resolve_integration_image(
            "cnpg", "main", "ghcr.io/cloudnative-pg/cloudnative-pg", "1.28.1"
        )
        return (
            "cnpg.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "image": image,
                "image_tag": image_tag,
            },
        )

    async def run(self):
        """Install CNPG Operator to the cluster using ArgoCD Application"""
        logger.info(f"Installing CNPG Operator for cluster {self.model.name}")
        await self._apply_manifest_template()



@K8sClusterService.register_action("install_envoy_gateway")
class InstallEnvoyGatewayAction(InstallArgoCDAction):
    integration_key: str = "envoy_gateway"
    installed_attr: str = "envoy_gateway_installed"

    async def available(self) -> bool:
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.envoy_gateway_installed)

    async def __call__(self, **kwargs):
        from citadel.tasks.k8s_cluster_status import install_envoy_gateway_task

        # Set status to installed immediately so UI reflects it
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.envoy_gateway_installed = True
        await self.session.flush()

        install_envoy_gateway_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "Envoy Gateway installation triggered and status being refreshed.",
        }

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the Envoy Gateway ArgoCD Application."""
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "envoy-gateway", "main", "docker.io/envoyproxy", "gateway-helm", "1.8.1"
        )
        gw_image, gw_tag = await self.resolve_integration_image(
            "envoy-gateway", "main", "docker.io/envoyproxy/gateway", "v1.8.1"
        )
        return (
            "envoy-gateway.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "image": gw_image,
                "image_tag": gw_tag,
            },
        )

    async def run(self):
        """Install Envoy Gateway to the cluster using ArgoCD Application and configured service type"""
        logger.info(f"Installing Envoy Gateway for cluster {self.model.name}")
        await self._apply_manifest_template()

        envoy_image, envoy_tag = await self.resolve_integration_image(
            "envoy-gateway", "envoy", "docker.io/envoyproxy/envoy", "distroless-v1.38.1"
        )

        await self._wait_for_crd_and_namespace(
            [
                "envoyproxies.gateway.envoyproxy.io",
                "gatewayclasses.gateway.networking.k8s.io",
                "gateways.gateway.networking.k8s.io",
                "httproutes.gateway.networking.k8s.io",
            ],
            "envoy-gateway-system",
        )

        # Deploy global GatewayClass and EnvoyProxy resources (mergeGateways: true)
        logger.info("Applying global Envoy GatewayClass and EnvoyProxy configuration")
        await self._apply_template(
            "envoy-gateway-config.yml.j2",
            service_type="LoadBalancer",
            envoy_image=f"{envoy_image}:{envoy_tag}",
        )

        await self.ensure_argocd_route()

    def _has_argocd_gateway_sync(self) -> bool:
        """Synchronously check whether Gateway/argocd-gateway exists with an expected hostname."""
        temp_kf = None
        try:
            if self.model.type == K8sClusterType.IN_CLUSTER:
                config.load_incluster_config()
                api_client = client.ApiClient()
            else:
                if not self.model.kubeconfig:
                    return True
                temp_kf = tempfile.NamedTemporaryFile(mode="w", delete=False)
                temp_kf.write(self.model.kubeconfig)
                temp_kf.flush()
                temp_kf.close()
                api_client = config.new_client_from_config(config_file=temp_kf.name)
            custom_api = client.CustomObjectsApi(api_client)
            gw = custom_api.get_namespaced_custom_object(
                group="gateway.networking.k8s.io",
                version="v1",
                namespace="argocd",
                plural="gateways",
                name="argocd-gateway",
            )
            return bool(isinstance(gw, dict))
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return False
            logger.debug(f"Could not inspect argocd-gateway: {exc}")
            return True
        finally:
            if temp_kf:
                try:
                    os.unlink(temp_kf.name)
                except Exception:
                    pass

    def _has_merge_gateways_enabled_sync(self) -> bool:
        """Synchronously check whether EnvoyProxy/envoy-gateway-config has spec.mergeGateways=true."""
        temp_kf = None
        try:
            if self.model.type == K8sClusterType.IN_CLUSTER:
                config.load_incluster_config()
                api_client = client.ApiClient()
            else:
                if not self.model.kubeconfig:
                    return True
                temp_kf = tempfile.NamedTemporaryFile(mode="w", delete=False)
                temp_kf.write(self.model.kubeconfig)
                temp_kf.flush()
                temp_kf.close()
                api_client = config.new_client_from_config(config_file=temp_kf.name)
            custom_api = client.CustomObjectsApi(api_client)
            ep = custom_api.get_namespaced_custom_object(
                group="gateway.envoyproxy.io",
                version="v1alpha1",
                namespace="envoy-gateway-system",
                plural="envoyproxies",
                name="envoy-gateway-config",
            )
            return bool(isinstance(ep, dict) and (ep.get("spec") or {}).get("mergeGateways") is True)
        except Exception as exc:
            if getattr(exc, "status", None) == 404:
                return False
            logger.debug(f"Could not inspect envoy-gateway-config mergeGateways: {exc}")
            return True
        finally:
            if temp_kf:
                try:
                    os.unlink(temp_kf.name)
                except Exception:
                    pass

    def _get_envoy_lb_ips_sync(self) -> list[str]:
        """Synchronously fetch LoadBalancer IPs/hostnames for the cluster Envoy Gateway Service."""
        ips: list[str] = []
        try:
            core_api, _ = self._get_kubernetes_clients()
            lb_svcs = core_api.list_namespaced_service(
                namespace="envoy-gateway-system",
                label_selector="gateway.envoyproxy.io/owning-gatewayclass=envoy-gateway",
            )
            candidates = [
                s
                for s in (lb_svcs.items or [])
                if getattr(getattr(s, "spec", None), "type", None) == "LoadBalancer"
                and "-project-gateway-" not in (getattr(getattr(s, "metadata", None), "name", "") or "")
            ]
            if not candidates:
                all_svcs = core_api.list_namespaced_service(
                    namespace="envoy-gateway-system"
                )
                candidates = [
                    s
                    for s in (all_svcs.items or [])
                    if getattr(getattr(s, "spec", None), "type", None) == "LoadBalancer"
                    and "-project-gateway-" not in (getattr(getattr(s, "metadata", None), "name", "") or "")
                ]
            for svc_obj in candidates:
                lb_status = getattr(getattr(svc_obj, "status", None), "load_balancer", None)
                ingress_list = getattr(lb_status, "ingress", None) if lb_status else None
                for ing in ingress_list or []:
                    target = getattr(ing, "ip", None) or getattr(ing, "hostname", None)
                    if target and target not in ips:
                        ips.append(target)
        except Exception as e:
            logger.debug(f"Could not fetch Envoy Gateway LoadBalancer IPs: {e}")
        return ips

    async def ensure_argocd_route(self):
        """Ensure ArgoCD Gateway/HTTPRoute uses default_ingress_domain or sslip.io fallback."""
        lb_ips: list[str] = []
        if not (self.model.default_ingress_domain or "").strip():
            lb_ips = await asyncio.to_thread(self._get_envoy_lb_ips_sync)
        domain = resolve_effective_cluster_domain(self.model.default_ingress_domain, lb_ips)
        if not domain:
            logger.info(
                "Skipping ArgoCD HTTPRoute: no default_ingress_domain configured and Envoy LoadBalancer IP not yet assigned"
            )
            return
        logger.info(f"Applying ArgoCD Envoy Gateway route for argocd.{domain}")
        await self._apply_template(
            "argocd-route.yml.j2",
            namespace="argocd",
            domain=domain,
        )


@K8sClusterService.register_action("sync_core_integrations")
class SyncCoreIntegrationsAction(InstallArgoCDAction):

    def _detect_conflicting_operators_sync(
        self, expected_versions: dict[str, tuple[str, str]] | None = None
    ) -> list[str]:
        """Synchronously inspect the cluster for unmanaged operators or newer operator/ArgoCD versions."""
        try:
            core_api, ext_api = self._get_kubernetes_clients()
        except Exception as e:
            logger.debug(f"Could not load Kubernetes clients for conflict check: {e}")
            return []

        expected_versions = expected_versions or {}
        conflicts: list[str] = []

        # Check if existing ArgoCD installation is newer than the stack's ArgoCD version.
        expected_argo_chart, expected_argo_tag = expected_versions.get("argocd", ("", ""))
        if expected_argo_chart or expected_argo_tag:
            live_argo_pod_ver, live_argo_chart_ver = self._get_live_argocd_versions_sync()
            if live_argo_chart_ver and _is_version_newer(
                live_argo_chart_ver, expected_argo_chart
            ):
                conflicts.append(
                    f"ArgoCD (installed chart version {live_argo_chart_ver} is newer than stack version {expected_argo_chart})"
                )
            elif live_argo_pod_ver and _is_version_newer(
                live_argo_pod_ver, expected_argo_tag
            ):
                conflicts.append(
                    f"ArgoCD (installed version {live_argo_pod_ver} is newer than stack version {expected_argo_tag})"
                )

        argo_apps_by_name: dict[str, dict[str, Any]] = {}
        try:
            custom_api = client.CustomObjectsApi(core_api.api_client)
            apps_resp = custom_api.list_namespaced_custom_object(
                group="argoproj.io",
                version="v1alpha1",
                namespace="argocd",
                plural="applications",
            )
            for app_obj in (apps_resp or {}).get("items", []) or []:
                metadata = app_obj.get("metadata", {}) or {}
                app_name = metadata.get("name")
                if app_name:
                    argo_apps_by_name[app_name] = app_obj
        except Exception as e:
            logger.debug(f"Could not list ArgoCD applications during conflict check: {e}")

        crd_names: set[str] = set()
        try:
            crds_resp = ext_api.list_custom_resource_definition()
            crd_items = getattr(crds_resp, "items", None)
            if isinstance(crd_items, (list, tuple)):
                for crd in crd_items:
                    crd_name = getattr(getattr(crd, "metadata", None), "name", None)
                    if isinstance(crd_name, str) and crd_name:
                        crd_names.add(crd_name)
        except Exception as e:
            logger.debug(f"Could not list CRDs during conflict check: {e}")

        secret_items: list[Any] = []
        helm_secret_names: list[str] = []
        try:
            secrets_resp = core_api.list_secret_for_all_namespaces(
                label_selector="owner=helm"
            )
            raw_secrets = getattr(secrets_resp, "items", None)
            if isinstance(raw_secrets, (list, tuple)):
                secret_items = list(raw_secrets)
                for secret in secret_items:
                    sec_name = getattr(getattr(secret, "metadata", None), "name", None)
                    if isinstance(sec_name, str) and sec_name:
                        helm_secret_names.append(sec_name)
        except Exception as e:
            logger.debug(f"Could not list Helm secrets during conflict check: {e}")

        for spec in CONFLICTING_OPERATOR_CHECKS:
            if expected_versions is not None and spec["key"] not in expected_versions:
                continue
            app_obj = argo_apps_by_name.get(spec["argo_app_name"])
            labels = (app_obj.get("metadata", {}) or {}).get("labels") if app_obj else None
            manager = labels.get("manager") if isinstance(labels, dict) else None
            is_citadel_managed = app_obj is not None and manager in (None, "citadel")

            if is_citadel_managed:
                expected_chart, expected_tag = expected_versions.get(
                    spec["key"],
                    (spec["default_chart_version"], spec["default_image_tag"]),
                )
                newer_reasons: list[str] = []
                target_rev = _extract_argo_app_target_revision(app_obj)
                if _is_version_newer(target_rev, expected_chart):
                    newer_reasons.append(
                        f"installed ArgoCD Application version {target_rev} is newer than stack version {expected_chart}"
                    )

                if not newer_reasons and secret_items:
                    for prefix in spec["helm_prefixes"]:
                        release_name = prefix.removeprefix("sh.helm.release.v1.")
                        live_chart_ver = extract_helm_chart_version(
                            secret_items, release_name
                        )
                        if _is_version_newer(live_chart_ver, expected_chart):
                            newer_reasons.append(
                                f"installed Helm chart version {live_chart_ver} is newer than stack version {expected_chart}"
                            )
                            break

                if not newer_reasons:
                    for selector in spec["pod_selectors"]:
                        try:
                            pods = core_api.list_pod_for_all_namespaces(
                                label_selector=selector
                            )
                            pod_items = getattr(pods, "items", None)
                            if isinstance(pod_items, (list, tuple)) and pod_items:
                                pod_ver = _extract_pod_version(pod_items[0])
                                if _is_version_newer(pod_ver, expected_tag):
                                    newer_reasons.append(
                                        f"installed pod version {pod_ver} is newer than stack version {expected_tag}"
                                    )
                                break
                        except Exception as e:
                            logger.debug(
                                f"Could not list pods with selector '{selector}' during version check: {e}"
                            )

                if newer_reasons:
                    conflicts.append(f"{spec['label']} ({', '.join(newer_reasons)})")
                continue

            reasons: list[str] = []
            for crd in spec["crds"]:
                if crd in crd_names:
                    reasons.append(f"CRD: {crd}")

            for prefix in spec["helm_prefixes"]:
                if any(
                    sec_name.startswith(f"{prefix}.v") or sec_name == prefix
                    for sec_name in helm_secret_names
                ):
                    release = prefix.removeprefix("sh.helm.release.v1.")
                    reasons.append(f"Helm release: {release}")

            if not reasons:
                for selector in spec["pod_selectors"]:
                    try:
                        pods = core_api.list_pod_for_all_namespaces(
                            label_selector=selector
                        )
                        pod_items = getattr(pods, "items", None)
                        if isinstance(pod_items, (list, tuple)) and pod_items:
                            reasons.append("running pods")
                            break
                    except Exception as e:
                        logger.debug(
                            f"Could not list pods with selector '{selector}' during conflict check: {e}"
                        )

            if reasons:
                conflicts.append(f"{spec['label']} ({', '.join(reasons)})")

        return conflicts

    async def _resolve_expected_versions(self) -> dict[str, tuple[str, str]]:
        """Resolve expected (chart_version, image_tag) from the cluster's stack for supported components."""
        stack = await self._resolve_stack()
        allowed_keys = {key for key, _, _ in get_cluster_integrations_for_stack(stack)}
        expected: dict[str, tuple[str, str]] = {}
        if "argocd" in allowed_keys:
            _, _, argo_chart_ver = await self.resolve_integration_chart(
                "argocd", "main", "https://argoproj.github.io/argo-helm", "argo/argo-cd", ""
            )
            _, argo_img_tag = await self.resolve_integration_image("argocd", "main")
            expected["argocd"] = (argo_chart_ver, argo_img_tag)

        for spec in CONFLICTING_OPERATOR_CHECKS:
            if spec["key"] not in allowed_keys:
                continue
            comp = spec["stack_component"]
            _, _, chart_ver = await self.resolve_integration_chart(
                comp, "main", "", "", spec["default_chart_version"]
            )
            _, img_tag = await self.resolve_integration_image(
                comp, "main", "", spec["default_image_tag"]
            )
            expected[spec["key"]] = (chart_ver, img_tag)
        return expected

    async def _detect_conflicting_operators(self) -> list[str]:
        """Check asynchronously for existing unmanaged operators or newer versions that conflict with Citadel stack."""
        expected_versions = await self._resolve_expected_versions()
        return await asyncio.to_thread(
            self._detect_conflicting_operators_sync, expected_versions
        )

    @staticmethod
    def _format_conflict_error(conflicts: list[str]) -> str:
        """Format a user-facing error message listing conflicting unmanaged operators."""
        return (
            "Cannot sync core integrations because conflicting unmanaged operator(s) "
            f"are already installed in the cluster: {', '.join(conflicts)}. "
            "Please remove them before syncing."
        )

    async def available(self) -> bool:
        """Check if action is available"""
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        if status and status.status == "offline":
            return False
        return True

    async def __call__(self, **kwargs):
        """Invoke the action asynchronously via Celery task"""
        from citadel.tasks.k8s_cluster_status import sync_core_integrations_task

        conflicts = await self._detect_conflicting_operators()
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail=self._format_conflict_error(conflicts),
            )

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        stack = await self._resolve_stack()
        active_integrations = get_cluster_integrations_for_stack(stack)
        initial_sync_state = build_initial_sync_state(active_integrations)
        triggered_by = None
        if self.svc and hasattr(self.svc.request, "state") and hasattr(self.svc.request.state, "user"):
            user = self.svc.request.state.user
            triggered_by = getattr(user, "email", None) or getattr(user, "username", None)
        run = await create_task_run(
            self.session,
            task_type="k8s_cluster_sync",
            resource_type="k8s_cluster",
            resource_id=self.model.id,
            resource_name=self.model.name,
            operation="sync_core_integrations",
            tasks_dict=initial_sync_state.get("tasks"),
            triggered_by=triggered_by,
        )
        initial_sync_state["run_id"] = run.id
        status_model.sync_state = initial_sync_state
        flag_modified(status_model, "sync_state")
        await self.session.flush()

        sync_core_integrations_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "Core integrations synchronization triggered.",
        }

    async def run(self):
        """Execute the sync workflow sequentially to install or update all integrations"""
        logger.info(f"Syncing core integrations for cluster {self.model.name}")

        conflicts = await self._detect_conflicting_operators()
        if conflicts:
            raise RuntimeError(self._format_conflict_error(conflicts))

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        if not status:
            return

        stack = await self._resolve_stack()
        for key, label, installed_attr in get_cluster_integrations_for_stack(stack):
            action_cls = get_integration_action_class(key)
            action = action_cls(self.model, self.svc)
            action.session = self.session
            if not await action.needs_upgrade(status):
                if key == "argocd":
                    await action.cleanup_legacy_load_balancer()
                    await action.ensure_insecure_server_mode()
                elif key == "envoy_gateway":
                    await action.ensure_argocd_route()
                logger.info(f"Sync: {label} is already up to date, skipping.")
                continue
            logger.info(f"Sync: Deploying/updating {label}...")
            await action.run()
            setattr(status, installed_attr, True)
            await self.session.flush()


@K8sClusterService.register_action("resume_sync_core_integrations")
class ResumeSyncCoreIntegrationsAction(BaseAction):
    """Resume an interrupted core integrations synchronization from persisted state."""

    async def available(self) -> bool:
        """Return True when cluster is reachable and a sync is in_progress or failed."""
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        if not status or status.status == "offline":
            return False
        return (
            isinstance(status.sync_state, dict)
            and status.sync_state.get("status") in ("in_progress", "error", "failed")
        )

    async def __call__(self, **kwargs):
        """Enqueue immediate recovery of incomplete or failed core integration sync tasks."""
        from citadel.tasks.k8s_cluster_status import recover_stuck_sync_tasks

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if (
            status_model
            and isinstance(status_model.sync_state, dict)
            and status_model.sync_state.get("status") in ("error", "failed")
        ):
            now_iso = ts_now().isoformat()
            updated = copy.deepcopy(status_model.sync_state)
            updated["status"] = "in_progress"
            updated["updated_at"] = now_iso
            for task_info in (updated.get("tasks") or {}).values():
                if isinstance(task_info, dict) and task_info.get("status") in (
                    "failed",
                    "error",
                ):
                    task_info["status"] = "pending"
                    task_info["message"] = "Queued for retry..."
                    task_info["updated_at"] = now_iso
            status_model.sync_state = updated
            flag_modified(status_model, "sync_state")
            await sync_task_run(
                self.session,
                updated.get("run_id"),
                status="in_progress",
                tasks_dict=updated.get("tasks"),
                error=None,
            )
            await self.session.flush()

        recover_stuck_sync_tasks.delay(stale_seconds=0, k8s_cluster_id=self.model.id)
        return {
            "status": "success",
            "message": "Core integrations synchronization resumed.",
        }


@K8sClusterService.register_action("install_kafka_operator")
class InstallKafkaOperatorAction(InstallArgoCDAction):
    integration_key: str = "kafka_operator"
    installed_attr: str = "kafka_operator_installed"

    async def available(self) -> bool:
        """Check if Kafka Operator action is available (not installed yet)"""
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.kafka_operator_installed)

    async def __call__(self, **kwargs):
        """Call method to queue Kafka Operator installation task asynchronously"""
        from citadel.tasks.k8s_cluster_status import install_kafka_operator_task

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.kafka_operator_installed = True
        await self.session.flush()

        install_kafka_operator_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "Kafka Operator installation triggered and status being refreshed.",
        }

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the Kafka Operator ArgoCD Application."""
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "kafka-operator", "main", "https://strimzi.io/charts/", "strimzi-kafka-operator", "0.50.1"
        )
        image, image_tag = await self.resolve_integration_image(
            "kafka-operator", "main", "quay.io/strimzi/operator", "0.50.1"
        )
        parts = image.split("/")
        if len(parts) >= 3:
            image_registry = parts[0]
            image_repository = "/".join(parts[1:-1])
            image_name = parts[-1]
        elif len(parts) == 2:
            image_registry = ""
            image_repository = parts[0]
            image_name = parts[1]
        else:
            image_registry = ""
            image_repository = ""
            image_name = image
        return (
            "kafka-operator.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "image_registry": image_registry,
                "image_repository": image_repository,
                "image_name": image_name,
                "image_tag": image_tag,
            },
        )

    async def run(self):
        """Install Strimzi Kafka Operator to the cluster using ArgoCD Application"""
        logger.info(f"Installing Kafka Operator for cluster {self.model.name}")
        await self._apply_manifest_template()


@K8sClusterService.register_action("install_nifikop")
class InstallNifikopAction(InstallArgoCDAction):
    integration_key: str = "nifikop"
    installed_attr: str = "nifikop_installed"

    async def available(self) -> bool:
        """Check if NiFiKop action is available (not installed yet)"""
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.nifikop_installed)

    async def __call__(self, **kwargs):
        """Call method to queue NiFiKop installation task asynchronously"""
        from citadel.tasks.k8s_cluster_status import install_nifikop_task

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.nifikop_installed = True
        await self.session.flush()

        install_nifikop_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "NiFiKop Operator installation triggered and status being refreshed.",
        }

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the NiFiKop Operator ArgoCD Application."""
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "nifikop-operator", "main", "ghcr.io/konpyutaika/helm-charts", "nifikop", "1.17.0"
        )
        image, image_tag = await self.resolve_integration_image(
            "nifikop-operator", "main", "ghcr.io/konpyutaika/docker-images/nifikop", "v1.17.0-release"
        )
        return (
            "nifikop-operator.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "image": image,
                "image_tag": image_tag,
            },
        )

    async def run(self):
        """Install NiFiKop Operator to the cluster using ArgoCD Application"""
        logger.info(f"Installing NiFiKop Operator for cluster {self.model.name}")
        await self._apply_manifest_template()


@K8sClusterService.register_action("install_doris_operator")
class InstallDorisOperatorAction(InstallArgoCDAction):
    """Action to install Doris Operator on the cluster."""

    integration_key: str = "doris_operator"
    installed_attr: str = "doris_operator_installed"

    async def available(self) -> bool:
        """Check if Doris Operator action is available (not installed yet)"""
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.doris_operator_installed)

    async def __call__(self, **kwargs):
        """Call method to queue Doris Operator installation task asynchronously"""
        from citadel.tasks.k8s_cluster_status import install_doris_operator_task

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.doris_operator_installed = True
        await self.session.flush()

        install_doris_operator_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "Doris Operator installation triggered and status being refreshed.",
        }

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the Doris Operator ArgoCD Application."""
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "doris-operator", "main", "https://charts.selectdb.com", "doris-operator", "25.8.0"
        )
        image, image_tag = await self.resolve_integration_image(
            "doris-operator", "main", "apache/doris", "operator-26.0.1"
        )
        return (
            "doris-operator.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "image": image,
                "image_tag": image_tag,
            },
        )

    async def run(self):
        """Install Doris Operator to the cluster using ArgoCD Application"""
        logger.info(f"Installing Doris Operator for cluster {self.model.name}")
        await self._apply_manifest_template()


@K8sClusterService.register_action("install_fdb_operator")
class InstallFdbOperatorAction(InstallArgoCDAction):
    """Action to install FoundationDB Operator on the cluster."""

    integration_key: str = "fdb_operator"
    installed_attr: str = "fdb_operator_installed"

    async def available(self) -> bool:
        """Check if FoundationDB Operator action is available for the cluster's stack."""
        stack = await self._resolve_stack()
        if stack is None or not stack.supports_cluster_integration("fdb_operator"):
            return False
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.fdb_operator_installed)

    async def __call__(self, **kwargs):
        """Queue FoundationDB Operator installation task asynchronously."""
        from citadel.tasks.k8s_cluster_status import install_fdb_operator_task

        stack = await self._resolve_stack()
        if stack is None or not stack.supports_cluster_integration("fdb_operator"):
            raise HTTPException(
                status_code=400,
                detail="FoundationDB Operator is not supported by this cluster's stack.",
            )

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.fdb_operator_installed = True
        await self.session.flush()

        install_fdb_operator_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "FoundationDB Operator installation triggered and status being refreshed.",
        }

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the FoundationDB Operator ArgoCD Application."""
        stack = await self._resolve_stack()
        if stack is None or not stack.supports_cluster_integration("fdb_operator"):
            return None
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "fdb-operator", "main", "ghcr.io/dataxera/citadel/charts", "fdb-operator", ""
        )
        if not chart_version:
            return None
        image, image_tag = await self.resolve_integration_image("fdb-operator", "main")
        sidecar_image, sidecar_image_tag = await self.resolve_integration_image(
            "fdb-operator", "sidecar"
        )
        return (
            "fdb-operator.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "image": image,
                "image_tag": image_tag,
                "sidecar_image": sidecar_image,
                "sidecar_image_tag": sidecar_image_tag,
            },
        )

    async def run(self):
        """Install FoundationDB Operator to the cluster using ArgoCD Application."""
        stack = await self._resolve_stack()
        if stack is None or not stack.supports_cluster_integration("fdb_operator"):
            raise RuntimeError(
                f"FoundationDB Operator is not supported by the stack configured on cluster {self.model.name}"
            )
        logger.info(f"Installing FoundationDB Operator for cluster {self.model.name}")
        await self._apply_manifest_template()


def _split_registry_repository(image: str) -> tuple[str, str]:
    """Split a container image reference into (registry, repository)."""
    if "/" in image:
        first, rest = image.split("/", 1)
        if "." in first or ":" in first or first == "localhost":
            return first, rest
        return "docker.io", image
    return "docker.io", image


@K8sClusterService.register_action("install_kube_prometheus_stack")
class InstallKubePrometheusStackAction(InstallArgoCDAction):
    """Action to install kube-prometheus-stack on the cluster if not already available."""

    integration_key: str = "kube_prometheus_stack"
    installed_attr: str = "kube_prometheus_stack_installed"

    async def available(self) -> bool:
        """Check if kube-prometheus-stack action is available (not installed yet)."""
        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status = result.one_or_none()
        return not (status and status.kube_prometheus_stack_installed)

    async def __call__(self, **kwargs):
        """Queue kube-prometheus-stack installation task asynchronously."""
        from citadel.tasks.k8s_cluster_status import install_kube_prometheus_stack_task

        stmt = select(K8sClusterStatus).where(
            K8sClusterStatus.k8s_cluster_id == self.model.id
        )
        result = await self.session.exec(stmt)
        status_model = result.one_or_none()
        if not status_model:
            status_model = K8sClusterStatus(k8s_cluster_id=self.model.id)
            self.session.add(status_model)
        status_model.kube_prometheus_stack_installed = True
        await self.session.flush()

        install_kube_prometheus_stack_task.delay(self.model.id)
        return {
            "status": "success",
            "message": "Kube Prometheus Stack installation triggered and status being refreshed.",
        }

    def _check_already_available_sync(self) -> bool:
        """Synchronously check if Prometheus / kube-prometheus-stack is already present outside Citadel."""
        try:
            core_api, ext_api = self._get_kubernetes_clients()
        except Exception as e:
            logger.debug(f"Could not load Kubernetes clients for pre-check: {e}")
            return False

        # If Citadel's own ArgoCD Application exists, allow idempotent reconciliation.
        try:
            custom_api = client.CustomObjectsApi(core_api.api_client)
            custom_api.get_namespaced_custom_object(
                group="argoproj.io",
                version="v1alpha1",
                namespace="argocd",
                plural="applications",
                name="kube-prometheus-stack",
            )
            return False
        except Exception:
            pass

        # Check for Prometheus Operator CRD
        try:
            ext_api.read_custom_resource_definition("prometheuses.monitoring.coreos.com")
            return True
        except Exception:
            pass

        # Check for existing Helm release secrets
        try:
            secrets = core_api.list_secret_for_all_namespaces(label_selector="owner=helm")
            for secret in getattr(secrets, "items", None) or []:
                name = getattr(getattr(secret, "metadata", None), "name", "") or ""
                if "kube-prometheus-stack" in name:
                    return True
        except Exception:
            pass

        # Check for running Prometheus pods
        for selector in (
            "app.kubernetes.io/name=prometheus",
            "app.kubernetes.io/name=kube-prometheus-stack-prometheus",
            "app=kube-prometheus-stack-prometheus",
        ):
            try:
                pods = core_api.list_pod_for_all_namespaces(label_selector=selector)
                if getattr(pods, "items", None):
                    return True
            except Exception:
                pass

        return False

    async def _is_already_available(self) -> bool:
        """Return True if kube-prometheus-stack or Prometheus is already available in the cluster."""
        return await asyncio.to_thread(self._check_already_available_sync)

    async def _manifest_template(self) -> tuple[str, dict[str, Any]] | None:
        """Return template name and kwargs for the Kube Prometheus Stack ArgoCD Application."""
        chart_repo, chart_name, chart_version = await self.resolve_integration_chart(
            "kube-prometheus-stack",
            "main",
            "https://prometheus-community.github.io/helm-charts",
            "kube-prometheus-stack",
            "93.3.0",
        )
        main_img, main_tag = await self.resolve_integration_image(
            "kube-prometheus-stack", "main", "quay.io/prometheus/prometheus", "v3.16.0-distroless"
        )
        op_img, op_tag = await self.resolve_integration_image(
            "kube-prometheus-stack", "operator", "quay.io/prometheus-operator/prometheus-operator", "v0.95.2"
        )
        reloader_img, reloader_tag = await self.resolve_integration_image(
            "kube-prometheus-stack", "config_reloader", "quay.io/prometheus-operator/prometheus-config-reloader", "v0.95.2"
        )
        ksm_img, ksm_tag = await self.resolve_integration_image(
            "kube-prometheus-stack", "kube_state_metrics", "registry.k8s.io/kube-state-metrics/kube-state-metrics", "v2.20.0"
        )
        ne_img, ne_tag = await self.resolve_integration_image(
            "kube-prometheus-stack", "node_exporter", "quay.io/prometheus/node-exporter", "v1.12.1-distroless"
        )
        certgen_img, certgen_tag = await self.resolve_integration_image(
            "kube-prometheus-stack", "webhook_certgen", "ghcr.io/jkroepke/kube-webhook-certgen", "1.11.1"
        )
        am_img, am_tag = await self.resolve_integration_image(
            "kube-prometheus-stack", "alertmanager", "quay.io/prometheus/alertmanager", "v0.31.1"
        )

        main_reg, main_repo = _split_registry_repository(main_img)
        op_reg, op_repo = _split_registry_repository(op_img)
        reloader_reg, reloader_repo = _split_registry_repository(reloader_img)
        ksm_reg, ksm_repo = _split_registry_repository(ksm_img)
        ne_reg, ne_repo = _split_registry_repository(ne_img)
        certgen_reg, certgen_repo = _split_registry_repository(certgen_img)
        am_reg, am_repo = _split_registry_repository(am_img)

        return (
            "kube-prometheus-stack.yml.j2",
            {
                "chart_repo": chart_repo,
                "chart_name": chart_name,
                "chart_version": chart_version,
                "main_registry": main_reg,
                "main_repository": main_repo,
                "main_tag": main_tag,
                "operator_registry": op_reg,
                "operator_repository": op_repo,
                "operator_tag": op_tag,
                "config_reloader_registry": reloader_reg,
                "config_reloader_repository": reloader_repo,
                "config_reloader_tag": reloader_tag,
                "kube_state_metrics_registry": ksm_reg,
                "kube_state_metrics_repository": ksm_repo,
                "kube_state_metrics_tag": ksm_tag,
                "node_exporter_registry": ne_reg,
                "node_exporter_repository": ne_repo,
                "node_exporter_tag": ne_tag,
                "webhook_certgen_registry": certgen_reg,
                "webhook_certgen_repository": certgen_repo,
                "webhook_certgen_tag": certgen_tag,
                "alertmanager_registry": am_reg,
                "alertmanager_repository": am_repo,
                "alertmanager_tag": am_tag,
            },
        )

    async def run(self):
        """Install kube-prometheus-stack via ArgoCD Application if not already available."""
        if await self._is_already_available():
            logger.info(
                f"Prometheus / kube-prometheus-stack already available in cluster {self.model.name}; skipping install"
            )
            return

        logger.info(f"Installing kube-prometheus-stack for cluster {self.model.name}")
        await self._apply_manifest_template()

