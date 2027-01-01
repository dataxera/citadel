# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import base64
import functools
import json
import logging
import os
import secrets
import tempfile
from typing import Any

import jinja2 as j2
import yaml
from kubernetes import client, config, dynamic
from kubernetes.client.exceptions import ApiException
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from citadel.crypto import EncryptionError, decrypt_password, encrypt_password
from citadel.fw.argocd_drift import (
    diff_argo_source,
    extract_argo_app_sources,
    has_argo_source_drift,
)
from citadel.service.container_registry.model import ContainerRegistry
from citadel.service.k8s_cluster.model import (
    K8sCluster,
    K8sClusterStatus,
    K8sClusterType,
)
from citadel.service.k8s_cluster.service import resolve_effective_cluster_domain
from citadel.service.project.model import Project
from citadel.service.project.network import (
    DEFAULT_SYSTEM_NAMESPACES,
    NETWORK_POLICY_NAME,
    expand_rules_for_manifest,
)
from citadel.service.project.network_model import (
    ProjectNetworkConfig,
    ProjectNetworkRule,
)
from citadel.service.project.vpn_model import ProjectVpnConfig
from citadel.service.stack.model import Stack
from citadel.service.trusted_certs.model import TrustedCert

logger = logging.getLogger(__name__)

PROJECT_INTEGRATIONS = [
    ("namespace", "Namespace"),
    ("argocd_project", "ArgoCD Project"),
    ("trusted_certs", "Trusted Certs"),
    ("self_signed_issuer", "Self-Signed Issuer"),
    ("container_registries", "Container Registries"),
    ("network_policy", "Network Policy"),
    ("envoy_gateway", "Envoy Gateway"),
    ("wildcard_certificate", "Wildcard Certificate"),
    ("citadel_project_integrations", "Project Integrations"),
]


def get_project_integrations_for_stack(stack: Stack | None) -> list[tuple[str, str]]:
    """Return the subset of PROJECT_INTEGRATIONS supported by the given Stack.

    When ``stack`` is ``None`` or does not declare ``project_integrations``,
    returns all ``PROJECT_INTEGRATIONS``.
    """
    if stack is None:
        return list(PROJECT_INTEGRATIONS)
    known_keys = [key for key, _ in PROJECT_INTEGRATIONS]
    supported_keys = stack.get_project_integrations(known_keys=known_keys)
    if not supported_keys:
        return list(PROJECT_INTEGRATIONS)
    allowed = set(supported_keys)
    return [item for item in PROJECT_INTEGRATIONS if item[0] in allowed]


async def resolve_project_stack(session: AsyncSession, project: Project) -> Stack | None:
    """Resolve the Stack linked to a project's Kubernetes cluster, if any."""
    if not getattr(project, "k8s_cluster_id", None):
        return None
    cluster = await session.get(K8sCluster, project.k8s_cluster_id)
    if not cluster or not getattr(cluster, "stack_id", None):
        return None
    return await session.get(Stack, cluster.stack_id)


@functools.lru_cache(maxsize=32)
def get_jinja_env() -> j2.Environment:
    """Return a cached Jinja2 environment for project manifest templates."""
    template_directory = os.path.join(os.path.dirname(__file__), "templates")
    return j2.Environment(loader=j2.FileSystemLoader(template_directory))


def _is_not_found_error(exc: Exception) -> bool:
    """Return True if an exception represents a Kubernetes 404 Not Found error."""
    return getattr(exc, "status", None) == 404


def _find_condition(resource: dict, condition_type: str) -> dict | None:
    """Find a status condition dict by type on a Kubernetes custom resource."""
    conditions = resource.get("status", {}).get("conditions") or []
    for cond in conditions:
        if cond.get("type") == condition_type:
            return cond
    return None


def _check_custom_resource_ready(
    custom_api,
    *,
    group: str,
    version: str,
    namespace: str,
    plural: str,
    name: str,
    display_name: str,
) -> dict[str, str]:
    """Check whether a namespaced Kubernetes custom resource exists and has Ready=True."""
    try:
        res = custom_api.get_namespaced_custom_object(
            group=group,
            version=version,
            namespace=namespace,
            plural=plural,
            name=name,
        )
        ready = _find_condition(res, "Ready")
        if ready and ready.get("status") == "True":
            return {
                "status": "online",
                "message": f"{display_name} '{name}' ready",
            }
        reason = (ready or {}).get("message") or (ready or {}).get("reason")
        return {
            "status": "pending",
            "message": reason or f"{display_name} '{name}' configuring",
        }
    except Exception as exc:
        if _is_not_found_error(exc):
            return {
                "status": "offline",
                "message": f"{display_name} '{name}' not found",
            }
        return {
            "status": "error",
            "message": f"Failed to check {display_name}: {exc}",
        }


