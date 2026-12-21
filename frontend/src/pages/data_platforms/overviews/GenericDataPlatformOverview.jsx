/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    AlertTriangle,
    ArrowRight,
    Check,
    Clock,
    Copy,
    Cpu,
    ExternalLink,
    GitBranch,
    HardDrive,
    Layers,
    MemoryStick,
    Server,
    Terminal,
} from 'lucide-react';
import { cn } from '../../../utils/cn';
import StatusBadge from '../../../components/StatusBadge';
import SyncProgressAccordion from '../../../components/SyncProgressAccordion';
import { computeDeployProgressPercent } from '../../../utils/deployProgress';

const DEPLOY_STEP_STYLE = {
    pending: 'bg-slate-500/10 text-slate-500 border-slate-500/20',
    waiting_ready: 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/30',
    creating: 'bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border-indigo-500/30',
    provisioning: 'bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/30',
    deploying: 'bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/30',
    failed: 'bg-red-500/10 text-red-600 dark:text-red-400 border-red-500/30',
};

const DEPLOY_STEP_LABEL = {
    pending: 'Queued',
    waiting_ready: 'Waiting on dependency',
    creating: 'Creating resource',
    provisioning: 'Provisioning',
    deploying: 'Provisioning',
    failed: 'Failed',
};

const parseGiB = (val) => {
    if (!val || typeof val !== 'string') return 0;
    const match = val.trim().match(/^(\d+(?:\.\d+)?)\s*(Gi|G|Mi|M|Ti|T)?$/i);
    if (!match) return 0;
    const num = parseFloat(match[1]);
    const unit = (match[2] || 'Gi').toLowerCase();
    if (unit === 'ti' || unit === 't') return num * 1024;
    if (unit === 'mi' || unit === 'm') return num / 1024;
    return num;
};

const formatNum = (n) => {
    if (typeof n !== 'number' || Number.isNaN(n)) return '0';
    return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/\.?0+$/, '');
};

const computeTotalResources = (services) => {
    let cpuReq = 0;
    let cpuLim = 0;
    let memReq = 0;
    let memLim = 0;
    let storageGiB = 0;
    let hasAny = false;

    for (const svc of services) {
        const res = svc.resources;
        if (!res || Object.keys(res).length === 0) continue;
        hasAny = true;
        const count = Number(res.instances || res.replica_count || 1);

        if (typeof res.cpu_request === 'number') cpuReq += res.cpu_request * count;
        if (typeof res.cpu_limit === 'number') cpuLim += res.cpu_limit * count;
        if (typeof res.mem_request === 'number') memReq += res.mem_request * count;
        if (typeof res.mem_limit === 'number') memLim += res.mem_limit * count;

        if (typeof res.fe_cpu_request === 'number') cpuReq += res.fe_cpu_request;
        if (typeof res.fe_cpu_limit === 'number') cpuLim += res.fe_cpu_limit;
        if (typeof res.be_cpu_request === 'number') cpuReq += res.be_cpu_request;
        if (typeof res.be_cpu_limit === 'number') cpuLim += res.be_cpu_limit;
        if (typeof res.fe_mem_request === 'number') memReq += res.fe_mem_request;
        if (typeof res.fe_mem_limit === 'number') memLim += res.fe_mem_limit;
        if (typeof res.be_mem_request === 'number') memReq += res.be_mem_request;
        if (typeof res.be_mem_limit === 'number') memLim += res.be_mem_limit;

        for (const prefix of ['web', 'worker', 'scheduler']) {
            if (typeof res[`${prefix}_cpu_request`] === 'number') cpuReq += res[`${prefix}_cpu_request`];
            if (typeof res[`${prefix}_cpu_limit`] === 'number') cpuLim += res[`${prefix}_cpu_limit`];
            if (typeof res[`${prefix}_mem_request`] === 'number') memReq += res[`${prefix}_mem_request`];
            if (typeof res[`${prefix}_mem_limit`] === 'number') memLim += res[`${prefix}_mem_limit`];
        }

        if (res.storage_size) storageGiB += parseGiB(res.storage_size) * count;
        if (res.fe_storage_size) storageGiB += parseGiB(res.fe_storage_size);
        if (res.be_storage_size) storageGiB += parseGiB(res.be_storage_size);
    }

    return { hasAny, cpuReq, cpuLim, memReq, memLim, storageGiB };
};

