# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import logging
from sqlmodel import select, func
from citadel.fw.argocd_drift import extract_argo_app_sources
from citadel.fw.state import BaseState
from .k8s import (
    check_project_integrations as _check_project_integrations,
    check_project_k8s_status,
    get_project_integrations_for_stack,
    render_project_integration_manifest,
    resolve_project_stack,
)
from .service import ProjectService

logger = logging.getLogger(__name__)


# Helper functions are defined in .k8s and imported above.


@ProjectService.with_state()
class ProjectState(BaseState):
    """
    Project state provides an overview of project resources and cluster health.
    """

    async def get(self):
        from citadel.platform_service.pgsql import (
            PgSqlPlatform,
            PgSqlPlatformState,
        )
        from citadel.platform_service.trino import (
            TrinoPlatform,
            TrinoPlatformState,
        )
        from citadel.platform_service.hive_metastore import (
            HiveMetastorePlatform,
            HiveMetastorePlatformState,
        )
        from citadel.platform_service.superset import (
            SupersetPlatform,
            SupersetPlatformState,
        )
        from citadel.platform_service.airflow import (
            AirflowPlatform,
            AirflowPlatformState,
        )
        from citadel.platform_service.kafka import (
            KafkaPlatform,
            KafkaPlatformState,
        )
        from citadel.platform_service.nifi import (
            NifiPlatform,
            NifiPlatformState,
        )
        from citadel.service.k8s_cluster import K8sClusterStatus

        # Helper to get counts
        async def _get_count(plat_cls, state_cls):
            stmt = (
                select(func.count(plat_cls.id))
                .join(
                    state_cls,
                    plat_cls.id == state_cls.platform_id,
                    isouter=True,
                )
                .where(plat_cls.project_id == self.model.id)
                .where(state_cls.active == True)
            )
            res = await self.svc.session.exec(stmt)
            return res.one_or_none() or 0

        pgsql_count = await _get_count(PgSqlPlatform, PgSqlPlatformState)
        trino_count = await _get_count(TrinoPlatform, TrinoPlatformState)
        hive_metastore_count = await _get_count(HiveMetastorePlatform, HiveMetastorePlatformState)
        superset_count = await _get_count(SupersetPlatform, SupersetPlatformState)
        airflow_count = await _get_count(AirflowPlatform, AirflowPlatformState)
        kafka_count = await _get_count(KafkaPlatform, KafkaPlatformState)
        nifi_count = await _get_count(NifiPlatform, NifiPlatformState)

        # Get cluster status
        status_data = {}
        cluster_node_ips = []
        if self.model.k8s_cluster_id:
            stmt_status = select(K8sClusterStatus).where(
                K8sClusterStatus.k8s_cluster_id == self.model.k8s_cluster_id
            )
            result_status = await self.svc.session.exec(stmt_status)
            status_model = result_status.one_or_none()

            if status_model:
                status_data = status_model.model_dump(
                    exclude={"id", "k8s_cluster_id", "last_update"}
                )
                status_data["last_update"] = status_model.last_update.isoformat()
                cluster_node_ips = getattr(status_model, "node_ips", None) or []

        # Dynamic check for project k8s integrations and ingress ports
        stack = await resolve_project_stack(self.svc.session, self.model)
        active_project_integrations = get_project_integrations_for_stack(stack)
        supported_project_integration_keys = [key for key, _ in active_project_integrations]
        allowed_project_keys = set(supported_project_integration_keys)

        ingress_ports = []
        integrations_status = {}
        namespace = self.model.k8s_namespace or self.model.name
        if self.model.k8s_cluster_id and namespace and status_data.get("status") != "error":
            from citadel.service.k8s_cluster import K8sCluster
            stmt_c = select(K8sCluster).where(K8sCluster.id == self.model.k8s_cluster_id)
            res_c = await self.svc.session.exec(stmt_c)
            cluster_model = res_c.one_or_none()
            if cluster_model:
                expected_integrations_source = None
                if "citadel_project_integrations" in allowed_project_keys:
                    try:
                        manifest, _ = await render_project_integration_manifest(
                            self.svc.session,
                            self.model,
                            "citadel_project_integrations",
                        )
                        sources = extract_argo_app_sources(manifest)
                        expected_integrations_source = sources.get(
                            f"{self.model.name}-citadel-project-integrations"
                        )
                    except Exception as e:
                        logger.debug(
                            f"Could not render expected project integrations manifest for {self.model.name}: {e}"
                        )

                ingress_ports, raw_integrations_status = await check_project_k8s_status(
                    cluster_model,
                    project_name=self.model.name,
                    namespace=namespace,
                    ingress_domain=self.model.ingress_domain,
                    expected_integrations_source=expected_integrations_source,
                )
                integrations_status = {
                    k: v for k, v in (raw_integrations_status or {}).items()
                    if k in allowed_project_keys
                }

        has_active_platforms = any(
            count > 0
            for count in (
                pgsql_count,
                trino_count,
                hive_metastore_count,
                superset_count,
                airflow_count,
                kafka_count,
                nifi_count,
            )
        )
        sync_status = (self.model.sync_state or {}).get("status")
        is_decommissioned = sync_status == "decommissioned"
        has_active_integrations = not is_decommissioned and any(
            info.get("status") in ("online", "pending", "stale")
            for info in integrations_status.values()
        )
        was_synced_unreachable = (
            not is_decommissioned
            and status_data.get("status") == "error"
            and sync_status in ("completed", "in_progress")
        )
        active = has_active_platforms or has_active_integrations or was_synced_unreachable

        return {
            "active": active,
            "pgsql": pgsql_count,
            "trino": trino_count,
            "hive_metastore": hive_metastore_count,
            "superset": superset_count,
            "airflow": airflow_count,
            "kafka": kafka_count,
            "nifi": nifi_count,
            "cluster": status_data,
            "cluster_node_ips": cluster_node_ips,
            "ingress_ports": ingress_ports,
            "integrations_status": integrations_status,
            "supported_project_integrations": supported_project_integration_keys,
            "sync_state": self.model.sync_state or {},
        }