def check_project_integrations(
    core_v1,
    custom_api,
    *,
    project_name: str,
    namespace: str,
    ingress_domain: str | None,
    secret_names: set[str],
    ports_info: list,
    expected_integrations_source: dict[str, Any] | None = None,
    networking_v1=None,
) -> dict[str, dict[str, Any]]:
    """Evaluate health and presence of all project-level Kubernetes integrations."""
    integrations: dict[str, dict[str, Any]] = {}

    # 1. Namespace
    try:
        ns_obj = core_v1.read_namespace(name=namespace)
        phase = getattr(getattr(ns_obj, "status", None), "phase", None) or "Active"
        if phase == "Active":
            integrations["namespace"] = {
                "status": "online",
                "message": f"Namespace '{namespace}' active",
            }
        else:
            integrations["namespace"] = {
                "status": "pending",
                "message": f"Namespace '{namespace}' phase: {phase}",
            }
    except Exception as exc:
        if _is_not_found_error(exc):
            integrations["namespace"] = {
                "status": "offline",
                "message": f"Namespace '{namespace}' not found",
            }
        else:
            integrations["namespace"] = {
                "status": "error",
                "message": f"Failed to check namespace: {exc}",
            }

    # 2. ArgoCD AppProject
    try:
        app_proj = custom_api.get_namespaced_custom_object(
            group="argoproj.io",
            version="v1alpha1",
            namespace="argocd",
            plural="appprojects",
            name=project_name,
        )
        if (app_proj or {}).get("metadata", {}).get("deletionTimestamp"):
            integrations["argocd_project"] = {
                "status": "pending",
                "message": f"AppProject '{project_name}' terminating",
            }
        else:
            integrations["argocd_project"] = {
                "status": "online",
                "message": f"AppProject '{project_name}' configured",
            }
    except Exception as exc:
        if _is_not_found_error(exc):
            integrations["argocd_project"] = {
                "status": "offline",
                "message": f"AppProject '{project_name}' not found",
            }
        else:
            integrations["argocd_project"] = {
                "status": "error",
                "message": f"Failed to check AppProject: {exc}",
            }

    # 3. Self-Signed Issuer
    integrations["self_signed_issuer"] = _check_custom_resource_ready(
        custom_api,
        group="cert-manager.io",
        version="v1",
        namespace=namespace,
        plural="issuers",
        name=f"{project_name}-selfsigned-issuer",
        display_name="Issuer",
    )

    # 4. Trusted Certs Secret
    if "trusted-certs" in secret_names:
        integrations["trusted_certs"] = {
            "status": "online",
            "message": "Secret 'trusted-certs' present",
        }
    else:
        integrations["trusted_certs"] = {
            "status": "offline",
            "message": "Secret 'trusted-certs' not found",
        }

    # 5. Container Registries Secret
    if "container-registries" in secret_names:
        integrations["container_registries"] = {
            "status": "online",
            "message": "Secret 'container-registries' present",
        }
    else:
        integrations["container_registries"] = {
            "status": "offline",
            "message": "Secret 'container-registries' not found",
        }

    # 6. Network Policy (default namespace ingress isolation)
    if networking_v1 is not None:
        try:
            networking_v1.read_namespaced_network_policy(
                name=NETWORK_POLICY_NAME,
                namespace=namespace,
            )
            integrations["network_policy"] = {
                "status": "online",
                "message": f"NetworkPolicy '{NETWORK_POLICY_NAME}' present",
            }
        except Exception as exc:
            if _is_not_found_error(exc):
                integrations["network_policy"] = {
                    "status": "offline",
                    "message": f"NetworkPolicy '{NETWORK_POLICY_NAME}' not found",
                }
            else:
                integrations["network_policy"] = {
                    "status": "error",
                    "message": f"Failed to check NetworkPolicy: {exc}",
                }

    # 7. Envoy Gateway & 8. Wildcard Certificate (require ingress_domain)
    if not ingress_domain:
        integrations["envoy_gateway"] = {
            "status": "offline",
            "message": "Ingress domain not configured",
        }
        integrations["wildcard_certificate"] = {
            "status": "offline",
            "message": "Ingress domain not configured",
        }
    else:
        try:
            gw = custom_api.get_namespaced_custom_object(
                group="gateway.networking.k8s.io",
                version="v1",
                namespace=namespace,
                plural="gateways",
                name="project-gateway",
            )
            expected_hostname = f"*.{ingress_domain}"
            spec = gw.get("spec") or {}
            has_legacy_params_ref = bool((spec.get("infrastructure") or {}).get("parametersRef"))
            listeners = spec.get("listeners") or []
            mismatched_hostnames = [
                listener.get("hostname")
                for listener in listeners
                if listener.get("hostname") != expected_hostname
            ]
            programmed = _find_condition(gw, "Programmed")
            accepted = _find_condition(gw, "Accepted")
            if has_legacy_params_ref:
                integrations["envoy_gateway"] = {
                    "status": "stale",
                    "message": "Gateway still uses legacy per-project EnvoyProxy — run Project Sync to consolidate",
                }
            elif mismatched_hostnames:
                actual_hostname = mismatched_hostnames[0] or "<unset>"
                integrations["envoy_gateway"] = {
                    "status": "stale",
                    "message": f"Gateway hostname '{actual_hostname}' does not match '{expected_hostname}'",
                }
            elif programmed and programmed.get("status") == "True":
                integrations["envoy_gateway"] = {
                    "status": "online",
                    "message": "Gateway 'project-gateway' programmed",
                }
            elif accepted and accepted.get("status") == "True":
                integrations["envoy_gateway"] = {
                    "status": "pending",
                    "message": "Gateway accepted, awaiting programming",
                }
            elif ports_info:
                integrations["envoy_gateway"] = {
                    "status": "online",
                    "message": "Gateway service active",
                }
            else:
                integrations["envoy_gateway"] = {
                    "status": "pending",
                    "message": "Gateway 'project-gateway' configuring",
                }
        except Exception as exc:
            if _is_not_found_error(exc):
                if ports_info:
                    integrations["envoy_gateway"] = {
                        "status": "online",
                        "message": "Gateway service active",
                    }
                else:
                    integrations["envoy_gateway"] = {
                        "status": "offline",
                        "message": "Gateway 'project-gateway' not found",
                    }
            else:
                integrations["envoy_gateway"] = {
                    "status": "error",
                    "message": f"Failed to check Gateway: {exc}",
                }

        integrations["wildcard_certificate"] = _check_custom_resource_ready(
            custom_api,
            group="cert-manager.io",
            version="v1",
            namespace=namespace,
            plural="certificates",
            name=f"envoy-{project_name}",
            display_name="Certificate",
        )

    # 8. Citadel Project Integrations (ArgoCD Application)
    try:
        app_obj = custom_api.get_namespaced_custom_object(
            group="argoproj.io",
            version="v1alpha1",
            namespace="argocd",
            plural="applications",
            name=f"{project_name}-citadel-project-integrations",
        )
        health_status = (
            (app_obj or {}).get("status", {}).get("health", {}).get("status", "Unknown")
        )
        sync_status = (
            (app_obj or {}).get("status", {}).get("sync", {}).get("status", "Unknown")
        )
        version = (
            (app_obj or {}).get("status", {}).get("sync", {}).get("revision")
            or (app_obj or {}).get("spec", {}).get("source", {}).get("targetRevision")
        )
        version_payload = {"version": str(version)} if version else {}
        drift_changes = diff_argo_source(expected_integrations_source, app_obj)
        drifted = bool(drift_changes) or has_argo_source_drift(expected_integrations_source, app_obj)
        drift_payload = (
            {
                "drift_details": [
                    {
                        "app_name": f"{project_name}-citadel-project-integrations",
                        "changes": drift_changes,
                    }
                ]
            }
            if drifted and drift_changes
            else {}
        )
        if health_status == "Healthy" and drifted:
            integrations["citadel_project_integrations"] = {
                "status": "outdated",
                "message": f"Config outdated (Sync: {sync_status}, Health: {health_status})",
                "drifted": True,
                **version_payload,
                **drift_payload,
            }
        elif health_status == "Healthy":
            integrations["citadel_project_integrations"] = {
                "status": "online",
                "message": f"Sync: {sync_status}, Health: {health_status}",
                "drifted": False,
                **version_payload,
            }
        elif health_status in ("Progressing", "Unknown"):
            integrations["citadel_project_integrations"] = {
                "status": "pending",
                "message": f"Sync: {sync_status}, Health: {health_status}",
                "drifted": drifted,
                **version_payload,
                **drift_payload,
            }
        else:
            integrations["citadel_project_integrations"] = {
                "status": "error",
                "message": f"Sync: {sync_status}, Health: {health_status}",
                "drifted": drifted,
                **version_payload,
                **drift_payload,
            }
    except Exception as exc:
        if _is_not_found_error(exc):
            integrations["citadel_project_integrations"] = {
                "status": "offline",
                "message": f"Application '{project_name}-citadel-project-integrations' not found",
            }
        else:
            integrations["citadel_project_integrations"] = {
                "status": "error",
                "message": f"Failed to check Project Integrations: {exc}",
            }

    return integrations


