/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { ArrowLeft, ArrowRight, FileText } from 'lucide-react';
import { cn } from '../../utils/cn';
import { DOMAIN_PATTERN } from './wizardUtils';

const PROJECT_NAME_PATTERN = /^[a-z0-9][a-z0-9-]{0,30}$/;

const toSlug = (value) =>
    value
        .toLowerCase()
        .replace(/[^a-z0-9-]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, 31);

/**
 * First sub-step of New Project Setup for capturing main project details
 * (title, name, Kubernetes namespace, ingress domain, and description).
 */
const ProjectBasicsStep = ({
    projectBasics,
    onChange,
    onBack,
    backLabel = 'Back',
    onNext,
}) => {
    const [nameTouched, setNameTouched] = useState(Boolean(projectBasics?.name));
    const [submittedAttempt, setSubmittedAttempt] = useState(false);

    const name = projectBasics?.name || '';
    const title = projectBasics?.title || '';
    const k8sNamespace = projectBasics?.k8s_namespace || '';
    const ingressDomain = projectBasics?.ingress_domain || '';
    const description = projectBasics?.description || '';

    const isNameValid = PROJECT_NAME_PATTERN.test(name.trim());
    const isTitleValid = title.trim().length > 0;
    const isNamespaceValid = !k8sNamespace.trim() || (k8sNamespace.trim().length <= 32 && PROJECT_NAME_PATTERN.test(k8sNamespace.trim()));
    const isIngressDomainValid = DOMAIN_PATTERN.test(ingressDomain.trim());
    const canProceed = isNameValid && isTitleValid && isNamespaceValid && isIngressDomainValid;

    const showTitleError = submittedAttempt && !isTitleValid;
    const showNameError = (submittedAttempt || Boolean(name)) && !isNameValid;
    const showNamespaceError = Boolean(k8sNamespace) && !isNamespaceValid;
    const showIngressError = (submittedAttempt || Boolean(ingressDomain.trim())) && !isIngressDomainValid;

    const handleNextClick = () => {
        if (!canProceed) {
            setSubmittedAttempt(true);
            return;
        }
        onNext();
    };

    const updateField = (field, value) => {
        onChange({
            ...projectBasics,
            [field]: value,
        });
    };

    const handleTitleChange = (value) => {
        const next = {
            ...projectBasics,
            title: value,
        };
        if (!nameTouched) {
            next.name = toSlug(value);
        }
        onChange(next);
    };

    return (
        <div className="space-y-5">
            <div>
                <h4 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
                    <FileText size={17} className="text-emerald-500" />
                    Main Project Details
                </h4>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                    Specify the project identity, Kubernetes namespace, and ingress domain before selecting cluster infrastructure.
                </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="space-y-1.5">
                    <label
                        htmlFor="wizard-project-title"
                        className="block text-xs font-bold uppercase tracking-wider text-slate-500"
                    >
                        Project Title <span className="text-red-500">*</span>
                    </label>
                    <input
                        id="wizard-project-title"
                        type="text"
                        value={title}
                        onChange={(e) => handleTitleChange(e.target.value)}
                        placeholder="e.g. Analytics Platform"
                        aria-invalid={showTitleError}
                        className={cn(
                            'dxc-input w-full text-sm',
                            showTitleError && 'border-red-500 ring-1 ring-red-500/40 focus:border-red-500'
                        )}
                    />
                    {showTitleError && (
                        <p className="text-xs text-red-500">
                            Project title is required.
                        </p>
                    )}
                </div>

                <div className="space-y-1.5">
                    <label
                        htmlFor="wizard-project-name"
                        className="block text-xs font-bold uppercase tracking-wider text-slate-500"
                    >
                        Project Name (Slug) <span className="text-red-500">*</span>
                    </label>
                    <input
                        id="wizard-project-name"
                        type="text"
                        value={name}
                        onChange={(e) => {
                            setNameTouched(true);
                            updateField('name', e.target.value.toLowerCase());
                        }}
                        placeholder="e.g. analytics-platform"
                        aria-invalid={showNameError}
                        className={cn(
                            'dxc-input w-full text-sm font-mono',
                            showNameError && 'border-red-500 ring-1 ring-red-500/40 focus:border-red-500'
                        )}
                    />
                    {showNameError && (
                        <p className="text-xs text-red-500">
                            {!name.trim()
                                ? 'Project name is required.'
                                : 'Use 1–31 lowercase letters, numbers, or hyphens (start with letter or digit).'}
                        </p>
                    )}
                </div>

                <div className="space-y-1.5">
                    <label
                        htmlFor="wizard-project-namespace"
                        className="block text-xs font-bold uppercase tracking-wider text-slate-500"
                    >
                        K8s Namespace
                    </label>
                    <input
                        id="wizard-project-namespace"
                        type="text"
                        value={k8sNamespace}
                        onChange={(e) => updateField('k8s_namespace', e.target.value.toLowerCase())}
                        placeholder={name ? `Defaults to ${name}` : 'Defaults to project name'}
                        aria-invalid={showNamespaceError}
                        className={cn(
                            'dxc-input w-full text-sm font-mono',
                            showNamespaceError && 'border-red-500 ring-1 ring-red-500/40 focus:border-red-500'
                        )}
                    />
                    {showNamespaceError && (
                        <p className="text-xs text-red-500">
                            Namespace must be a valid lowercase Kubernetes name (max 32 characters).
                        </p>
                    )}
                </div>

                <div className="space-y-1.5">
                    <label
                        htmlFor="wizard-project-ingress"
                        className="block text-xs font-bold uppercase tracking-wider text-slate-500"
                    >
                        Ingress Domain <span className="text-red-500">*</span>
                    </label>
                    <input
                        id="wizard-project-ingress"
                        type="text"
                        value={ingressDomain}
                        onChange={(e) => updateField('ingress_domain', e.target.value)}
                        placeholder="e.g. apps.example.com"
                        aria-invalid={showIngressError}
                        className={cn(
                            'dxc-input w-full text-sm',
                            showIngressError && 'border-red-500 ring-1 ring-red-500/40 focus:border-red-500'
                        )}
                    />
                    {showIngressError ? (
                        <p className="text-xs text-red-500">
                            {!ingressDomain.trim()
                                ? 'Ingress domain is required.'
                                : 'Enter a valid domain name (e.g. apps.example.com) without protocol or wildcards.'}
                        </p>
                    ) : (
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                            Used for service URLs (*.domain). DNS CNAME instructions will appear after project sync.
                        </p>
                    )}
                </div>

                <div className="space-y-1.5 md:col-span-2">
                    <label
                        htmlFor="wizard-project-description"
                        className="block text-xs font-bold uppercase tracking-wider text-slate-500"
                    >
                        Description
                    </label>
                    <input
                        id="wizard-project-description"
                        type="text"
                        value={description}
                        onChange={(e) => updateField('description', e.target.value)}
                        placeholder="Optional description for this project"
                        className="dxc-input w-full text-sm"
                    />
                </div>
            </div>

            <div className="flex justify-between pt-2">
                <button
                    type="button"
                    onClick={onBack}
                    className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                >
                    <ArrowLeft size={16} />
                    {backLabel}
                </button>
                <button
                    id="wizard-project-basics-next-btn"
                    type="button"
                    onClick={handleNextClick}
                    className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                >
                    Continue to K8s Cluster
                    <ArrowRight size={16} />
                </button>
            </div>
        </div>
    );
};

export default ProjectBasicsStep;
