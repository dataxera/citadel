/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

export const PROJECT_INTEGRATIONS_CONFIG = [
    { key: 'namespace', name: 'Namespace', resource: 'Namespace' },
    { key: 'argocd_project', name: 'ArgoCD Project', resource: 'AppProject' },
    { key: 'self_signed_issuer', name: 'Self-Signed Issuer', resource: 'Issuer' },
    { key: 'trusted_certs', name: 'Trusted Certs', resource: 'Secret' },
    { key: 'container_registries', name: 'Container Registries', resource: 'Secret' },
    { key: 'envoy_gateway', name: 'Envoy Gateway', resource: 'Gateway', requiresIngressDomain: true },
    { key: 'wildcard_certificate', name: 'Wildcard Certificate', resource: 'Certificate', requiresIngressDomain: true },
    { key: 'citadel_project_integrations', name: 'Project Integrations', resource: 'Application' },
];

/**
 * Return the subset of PROJECT_INTEGRATIONS_CONFIG supported by the project's cluster stack.
 *
 * @param {Object|null} projectState - Project state from the backend _state endpoint.
 * @returns {Array<Object>} Active project integration descriptors.
 */
export const getActiveProjectIntegrations = (projectState) => {
    const supported = projectState?.supported_project_integrations;
    if (Array.isArray(supported) && supported.length > 0) {
        const allowed = new Set(supported);
        return PROJECT_INTEGRATIONS_CONFIG.filter((item) => allowed.has(item.key));
    }
    return PROJECT_INTEGRATIONS_CONFIG;
};

/**
 * Determine whether a project on an online cluster requires integration syncing.
 *
 * @param {Object} project - Project record.
 * @param {Object|null} projectState - Project state from the backend _state endpoint.
 * @param {Object} [options]
 * @param {Object|null} [options.certData=null] - Optional Cert Manager status data.
 * @returns {boolean} True when project integrations need to be installed or updated.
 */
export const projectNeedsIntegrationSync = (
    project,
    projectState,
    { certData = null } = {}
) => {
    if (!project?.k8s_cluster_id) return false;
    if (!projectState || projectState.cluster?.status !== 'online') return false;
    if (projectState.sync_state?.status === 'in_progress') return false;
    if (projectState.sync_state?.status === 'error') return true;

    const integrationsStatus = projectState.integrations_status;
    if (integrationsStatus && Object.keys(integrationsStatus).length > 0) {
        return getActiveProjectIntegrations(projectState).some((item) => {
            if (item.requiresIngressDomain && !project.ingress_domain) {
                return false;
            }
            const info = integrationsStatus[item.key];
            const status = info?.status;
            if (info?.drifted || status === 'outdated') {
                return true;
            }
            if (status === 'online' || status === 'pending') {
                return false;
            }
            return !status || status === 'offline' || status === 'error' || status === 'stale';
        });
    }

    const hasGateway = Boolean(projectState.ingress_ports && projectState.ingress_ports.length > 0);
    const hasMissingOrUnhealthyIssuer = Boolean(
        certData && (
            (certData.issuers || []).length === 0 ||
            (certData.issuers || []).some((issuer) => issuer.status !== 'Ready')
        )
    );

    return !hasGateway || hasMissingOrUnhealthyIssuer;
};