def _get_lb_ips(service) -> list[str]:
    """Extract LoadBalancer IPs or hostnames from a Kubernetes Service object."""
    ips: list[str] = []
    if service.status and service.status.load_balancer and service.status.load_balancer.ingress:
        for ing in service.status.load_balancer.ingress:
            if ing.ip:
                ips.append(ing.ip)
            elif ing.hostname:
                ips.append(ing.hostname)
    return ips


async def check_project_k8s_status(
    cluster_model: K8sCluster,
    *,
    project_name: str,
    namespace: str,
    ingress_domain: str | None,
    expected_integrations_source: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Query Kubernetes for project ingress ports and integration statuses."""

    def _query():
        try:
            conf = client.Configuration()
            if cluster_model.type == K8sClusterType.IN_CLUSTER:
                config.load_incluster_config(client_configuration=conf)
            else:
                if not cluster_model.kubeconfig:
                    return [], {}
                with tempfile.NamedTemporaryFile(mode="w") as kf:
                    kf.write(cluster_model.kubeconfig)
                    kf.flush()
                    config.load_kube_config(config_file=kf.name, client_configuration=conf)
            conf.request_timeout = 5
            k8s_client = client.ApiClient(conf)
            core_v1 = client.CoreV1Api(k8s_client)
            custom_api = client.CustomObjectsApi(k8s_client)
            networking_v1 = client.NetworkingV1Api(k8s_client)

            ports_info: list[dict[str, Any]] = []
            try:
                gw_lb_ips: list[str] = []
                if ingress_domain:
                    try:
                        gw_obj = custom_api.get_namespaced_custom_object(
                            group="gateway.networking.k8s.io",
                            version="v1",
                            namespace=namespace,
                            plural="gateways",
                            name="project-gateway",
                        )
                        for addr in (gw_obj.get("status") or {}).get("addresses") or []:
                            val = addr.get("value") if isinstance(addr, dict) else None
                            if val and val not in gw_lb_ips:
                                gw_lb_ips.append(val)
                    except Exception as gw_e:
                        if not _is_not_found_error(gw_e):
                            logger.debug(
                                f"Failed to read project-gateway status addresses in {namespace}: {gw_e}"
                            )

                if not gw_lb_ips:
                    try:
                        eg_svcs = core_v1.list_namespaced_service(
                            namespace="envoy-gateway-system",
                            label_selector="gateway.envoyproxy.io/owning-gatewayclass=envoy-gateway",
                        )
                        candidates = [
                            s
                            for s in (eg_svcs.items or [])
                            if getattr(getattr(s, "spec", None), "type", None) == "LoadBalancer"
                            and "-project-gateway-" not in (getattr(getattr(s, "metadata", None), "name", "") or "")
                        ]
                        if not candidates:
                            all_svcs = core_v1.list_namespaced_service(
                                namespace="envoy-gateway-system"
                            )
                            candidates = [
                                s
                                for s in (all_svcs.items or [])
                                if getattr(getattr(s, "spec", None), "type", None) == "LoadBalancer"
                                and "-project-gateway-" not in (getattr(getattr(s, "metadata", None), "name", "") or "")
                            ]
                        for svc in candidates:
                            for ip in _get_lb_ips(svc):
                                if ip not in gw_lb_ips:
                                    gw_lb_ips.append(ip)
                    except Exception as eg_e:
                        if not _is_not_found_error(eg_e):
                            logger.warning(f"Failed to list services in envoy-gateway-system: {eg_e}")

                if gw_lb_ips:
                    ports_info.append(
                        {
                            "name": "envoy-gateway",
                            "port": 443,
                            "node_port": None,
                            "protocol": "TCP",
                            "load_balancer_ips": gw_lb_ips,
                        }
                    )
            except Exception as e:
                logger.warning(f"Failed to resolve Envoy Gateway addresses: {e}")

            secret_names: set[str] = set()
            try:
                secrets = core_v1.list_namespaced_secret(namespace=namespace)
                for secret in secrets.items:
                    secret_names.add(secret.metadata.name)
            except Exception as sec_e:
                if not _is_not_found_error(sec_e):
                    logger.warning(f"Failed to list project secrets: {sec_e}")

            integrations = check_project_integrations(
                core_v1,
                custom_api,
                project_name=project_name,
                namespace=namespace,
                ingress_domain=ingress_domain,
                secret_names=secret_names,
                ports_info=ports_info,
                expected_integrations_source=expected_integrations_source,
                networking_v1=networking_v1,
            )
            return ports_info, integrations
        except Exception as e:
            logger.warning(f"Failed to check project k8s status: {e}")
            return [], {}

    return await asyncio.to_thread(_query)


async def render_project_integration_manifest(
    session: AsyncSession,
    model: Project,
    integration_key: str,
    *,
    include_optional_ingress: bool = False,
) -> tuple[str, str | None]:
    """Render the Kubernetes manifest(s) for a single project integration key."""
    namespace = model.k8s_namespace or model.name
    env = get_jinja_env()

    if integration_key == "namespace":
        return f"apiVersion: v1\nkind: Namespace\nmetadata:\n  name: {namespace}\n", None

    if integration_key == "argocd_project":
        return (
            env.get_template("00-argocd-project.yml.j2").render(
                name=model.name,
                namespace=namespace,
            ),
            None,
        )

    if integration_key == "self_signed_issuer":
        return (
            env.get_template("02-self-signed-issuer.yml.j2").render(
                name=model.name,
                namespace=namespace,
            ),
            None,
        )

    if integration_key == "trusted_certs":
        cert_ids = model.trusted_cert_ids or []
        certs = []
        if cert_ids:
            stmt_certs = select(TrustedCert).where(TrustedCert.id.in_(cert_ids))
            res_certs = await session.exec(stmt_certs)
            certs = res_certs.all()
        trusted_certs = [
            {
                "name": c.name,
                "certificate": c.certificate,
                "certificate_b64": base64.b64encode(c.certificate.encode("utf-8")).decode("utf-8"),
            }
            for c in certs
        ]
        return (
            env.get_template("03-trusted-certs.yml.j2").render(
                name=model.name,
                namespace=namespace,
                trusted_certs=trusted_certs,
            ),
            None,
        )

    if integration_key == "container_registries":
        auths: dict[str, dict[str, str]] = {}
        registry_ids = model.container_registry_ids or []
        if registry_ids:
            stmt_regs = select(ContainerRegistry).where(ContainerRegistry.id.in_(registry_ids))
            res_regs = await session.exec(stmt_regs)
            for reg in res_regs.all():
                raw_password = ""
                if reg.password:
                    try:
                        raw_password = decrypt_password(reg.password)
                    except Exception:
                        raw_password = reg.password
                auth_token = base64.b64encode(
                    f"{reg.username}:{raw_password}".encode("utf-8")
                ).decode("utf-8")
                auths[reg.url] = {
                    "username": reg.username,
                    "password": raw_password,
                    "auth": auth_token,
                }

        dockerconfig_json = json.dumps({"auths": auths})
        dockerconfigjson_b64 = base64.b64encode(dockerconfig_json.encode("utf-8")).decode("utf-8")
        return (
            env.get_template("04-container-registries.yml.j2").render(
                name=model.name,
                namespace=namespace,
                dockerconfigjson_b64=dockerconfigjson_b64,
            ),
            None,
        )

    if integration_key == "network_policy":
        net_cfg_res = await session.exec(
            select(ProjectNetworkConfig).where(
                ProjectNetworkConfig.project_id == model.id
            )
        )
        net_cfg = net_cfg_res.first()
        isolate_namespaces = bool(net_cfg.isolate_namespaces) if net_cfg else True
        allow_system_namespaces = (
            bool(net_cfg.allow_system_namespaces) if net_cfg else True
        )
        if not isolate_namespaces:
            return "", "Namespace isolation is disabled for this project"

        rules_res = await session.exec(
            select(ProjectNetworkRule).where(
                ProjectNetworkRule.project_id == model.id,
                ProjectNetworkRule.enabled == True,  # noqa: E712
            )
        )
        allowed_rules = expand_rules_for_manifest(list(rules_res.all()))
        return (
            env.get_template("05-network-policy.yml.j2").render(
                name=model.name,
                namespace=namespace,
                isolate_namespaces=isolate_namespaces,
                allow_system_namespaces=allow_system_namespaces,
                system_namespaces=list(DEFAULT_SYSTEM_NAMESPACES),
                allowed_rules=allowed_rules,
            ),
            None,
        )

    if integration_key == "envoy_gateway":
        if not model.ingress_domain and not include_optional_ingress:
            return "", "Ingress domain not configured (skipped)"
        domain = model.ingress_domain or "placeholder.local"
        gateway_manifest = env.get_template("10-gateway.yml.j2").render(
            name=model.name,
            namespace=namespace,
            ingress_domain=domain,
        )
        return gateway_manifest, None

    if integration_key == "wildcard_certificate":
        if not model.ingress_domain and not include_optional_ingress:
            return "", "Ingress domain not configured (skipped)"
        domain = model.ingress_domain or "placeholder.local"
        return (
            env.get_template("30-wildcard-certificate.yml.j2").render(
                name=model.name,
                namespace=namespace,
                ingress_domain=domain,
            ),
            None,
        )

    if integration_key == "citadel_project_integrations":
        chart_repo = "ghcr.io/dataxera/citadel/charts"
        chart_name = "citadel-project-integrations"
        chart_version = "0.1.0"
        probe_image_repo = "ghcr.io/dataxera/citadel/citadel-probe"
        probe_image_tag = "0.1.0"

        stack = None
        if model.k8s_cluster_id:
            res_cluster = await session.exec(
                select(K8sCluster).where(K8sCluster.id == model.k8s_cluster_id)
            )
            cluster = res_cluster.first()
            if cluster and cluster.stack_id:
                res_stack = await session.exec(select(Stack).where(Stack.id == cluster.stack_id))
                stack = res_stack.first()
        if stack:
            s_repo, s_chart, s_ver = stack.get_chart_for_component(
                "citadel_project_integrations", "main"
            )
            if s_repo and s_chart and s_ver:
                chart_repo, chart_name, chart_version = s_repo, s_chart, s_ver
            s_img, s_tag = stack.get_image_for_component(
                "citadel_project_integrations", "main"
            )
            if s_img and s_tag:
                probe_image_repo, probe_image_tag = s_img, s_tag

        res_status = await session.exec(
            select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == model.k8s_cluster_id
            )
        )
        cluster_status = res_status.first()
        service_monitor_enabled = bool(
            cluster_status and cluster_status.kube_prometheus_stack_installed
        )

        if not model.probe_token:
            model.probe_token = encrypt_password(secrets.token_urlsafe(24))
            session.add(model)

        try:
            probe_auth_token = decrypt_password(model.probe_token)
        except EncryptionError:
            probe_auth_token = model.probe_token

        wireguard_image_repo = None
        wireguard_image_tag = None
        if stack is not None:
            wg_img, wg_tag = stack.get_image_for_component(
                "citadel_project_integrations", "wireguard"
            )
            if wg_img and wg_tag:
                wireguard_image_repo, wireguard_image_tag = wg_img, wg_tag

        vpn_res = await session.exec(
            select(ProjectVpnConfig).where(ProjectVpnConfig.project_id == model.id)
        )
        vpn_cfg = vpn_res.first()
        wireguard_enabled = bool(vpn_cfg and vpn_cfg.enabled)
        effective_vpn_domain = model.ingress_domain
        if wireguard_enabled and not effective_vpn_domain and model.k8s_cluster_id:
            wg_cluster = await session.get(K8sCluster, model.k8s_cluster_id)
            if wg_cluster:
                effective_vpn_domain = await resolve_effective_cluster_domain(
                    session, wg_cluster
                )
        wireguard_ingress_host = (
            f"vpn.{effective_vpn_domain}"
            if (wireguard_enabled and effective_vpn_domain)
            else ""
        )
        wireguard_isolate_namespace = (
            bool(vpn_cfg.isolate_namespace) if vpn_cfg else True
        )
        wireguard_vpn_subnet = (
            vpn_cfg.vpn_subnet if vpn_cfg else "10.250.1.0/24"
        )

        return (
            env.get_template("40-citadel-project-integrations.yml.j2").render(
                name=model.name,
                namespace=namespace,
                chart_repo=chart_repo,
                chart_name=chart_name,
                chart_version=chart_version,
                probe_image_repo=probe_image_repo,
                probe_image_tag=probe_image_tag,
                probe_auth_token=probe_auth_token,
                service_monitor_enabled=service_monitor_enabled,
                wireguard_enabled=wireguard_enabled,
                wireguard_image_repo=wireguard_image_repo,
                wireguard_image_tag=wireguard_image_tag,
                wireguard_ingress_host=wireguard_ingress_host,
                wireguard_isolate_namespace=wireguard_isolate_namespace,
                wireguard_vpn_subnet=wireguard_vpn_subnet,
            ),
            None,
        )

    raise ValueError(f"Unknown project integration key: {integration_key}")


async def decommission_manifest_from_cluster(
    cluster: K8sCluster,
    manifest: str,
    default_namespace: str,
) -> None:
    """Remove all Kubernetes resources defined in manifest from cluster in reverse order."""
    if not manifest.strip():
        return

    def _decommission() -> None:
        if cluster.type == K8sClusterType.IN_CLUSTER:
            config.load_incluster_config()
            k8s_client = client.ApiClient()
        else:
            if not cluster.kubeconfig:
                raise ValueError(f"Cluster {cluster.name} has no kubeconfig")
            with tempfile.NamedTemporaryFile(mode="w") as kf:
                kf.write(cluster.kubeconfig)
                kf.flush()
                k8s_client = config.new_client_from_config(config_file=kf.name)

        dynamic_client = dynamic.DynamicClient(k8s_client)
        docs = list(yaml.safe_load_all(manifest))
        for doc in reversed(docs):
            if not doc:
                continue

            kind = doc.get("kind")
            api_version = doc.get("apiVersion")
            metadata = doc.get("metadata", {})
            name = metadata.get("name")
            namespace = metadata.get("namespace")

            if not kind or not name:
                continue

            try:
                resource = dynamic_client.resources.get(
                    api_version=api_version, kind=kind
                )
                target_namespace = namespace
                if resource.namespaced and not target_namespace:
                    target_namespace = default_namespace

                delete_opts = client.V1DeleteOptions(propagation_policy="Foreground")
                if resource.namespaced:
                    resource.delete(
                        name=name, namespace=target_namespace, body=delete_opts
                    )
                else:
                    resource.delete(name=name, body=delete_opts)
                logger.info(
                    f"Deleted {kind} {name}"
                    + (f" in namespace {target_namespace}" if target_namespace else "")
                )
                if kind == "Certificate" and str(api_version).startswith(
                    "cert-manager.io/"
                ):
                    secret_name = (doc.get("spec") or {}).get("secretName")
                    if secret_name:
                        try:
                            secret_res = dynamic_client.resources.get(
                                api_version="v1", kind="Secret"
                            )
                            secret_res.delete(
                                name=secret_name,
                                namespace=target_namespace or default_namespace,
                                body=delete_opts,
                            )
                            logger.info(
                                f"Deleted Certificate TLS Secret {secret_name} in namespace {target_namespace or default_namespace}"
                            )
                        except ApiException as sec_err:
                            if sec_err.status != 404:
                                raise
                if kind == "AppProject":
                    # Clear finalizers if AppProject remains stuck in Terminating
                    try:
                        existing = resource.get(name=name, namespace=target_namespace)
                        if getattr(getattr(existing, "metadata", None), "finalizers", None):
                            resource.patch(
                                name=name,
                                namespace=target_namespace,
                                body={"metadata": {"finalizers": None}},
                                content_type="application/merge-patch+json",
                            )
                            logger.info(f"Cleared finalizers on AppProject {name}")
                    except ApiException as get_err:
                        if get_err.status != 404:
                            logger.warning(
                                f"Failed to clear finalizers on AppProject {name}: {get_err}"
                            )
            except ApiException as e:
                if e.status == 404:
                    logger.info(
                        f"Resource {kind} {name}"
                        + (f" in namespace {namespace}" if namespace else "")
                        + " not found, skipping"
                    )
                else:
                    logger.error(f"Failed to delete {kind} {name}: {e}")
                    raise
            except Exception as e:
                logger.error(f"Error deleting {kind} {name}: {e}")
                raise

    await asyncio.to_thread(_decommission)
