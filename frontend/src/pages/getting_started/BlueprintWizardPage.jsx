/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useOutletContext } from 'react-router-dom';
import {
    AlertCircle,
    ArrowLeft,
    ArrowRight,
    Briefcase,
    CheckCircle2,
    Cpu,
    ExternalLink,
    HardDrive,
    Layers,
    Loader2,
    Rocket,
    Search,
    Server,
    Sparkles,
} from 'lucide-react';
import apiClient from '../../services/api';
import PageLayout from '../../components/PageLayout';
import WizardStepper from '../../components/WizardStepper';
import { cn } from '../../utils/cn';

const WIZARD_STEPS = [
    { id: 1, label: 'Choose Blueprint' },
    { id: 2, label: 'Target Project' },
    { id: 3, label: 'Configure' },
    { id: 4, label: 'Provision & Deploy' },
];

/**
 * Multi-step Quickstart Blueprint Wizard for deploying a starter data platform in one click.
 */
const BlueprintWizardPage = () => {
    const navigate = useNavigate();
    const { selectedProject, projects = [], refreshProjects } = useOutletContext() || {};

    const [currentStep, setCurrentStep] = useState(1);
    const [blueprints, setBlueprints] = useState([]);
    const [loadingBlueprints, setLoadingBlueprints] = useState(true);
    const [fetchError, setFetchError] = useState(null);
    const [blueprintSearch, setBlueprintSearch] = useState('');
    const [selectedCategory, setSelectedCategory] = useState('all');

    const [selectedBlueprintId, setSelectedBlueprintId] = useState('pgsql-starter');
    const [targetProjectId, setTargetProjectId] = useState(() =>
        selectedProject?.id ? String(selectedProject.id) : projects[0]?.id ? String(projects[0].id) : ''
    );
    const [namePrefix, setNamePrefix] = useState(
        () => `starter-${Math.random().toString(36).slice(2, 6)}`
    );
    const [sizePreset, setSizePreset] = useState('dev');
    const [deployImmediately, setDeployImmediately] = useState(true);

    const [provisioning, setProvisioning] = useState(false);
    const [provisionError, setProvisionError] = useState(null);
    const [provisionResult, setProvisionResult] = useState(null);

    useEffect(() => {
        refreshProjects?.();
    }, [refreshProjects]);

    useEffect(() => {
        if (!targetProjectId && projects.length > 0) {
            setTargetProjectId(String(selectedProject?.id || projects[0].id));
        }
    }, [projects, selectedProject?.id, targetProjectId]);

    useEffect(() => {
        let mounted = true;
        const loadBlueprints = async () => {
            try {
                const res = await apiClient.get('/fleet/_blueprints');
                if (mounted) {
                    const list = res.data?.data || [];
                    setBlueprints(list);
                    if (list.length > 0 && !list.some((b) => b.id === selectedBlueprintId)) {
                        setSelectedBlueprintId(list[0].id);
                    }
                }
            } catch (err) {
                if (mounted) {
                    setFetchError(err?.response?.data?.detail || 'Failed to load blueprint catalog');
                }
            } finally {
                if (mounted) {
                    setLoadingBlueprints(false);
                }
            }
        };
        loadBlueprints();
        return () => {
            mounted = false;
        };
    }, [selectedBlueprintId]);

    const categories = useMemo(() => {
        const unique = Array.from(
            new Set(blueprints.map((b) => b.category).filter(Boolean))
        );
        return ['all', ...unique];
    }, [blueprints]);

    const filteredBlueprints = useMemo(() => {
        const q = blueprintSearch.trim().toLowerCase();
        return blueprints.filter((bp) => {
            const matchesCategory =
                selectedCategory === 'all' || bp.category === selectedCategory;
            if (!matchesCategory) return false;
            if (!q) return true;
            const inSteps = (bp.steps || []).some((s) =>
                (s.label || '').toLowerCase().includes(q)
            );
            return (
                (bp.title || '').toLowerCase().includes(q) ||
                (bp.description || '').toLowerCase().includes(q) ||
                (bp.category || '').toLowerCase().includes(q) ||
                inSteps
            );
        });
    }, [blueprints, blueprintSearch, selectedCategory]);

    const selectedBlueprint = blueprints.find((b) => b.id === selectedBlueprintId) || null;
    const targetProject = projects.find((p) => String(p.id) === String(targetProjectId)) || null;
    const isNameValid = /^[a-z0-9][a-z0-9-]{0,20}$/.test(namePrefix.trim().toLowerCase());

    const handleProvision = async () => {
        setProvisioning(true);
        setProvisionError(null);
        try {
            const res = await apiClient.post('/fleet/_provision-blueprint', {
                blueprint_id: selectedBlueprintId,
                project_id: Number(targetProjectId),
                name_prefix: namePrefix.trim().toLowerCase(),
                size_preset: sizePreset,
                deploy_immediately: deployImmediately,
            });
            setProvisionResult(res.data?.data || null);
        } catch (err) {
            const detail = err?.response?.data?.detail;
            const formattedDetail = Array.isArray(detail)
                ? detail.map((d) => d.msg || String(d)).join('; ')
                : detail;
            setProvisionError(
                typeof formattedDetail === 'string' && formattedDetail
                    ? formattedDetail
                    : 'Failed to provision blueprint. Check cluster & project configuration.'
            );
        } finally {
            setProvisioning(false);
        }
    };

    return (
        <PageLayout
            title="Quickstart Blueprint Wizard"
            description="Deploy a pre-wired data platform stack in a few guided steps."
            isLoading={loadingBlueprints}
        >
            <div className="max-w-6xl mx-auto space-y-6">
                {fetchError && (
                    <div className="p-4 rounded-2xl bg-red-500/10 border border-red-500/30 text-sm text-red-600 dark:text-red-300">
                        {fetchError}
                    </div>
                )}

                {/* Stepper */}
                <WizardStepper
                    steps={WIZARD_STEPS}
                    currentStep={currentStep}
                    isCompletedAll={Boolean(provisionResult)}
                    disabled={provisioning}
                    onStepClick={(step) => setCurrentStep(step.id)}
                />

                {/* Step 1: Choose Blueprint */}
                {currentStep === 1 && (
                    <div className="space-y-5">
                        {/* Search & Category Filter Bar */}
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                            <div className="dxc-search-box flex-1 sm:max-w-sm">
                                <Search size={16} className="text-slate-400 shrink-0" />
                                <input
                                    type="text"
                                    value={blueprintSearch}
                                    onChange={(e) => setBlueprintSearch(e.target.value)}
                                    placeholder="Search blueprints or services..."
                                    aria-label="Search blueprints or services"
                                    className="bg-transparent text-sm focus:outline-none w-full"
                                />
                            </div>
                            {categories.length > 2 && (
                                <div className="flex flex-wrap items-center gap-1.5">
                                    {categories.map((cat) => (
                                        <button
                                            key={cat}
                                            type="button"
                                            onClick={() => setSelectedCategory(cat)}
                                            className={cn(
                                                'min-h-[36px] px-3.5 py-1.5 rounded-xl text-sm font-semibold capitalize border transition-colors',
                                                selectedCategory === cat
                                                    ? 'bg-slate-900 text-white border-slate-900 dark:bg-white dark:text-slate-900 dark:border-white'
                                                    : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50 dark:bg-slate-900/60 dark:text-slate-200 dark:border-slate-800 dark:hover:bg-slate-800'
                                            )}
                                        >
                                            {cat === 'all' ? 'All' : cat}
                                        </button>
                                    ))}
                                </div>
                            )}
                        </div>

                        {filteredBlueprints.length === 0 ? (
                            <div className="dxc-card p-10 text-center space-y-2">
                                <p className="text-sm font-semibold text-slate-600 dark:text-slate-300">
                                    No blueprints match your filter.
                                </p>
                                <button
                                    type="button"
                                    onClick={() => {
                                        setBlueprintSearch('');
                                        setSelectedCategory('all');
                                    }}
                                    className="text-xs font-semibold text-blue-500 hover:text-blue-600"
                                >
                                    Reset filters
                                </button>
                            </div>
                        ) : (
                            <div className={cn(
                                'grid auto-rows-fr gap-4',
                                filteredBlueprints.length <= 4
                                    ? 'grid-cols-1 md:grid-cols-2'
                                    : 'grid-cols-1 md:grid-cols-2 xl:grid-cols-3'
                            )}>
                                {filteredBlueprints.map((bp) => {
                                    const selected = bp.id === selectedBlueprintId;
                                    const est = bp.estimated_resources?.[sizePreset] || bp.estimated_resources?.dev;
                                    return (
                                        <button
                                            key={bp.id}
                                            id={`blueprint-card-${bp.id}`}
                                            type="button"
                                            onClick={() => setSelectedBlueprintId(bp.id)}
                                            className={cn(
                                                'h-full text-left p-5 rounded-2xl border transition-all flex flex-col justify-between gap-4',
                                                selected
                                                    ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                                    : 'bg-white border-slate-200 hover:border-slate-300 dark:bg-slate-900/50 dark:border-slate-800 dark:hover:border-slate-700'
                                            )}
                                        >
                                        <div className="space-y-2">
                                            <div className="flex items-center justify-between gap-2">
                                                <span className="dxc-badge dxc-badge-neutral text-xs">
                                                    {bp.category}
                                                </span>
                                                {bp.recommended && (
                                                    <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                                                        <Sparkles size={12} />
                                                        Recommended First
                                                    </span>
                                                )}
                                            </div>
                                            <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                                                {bp.title}
                                            </h3>
                                            <p className="text-sm text-slate-500 dark:text-slate-400 leading-relaxed">
                                                {bp.description}
                                            </p>
                                        </div>

                                        <div className="space-y-2.5 pt-3 border-t border-slate-200/70 dark:border-slate-800">
                                            <div className="flex flex-wrap items-center gap-1.5">
                                                {bp.steps.map((st, idx) => (
                                                    <React.Fragment key={st.step_key}>
                                                        <span className="px-2.5 py-1 rounded-md text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                                                            {st.label}
                                                        </span>
                                                        {idx < bp.steps.length - 1 && (
                                                            <span className="text-slate-400 text-sm">&rarr;</span>
                                                        )}
                                                    </React.Fragment>
                                                ))}
                                            </div>
                                            {est && (
                                                <div className="flex items-center gap-4 text-xs text-slate-500">
                                                    <span className="flex items-center gap-1.5">
                                                        <Cpu size={14} /> {est.cpu}
                                                    </span>
                                                    <span className="flex items-center gap-1.5">
                                                        <HardDrive size={14} /> {est.ram}
                                                    </span>
                                                </div>
                                            )}
                                        </div>
                                    </button>
                                );
                            })}
                            </div>
                        )}

                        <div className="flex justify-end">
                            <button
                                id="wizard-next-step1"
                                type="button"
                                disabled={!selectedBlueprint}
                                onClick={() => setCurrentStep(2)}
                                className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                            >
                                Next: Target Project
                                <ArrowRight size={16} />
                            </button>
                        </div>
                    </div>
                )}

                {/* Step 2: Target Project */}
                {currentStep === 2 && (
                    <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-5">
                        <div>
                            <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                                Select Target Project
                            </h3>
                            <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                                All services in <strong>{selectedBlueprint?.title}</strong> will be created inside this project and deployed to its bound Kubernetes cluster.
                            </p>
                        </div>

                        {projects.length === 0 ? (
                            <div className="p-5 rounded-2xl bg-amber-500/10 border border-amber-500/30 space-y-3">
                                <div className="flex items-center gap-2 text-amber-700 dark:text-amber-300 font-bold text-sm">
                                    <AlertCircle size={18} />
                                    No Projects Found
                                </div>
                                <p className="text-xs text-slate-600 dark:text-slate-300">
                                    Before provisioning a blueprint, register a Kubernetes Cluster, sync its Core Integrations, and create at least one Project.
                                </p>
                                <div className="flex flex-wrap gap-2">
                                    <button
                                        type="button"
                                        onClick={() => navigate('/k8s-clusters')}
                                        className="dxc-btn-secondary px-3.5 py-2 text-xs font-semibold flex items-center gap-1.5"
                                    >
                                        <Server size={14} />
                                        1. Go to K8s Clusters
                                    </button>
                                    <button
                                        type="button"
                                        onClick={() => navigate('/projects')}
                                        className="dxc-btn-primary px-3.5 py-2 text-xs font-semibold flex items-center gap-1.5"
                                    >
                                        <Briefcase size={14} />
                                        2. Create a Project
                                    </button>
                                </div>
                            </div>
                        ) : (
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                {projects.map((proj) => {
                                    const isSelected = String(proj.id) === String(targetProjectId);
                                    return (
                                        <button
                                            key={proj.id}
                                            id={`wizard-project-${proj.id}`}
                                            type="button"
                                            onClick={() => setTargetProjectId(String(proj.id))}
                                            className={cn(
                                                'p-4 rounded-xl border text-left transition-all',
                                                isSelected
                                                    ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                                    : 'border-slate-200 dark:border-slate-800 hover:border-slate-400'
                                            )}
                                        >
                                            <div className="flex items-center justify-between gap-2">
                                                <span className="text-sm font-bold text-slate-900 dark:text-white">
                                                    {proj.title}
                                                </span>
                                                <span className="dxc-badge dxc-badge-neutral text-[10px]">
                                                    {proj.name}
                                                </span>
                                            </div>
                                            {proj.ingress_domain && (
                                                <p className="text-xs text-slate-500 mt-1 truncate">
                                                    Ingress: {proj.ingress_domain}
                                                </p>
                                            )}
                                        </button>
                                    );
                                })}
                            </div>
                        )}

                        <div className="flex justify-between pt-2">
                            <button
                                type="button"
                                onClick={() => setCurrentStep(1)}
                                className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                            >
                                <ArrowLeft size={16} />
                                Back
                            </button>
                            <button
                                id="wizard-next-step2"
                                type="button"
                                disabled={!targetProject}
                                onClick={() => setCurrentStep(3)}
                                className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                            >
                                Next: Configure
                                <ArrowRight size={16} />
                            </button>
                        </div>
                    </div>
                )}

                {/* Step 3: Configure */}
                {currentStep === 3 && (
                    <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-6">
                        <div>
                            <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                                Configure Blueprint Parameters
                            </h3>
                            <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                                Choose a resource name prefix and sizing preset.
                            </p>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                            <div className="space-y-2">
                                <label
                                    htmlFor="wizard-name-prefix"
                                    className="block text-sm font-bold uppercase tracking-wider text-slate-500"
                                >
                                    Resource Name Prefix
                                </label>
                                <input
                                    id="wizard-name-prefix"
                                    type="text"
                                    value={namePrefix}
                                    onChange={(e) => setNamePrefix(e.target.value)}
                                    placeholder="e.g. demo"
                                    className="dxc-input w-full text-base"
                                />
                                {!isNameValid ? (
                                    <p className="text-sm text-red-500">
                                        Use 1–21 lowercase letters, numbers, or hyphens (must start with a letter or digit).
                                    </p>
                                ) : (
                                    <p className="text-sm text-slate-500">
                                        Services will be named{' '}
                                        <code className="font-mono">
                                            {namePrefix.trim().toLowerCase()}
                                            {selectedBlueprint?.steps?.[0]?.name_suffix}
                                        </code>
                                        , etc.
                                    </p>
                                )}
                            </div>

                            <div className="space-y-2">
                                <span className="block text-sm font-bold uppercase tracking-wider text-slate-500">
                                    Sizing Preset
                                </span>
                                <div className="grid grid-cols-2 gap-3">
                                    {['dev', 'standard'].map((preset) => {
                                        const est = selectedBlueprint?.estimated_resources?.[preset];
                                        return (
                                            <button
                                                key={preset}
                                                id={`wizard-preset-${preset}`}
                                                type="button"
                                                onClick={() => setSizePreset(preset)}
                                                className={cn(
                                                    'p-4 rounded-xl border text-left transition-all',
                                                    sizePreset === preset
                                                        ? 'border-blue-500 ring-2 ring-blue-500/20 bg-blue-500/5'
                                                        : 'border-slate-200 dark:border-slate-800'
                                                )}
                                            >
                                                <div className="text-sm font-bold uppercase">
                                                    {preset === 'dev' ? 'Dev / Evaluation' : 'Standard'}
                                                </div>
                                                {est && (
                                                    <div className="text-xs text-slate-500 mt-1">
                                                        {est.cpu} &bull; {est.ram}
                                                    </div>
                                                )}
                                            </button>
                                        );
                                    })}
                                </div>
                            </div>
                        </div>

                        <label className="flex items-center gap-3 p-4 rounded-xl border border-slate-200 dark:border-slate-800 cursor-pointer">
                            <input
                                id="wizard-deploy-immediately"
                                type="checkbox"
                                checked={deployImmediately}
                                onChange={(e) => setDeployImmediately(e.target.checked)}
                                className="w-4 h-4 rounded accent-blue-600"
                            />
                            <div>
                                <div className="text-base font-bold text-slate-900 dark:text-white">
                                    Deploy immediately to Kubernetes
                                </div>
                                <div className="text-sm text-slate-500">
                                    When enabled, Citadel will also trigger ArgoCD deployment for all created services in one go.
                                </div>
                            </div>
                        </label>

                        <div className="flex justify-between pt-2">
                            <button
                                type="button"
                                onClick={() => setCurrentStep(2)}
                                className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                            >
                                <ArrowLeft size={16} />
                                Back
                            </button>
                            <button
                                id="wizard-next-step3"
                                type="button"
                                disabled={!isNameValid}
                                onClick={() => setCurrentStep(4)}
                                className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                            >
                                Review &amp; Provision
                                <ArrowRight size={16} />
                            </button>
                        </div>
                    </div>
                )}

                {/* Step 4: Review & One-Off Provision */}
                {currentStep === 4 && (
                    <div className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-6">
                        {!provisionResult ? (
                            <>
                                <div>
                                    <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                                        Review &amp; Provision Blueprint
                                    </h3>
                                    <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                                        Clicking <strong>Provision &amp; Deploy</strong> will atomically create and wire all services below in dependency order.
                                    </p>
                                </div>

                                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 p-4 rounded-xl bg-slate-50 dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 text-sm">
                                    <div>
                                        <span className="text-slate-500 block text-xs">Blueprint</span>
                                        <span className="font-bold text-base">{selectedBlueprint?.title}</span>
                                    </div>
                                    <div>
                                        <span className="text-slate-500 block text-xs">Target Project</span>
                                        <span className="font-bold text-base">{targetProject?.title}</span>
                                    </div>
                                    <div>
                                        <span className="text-slate-500 block text-xs">Preset &amp; Action</span>
                                        <span className="font-bold text-base capitalize">
                                            {sizePreset} &bull; {deployImmediately ? 'Create + Deploy' : 'Create Only'}
                                        </span>
                                    </div>
                                </div>

                                <div className="space-y-2">
                                    <h4 className="text-sm font-bold uppercase tracking-wider text-slate-500">
                                        Services to be Provisioned
                                    </h4>
                                    <div className="divide-y divide-slate-200 dark:divide-slate-800 border border-slate-200 dark:border-slate-800 rounded-xl">
                                        {selectedBlueprint?.steps.map((step, index) => (
                                            <div key={step.step_key} className="p-4 flex items-center justify-between text-sm">
                                                <div className="flex items-center gap-3">
                                                    <span className="w-7 h-7 rounded-full bg-blue-500/15 text-blue-500 font-bold flex items-center justify-center">
                                                        {index + 1}
                                                    </span>
                                                    <div>
                                                        <div className="font-bold text-slate-900 dark:text-white">
                                                            {step.label}
                                                        </div>
                                                        <div className="text-xs text-slate-500 font-mono">
                                                            {namePrefix.trim().toLowerCase()}
                                                            {step.name_suffix}
                                                        </div>
                                                    </div>
                                                </div>
                                                <Layers size={16} className="text-slate-400" />
                                            </div>
                                        ))}
                                    </div>
                                </div>

                                {provisionError && (
                                    <div
                                        id="wizard-provision-error"
                                        className="p-4 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-600 dark:text-red-300"
                                    >
                                        {provisionError}
                                    </div>
                                )}

                                <div className="flex justify-between pt-2">
                                    <button
                                        type="button"
                                        disabled={provisioning}
                                        onClick={() => setCurrentStep(3)}
                                        className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                                    >
                                        <ArrowLeft size={16} />
                                        Back
                                    </button>
                                    <button
                                        id="wizard-provision-submit-btn"
                                        type="button"
                                        disabled={provisioning}
                                        onClick={handleProvision}
                                        className="dxc-btn-primary px-6 py-2.5 text-sm font-semibold flex items-center gap-2"
                                    >
                                        {provisioning ? (
                                            <>
                                                <Loader2 size={16} className="animate-spin" />
                                                Provisioning...
                                            </>
                                        ) : (
                                            <>
                                                <Rocket size={16} />
                                                {deployImmediately ? 'Provision & Deploy' : 'Provision Services'}
                                            </>
                                        )}
                                    </button>
                                </div>
                            </>
                        ) : (
                            <div id="wizard-provision-success" className="space-y-5">
                                <div className="flex items-center gap-3 p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30">
                                    <CheckCircle2 size={24} className="text-emerald-500 shrink-0" />
                                    <div>
                                        <h3 className="text-base font-bold text-emerald-800 dark:text-emerald-300">
                                            Blueprint Provisioned Successfully
                                        </h3>
                                        <p className="text-sm text-slate-600 dark:text-slate-300 mt-0.5">
                                            {provisionResult.deploy_state?.status === 'in_progress'
                                                ? 'Services are being deployed sequentially in the background as each upstream dependency becomes ready. Open the Data Platform Dashboard to monitor live progress.'
                                                : 'All services were created and wired together. Select any service below or open the Data Platform Dashboard.'}
                                        </p>
                                    </div>
                                </div>

                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                    {provisionResult.services?.map((svc) => (
                                        <button
                                            key={svc.id}
                                            type="button"
                                            onClick={() => navigate(svc.route)}
                                            className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 hover:border-blue-500/50 text-left flex items-center justify-between transition-all"
                                        >
                                            <div>
                                                <div className="text-sm font-bold text-slate-900 dark:text-white">
                                                    {svc.title}
                                                </div>
                                                <div className="text-xs text-slate-500 mt-0.5">
                                                    {svc.label} &bull; {svc.deployed ? 'Deployment queued' : 'Created (not deployed)'}
                                                </div>
                                            </div>
                                            <ExternalLink size={15} className="text-blue-500 shrink-0" />
                                        </button>
                                    ))}
                                </div>

                                <div className="flex flex-wrap justify-end gap-3">
                                    <button
                                        type="button"
                                        onClick={() => navigate('/')}
                                        className="dxc-btn-secondary px-5 py-2.5 text-sm font-semibold"
                                    >
                                        Go to Fleet Overview
                                    </button>
                                    {provisionResult.data_platform_route && (
                                        <button
                                            id="wizard-open-data-platform-btn"
                                            type="button"
                                            onClick={() => navigate(provisionResult.data_platform_route)}
                                            className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                                        >
                                            Open Data Platform Dashboard
                                            <ArrowRight size={16} />
                                        </button>
                                    )}
                                </div>
                            </div>
                        )}
                    </div>
                )}
            </div>
        </PageLayout>
    );
};

export default BlueprintWizardPage;