const parseHostPort = (endpoint, defaultPort) => {
    const first = String(endpoint || '').split(',')[0].trim();
    const cleaned = first.replace(/^[a-z]+:\/\//i, '');
    const parts = cleaned.split(':');
    return {
        host: parts[0] || first,
        port: parts[1] || defaultPort,
    };
};

const buildConnectionGuides = (services, blueprintId) => {
    const guides = [];

    for (const svc of services) {
        const key = svc.service_key;
        const endpoints = svc.endpoints || {};
        const internal = svc.internal_endpoints || {};

        if (key === 'trino' && svc.external_url) {
            const catalog = blueprintId === 'sql-lakehouse' ? 'iceberg' : 'hive';
            guides.push({
                id: `guide-${svc.step_key}`,
                title: `Connect to ${svc.label || 'Trino'}`,
                instruction:
                    'Query your lakehouse tables via the Trino CLI or configure your JDBC/BI client with this server URL:',
                command: `trino --server ${svc.external_url} --catalog ${catalog} --schema default`,
                route: svc.route,
            });
        } else if (key === 'pgsql' && endpoints.load_balancer) {
            const { host, port } = parseHostPort(endpoints.load_balancer, '5432');
            const dbUser = internal.db_user || 'app';
            const dbName = internal.db_name || 'app';
            guides.push({
                id: `guide-${svc.step_key}`,
                title: `Connect to ${svc.title || svc.label || 'PostgreSQL'}`,
                instruction:
                    'Connect externally with psql or any PostgreSQL client (retrieve the password from the service Connection tab):',
                command: `psql "host=${host} port=${port} user=${dbUser} dbname=${dbName}"`,
                meta: [
                    { label: 'Host', value: host },
                    { label: 'Port', value: port },
                    { label: 'Database', value: dbName },
                    { label: 'User', value: dbUser },
                ],
                route: svc.route,
            });
        } else if ((key === 'doris' || key === 'doris_disaggregated') && endpoints.query_uri) {
            const { host, port } = parseHostPort(endpoints.query_uri, '9030');
            guides.push({
                id: `guide-${svc.step_key}`,
                title: `Connect to ${svc.title || svc.label || 'Apache Doris'}`,
                instruction:
                    'Run analytical SQL queries using any MySQL-compatible client:',
                command: `mysql -h ${host} -P ${port} -u root -p`,
                route: svc.route,
            });
        } else if (key === 'kafka' && endpoints.kafka_external_url) {
            guides.push({
                id: `guide-${svc.step_key}`,
                title: `Connect to ${svc.title || svc.label || 'Apache Kafka'}`,
                instruction:
                    'Point your Kafka producers and consumers at the external bootstrap server:',
                command: `kafka-console-producer.sh --bootstrap-server ${endpoints.kafka_external_url} --topic my-topic`,
                route: svc.route,
            });
        } else if (key === 'airflow' && svc.dags_config) {
            const { enabled, repo_url: repoUrl, branch = 'main', subpath = 'dags' } =
                svc.dags_config;
            if (enabled && repoUrl) {
                const cleanSubpath = String(subpath || 'dags').replace(/^\/+/, '');
                guides.push({
                    id: `guide-${svc.step_key}`,
                    title: `Deploy DAGs to ${svc.title || svc.label || 'Apache Airflow'}`,
                    instruction:
                        'Commit and push your Airflow DAG Python files to the configured Git repository, branch, and directory below — git-sync will load them automatically:',
                    command: `git clone -b ${branch} ${repoUrl}`,
                    meta: [
                        { label: 'Repository', value: repoUrl },
                        { label: 'Branch', value: branch },
                        { label: 'DAGs Path', value: `/${cleanSubpath}` },
                    ],
                    route: svc.route,
                });
            } else {
                guides.push({
                    id: `guide-${svc.step_key}`,
                    title: `Configure DAGs for ${svc.title || svc.label || 'Apache Airflow'}`,
                    instruction:
                        'DAGs Git-Sync is not enabled on this Airflow instance. Enable DAGs Git-Sync and link a Git repository in the Airflow service Configuration to deploy DAGs automatically.',
                    route: svc.route,
                });
            }
        }
    }

    return guides;
};

/**
 * Generic Overview tab content for a deployed Data Platform suite,
 * showing blueprint summary, quick-launch UIs, external connection instructions,
 * and a compact grid of deployed services.
 */
const GenericDataPlatformOverview = ({
    statusData,
    canExecute,
    actionLoading,
    onResumeDeploy,
    darkMode = true,
}) => {
    const navigate = useNavigate();
    const [copiedKey, setCopiedKey] = useState(null);

    const services = useMemo(() => statusData?.services || [], [statusData?.services]);
    const deployState = statusData?.deploy_state || {};
    const deploySteps = deployState.steps || {};
    const hasDeployState = Boolean(deployState.status);
    const showDeployProgress = hasDeployState && deployState.status !== 'completed';
    const blueprint = statusData?.blueprint;

    const stepEntries = Object.values(deploySteps);
    const completedSteps = stepEntries.filter((s) => s.status === 'completed').length;
    const totalSteps = stepEntries.length || services.length;
    const progressPercent = computeDeployProgressPercent(deploySteps, totalSteps);

    const progressTitle =
        deployState.status === 'in_progress'
            ? 'Deployment in Progress'
            : deployState.status === 'completed'
                ? 'Deployment Completed'
                : 'Deployment Failed';

    const accordionSteps = services.map((svc) => {
        const stepDeploy = deploySteps[svc.step_key];
        return {
            key: svc.step_key,
            id: `dp-deploy-step-chip-${svc.step_key}`,
            label: svc.label || svc.step_key,
            status: stepDeploy?.status || 'pending',
        };
    });

    const serviceLabelByStepKey = useMemo(() => {
        const map = {};
        for (const svc of services) {
            if (svc.step_key) {
                map[svc.step_key] = svc.label || svc.title || svc.step_key;
            }
        }
        return map;
    }, [services]);

    const totals = useMemo(() => computeTotalResources(services), [services]);
    const quickLaunchServices = useMemo(
        () => services.filter((svc) => Boolean(svc.external_url)),
        [services]
    );
    const connectionGuides = useMemo(
        () => buildConnectionGuides(services, statusData?.blueprint_id),
        [services, statusData?.blueprint_id]
    );

    const handleCopy = async (key, value) => {
        try {
            await navigator.clipboard.writeText(String(value));
            setCopiedKey(key);
            setTimeout(() => setCopiedKey(null), 1800);
        } catch (err) {
            console.error('Failed to copy value:', err);
        }
    };

    return (
        <div className="space-y-4 animate-in fade-in slide-in-from-top-4 duration-500">
            {showDeployProgress && (
                <SyncProgressAccordion
                    id="dp-deploy-progress-panel"
                    toggleId="dp-deploy-progress-toggle"
                    status={deployState.status}
                    title={progressTitle}
                    subtitle={deployState.message}
                    completedCount={completedSteps}
                    totalCount={totalSteps}
                    progressPercent={progressPercent}
                    steps={accordionSteps}
                    onResume={canExecute && onResumeDeploy ? onResumeDeploy : undefined}
                    resuming={actionLoading}
                    resumeId="dp-resume-deploy-btn"
                />
            )}

            {/* Suite Summary, Quick Access & External Connection Instructions */}
            <div
                id="dp-suite-summary-panel"
                className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-3"
            >
                <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="space-y-1 min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-600 dark:text-indigo-400">
                                <Layers size={14} />
                                {blueprint?.title || statusData?.blueprint_id || 'Data Platform'}
                            </span>
                            {blueprint?.category && (
                                <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                                    {blueprint.category}
                                </span>
                            )}
                            {statusData?.size_preset && (
                                <span className="px-2 py-0.5 rounded-full text-[11px] font-mono font-medium bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20">
                                    {statusData.size_preset} preset
                                </span>
                            )}
                        </div>
                        {blueprint?.description && (
                            <p className="text-xs text-slate-500 dark:text-slate-400 max-w-3xl">
                                {blueprint.description}
                            </p>
                        )}
                    </div>

                    {quickLaunchServices.length > 0 && (
                        <div className="flex flex-wrap items-center gap-2 shrink-0">
                            {quickLaunchServices.map((svc) => (
                                <a
                                    key={`quick-ui-${svc.step_key}`}
                                    href={svc.external_url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="dxc-btn-primary px-3 py-1.5 text-xs inline-flex items-center gap-1.5"
                                >
                                    <ExternalLink size={12} />
                                    {svc.label || svc.title} UI
                                </a>
                            ))}
                        </div>
                    )}
                </div>

                {totals.hasAny && (
                    <div className="flex flex-wrap items-center gap-2.5 pt-2.5 border-t border-slate-100 dark:border-slate-800 text-xs text-slate-600 dark:text-slate-300">
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100/80 dark:bg-slate-800/80">
                            <Cpu size={13} className="text-blue-500" />
                            <span className="text-slate-500 dark:text-slate-400">CPU:</span>
                            <span className="font-mono font-semibold">
                                {formatNum(totals.cpuReq)}–{formatNum(totals.cpuLim)} vCPU
                            </span>
                        </span>
                        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100/80 dark:bg-slate-800/80">
                            <MemoryStick size={13} className="text-violet-500" />
                            <span className="text-slate-500 dark:text-slate-400">RAM:</span>
                            <span className="font-mono font-semibold">
                                {formatNum(totals.memReq)}–{formatNum(totals.memLim)} GiB
                            </span>
                        </span>
                        {totals.storageGiB > 0 && (
                            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100/80 dark:bg-slate-800/80">
                                <HardDrive size={13} className="text-emerald-500" />
                                <span className="text-slate-500 dark:text-slate-400">Storage:</span>
                                <span className="font-mono font-semibold">
                                    {formatNum(totals.storageGiB)} GiB
                                </span>
                            </span>
                        )}
                    </div>
                )}

                {connectionGuides.length > 0 && (
                    <div
                        id="dp-connection-guides"
                        className="pt-3 border-t border-slate-100 dark:border-slate-800 space-y-2.5"
                    >
                        {connectionGuides.map((guide) => (
                            <div
                                key={guide.id}
                                className="rounded-lg border border-slate-200/80 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-950/50 p-3 space-y-2"
                            >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800 dark:text-slate-200">
                                        <Terminal size={13} className="text-indigo-400" />
                                        <span>{guide.title}</span>
                                    </div>
                                    {guide.route && (
                                        <button
                                            type="button"
                                            onClick={() => navigate(guide.route)}
                                            className="text-[11px] font-medium text-blue-500 hover:text-blue-600"
                                        >
                                            Connection details &rarr;
                                        </button>
                                    )}
                                </div>
                                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                                    {guide.instruction}
                                </p>
                                {guide.meta && (
                                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                                        {guide.meta.map((item) => (
                                            <span
                                                key={`${guide.id}-${item.label}`}
                                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-200/70 dark:bg-slate-800 text-slate-700 dark:text-slate-300"
                                            >
                                                <span className="text-slate-500">{item.label}:</span>
                                                <code className="font-mono font-semibold">{item.value}</code>
                                            </span>
                                        ))}
                                    </div>
                                )}
                                {guide.command && (
                                    <div className="flex items-center justify-between gap-2 px-3 py-1.5 rounded-md bg-slate-900 dark:bg-slate-900 border border-slate-800 text-xs">
                                        <code className="font-mono text-emerald-400 truncate">
                                            {guide.command}
                                        </code>
                                        <button
                                            type="button"
                                            onClick={() => handleCopy(guide.id, guide.command)}
                                            title="Copy command"
                                            className="p-1 rounded hover:bg-slate-800 text-slate-400 hover:text-slate-200 shrink-0"
                                        >
                                            {copiedKey === guide.id ? (
                                                <Check size={13} className="text-emerald-400" />
                                            ) : (
                                                <Copy size={13} />
                                            )}
                                        </button>
                                    </div>
                                )}
                            </div>
                        ))}
                    </div>
                )}
            </div>

            {/* Compact Service Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
                {services.map((svc) => {
                    const stepDeploy = deploySteps[svc.step_key];
                    const showStepDeployBadge =
                        stepDeploy && stepDeploy.status !== 'completed';
                    const stepStyle = showStepDeployBadge
                        ? DEPLOY_STEP_STYLE[stepDeploy.status] || DEPLOY_STEP_STYLE.pending
                        : null;

                    const res = svc.resources || {};
                    const replicaLabel =
                        res.instances !== undefined
                            ? `${res.instances} ${res.instances === 1 ? 'instance' : 'instances'}`
                            : res.replica_count !== undefined
                                ? `${res.replica_count} ${res.replica_count === 1 ? 'replica' : 'replicas'}`
                                : null;

                    const isAttentionStatus =
                        svc.status === 'error' ||
                        svc.status === 'pending' ||
                        svc.status === 'decommissioning' ||
                        stepDeploy?.status === 'failed';
                    const statusMessage = svc.message || stepDeploy?.message;
                    const deps = svc.depends_on || [];

                    return (
                        <div
                            key={`${svc.step_key}-${svc.id}`}
                            id={`dp-service-card-${svc.step_key}`}
                            className={cn(
                                'rounded-xl border p-3.5 flex flex-col justify-between gap-2.5 transition-colors',
                                darkMode
                                    ? 'bg-slate-900/60 border-slate-800 hover:border-slate-700'
                                    : 'bg-white border-slate-200 hover:border-slate-300'
                            )}
                        >
                            <div className="space-y-2">
                                {/* Compact Header */}
                                <div className="flex items-start justify-between gap-2">
                                    <div className="flex items-center gap-2 min-w-0">
                                        <div className="w-7 h-7 rounded-lg bg-indigo-500/10 text-indigo-400 flex items-center justify-center shrink-0">
                                            <Server size={14} />
                                        </div>
                                        <div className="min-w-0">
                                            <h4
                                                className="text-xs font-semibold text-slate-900 dark:text-slate-100 truncate"
                                                title={svc.title}
                                            >
                                                {svc.title}
                                            </h4>
                                            <p
                                                className="text-[11px] text-slate-500 dark:text-slate-400 truncate"
                                                title={`${svc.label} • ${svc.name}`}
                                            >
                                                {svc.label}
                                            </p>
                                        </div>
                                    </div>
                                    <div className="flex items-center gap-1 shrink-0">
                                        {showStepDeployBadge && (
                                            <span
                                                className={cn(
                                                    'inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[10px] font-semibold',
                                                    stepStyle
                                                )}
                                            >
                                                {(stepDeploy.status === 'creating' ||
                                                    stepDeploy.status === 'provisioning' ||
                                                    stepDeploy.status === 'deploying' ||
                                                    stepDeploy.status === 'waiting_ready') && (
                                                    <Clock size={10} />
                                                )}
                                                {DEPLOY_STEP_LABEL[stepDeploy.status] || stepDeploy.status}
                                            </span>
                                        )}
                                        <StatusBadge status={svc.status || 'offline'} />
                                    </div>
                                </div>

                                {/* Compact Resource & Dependency Chips */}
                                {(replicaLabel ||
                                    typeof res.cpu_limit === 'number' ||
                                    typeof res.mem_limit === 'number' ||
                                    typeof res.web_cpu_limit === 'number' ||
                                    res.storage_size ||
                                    deps.length > 0) && (
                                    <div className="flex flex-wrap items-center gap-1 text-[11px]">
                                        {replicaLabel && (
                                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-medium">
                                                {replicaLabel}
                                            </span>
                                        )}
                                        {typeof res.cpu_request === 'number' &&
                                            typeof res.cpu_limit === 'number' && (
                                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono">
                                                    <Cpu size={10} className="text-blue-400" />
                                                    {formatNum(res.cpu_request)}–{formatNum(res.cpu_limit)} vCPU
                                                </span>
                                            )}
                                        {typeof res.mem_request === 'number' &&
                                            typeof res.mem_limit === 'number' && (
                                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono">
                                                    <MemoryStick size={10} className="text-violet-400" />
                                                    {formatNum(res.mem_request)}–{formatNum(res.mem_limit)} GiB
                                                </span>
                                            )}
                                        {typeof res.web_cpu_request === 'number' &&
                                            typeof res.web_cpu_limit === 'number' && (
                                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono">
                                                    <Cpu size={10} className="text-blue-400" />
                                                    {formatNum((res.web_cpu_request || 0) + (res.worker_cpu_request || 0) + (res.scheduler_cpu_request || 0))}–{formatNum((res.web_cpu_limit || 0) + (res.worker_cpu_limit || 0) + (res.scheduler_cpu_limit || 0))} vCPU
                                                </span>
                                            )}
                                        {typeof res.web_mem_request === 'number' &&
                                            typeof res.web_mem_limit === 'number' && (
                                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono">
                                                    <MemoryStick size={10} className="text-violet-400" />
                                                    {formatNum((res.web_mem_request || 0) + (res.worker_mem_request || 0) + (res.scheduler_mem_request || 0))}–{formatNum((res.web_mem_limit || 0) + (res.worker_mem_limit || 0) + (res.scheduler_mem_limit || 0))} GiB
                                                </span>
                                            )}
                                        {res.storage_size && (
                                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono">
                                                <HardDrive size={10} className="text-emerald-400" />
                                                {res.storage_size}
                                            </span>
                                        )}
                                        {deps.map((depKey) => (
                                            <span
                                                key={`${svc.step_key}-dep-${depKey}`}
                                                className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-600 dark:text-indigo-300 border border-indigo-500/20"
                                                title={`Depends on ${serviceLabelByStepKey[depKey] || depKey}`}
                                            >
                                                <GitBranch size={10} />
                                                {serviceLabelByStepKey[depKey] || depKey}
                                            </span>
                                        ))}
                                    </div>
                                )}

                                {/* Attention / Health Message */}
                                {statusMessage && isAttentionStatus && (
                                    <div
                                        className={cn(
                                            'flex items-start gap-1.5 text-[11px] px-2.5 py-1.5 rounded-lg border',
                                            svc.status === 'error' || stepDeploy?.status === 'failed'
                                                ? 'bg-red-500/10 border-red-500/30 text-red-600 dark:text-red-300'
                                                : 'bg-amber-500/10 border-amber-500/30 text-amber-700 dark:text-amber-300'
                                        )}
                                    >
                                        <AlertTriangle size={12} className="shrink-0 mt-0.5" />
                                        <span className="line-clamp-2">{statusMessage}</span>
                                    </div>
                                )}
                            </div>

                            {/* Compact Footer */}
                            <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-slate-800/80">
                                <span
                                    className="text-[11px] text-slate-500 dark:text-slate-400 truncate"
                                    title={statusMessage || svc.name}
                                >
                                    {!isAttentionStatus && statusMessage ? statusMessage : svc.name}
                                </span>

                                <button
                                    type="button"
                                    onClick={() => navigate(svc.route)}
                                    className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-500 hover:text-blue-600 shrink-0"
                                >
                                    <span>Manage</span>
                                    <ArrowRight size={12} />
                                </button>
                            </div>
                        </div>
                    );
                })}
            </div>
        </div>
    );
};

export default GenericDataPlatformOverview;
