/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { useNavigate } from 'react-router-dom';
import {
    BookOpen,
    Briefcase,
    Compass,
    Layers,
    Rocket,
    Server,
    X,
} from 'lucide-react';
import { cn } from '../utils/cn';

const WORKFLOW_STEPS = [
    {
        step: '1',
        title: 'Register a Kubernetes Cluster',
        desc: 'Add your cluster kubeconfig and sync Core Integrations (ArgoCD, Cert Manager, Envoy Gateway, operators).',
        route: '/k8s_clusters',
        icon: Server,
    },
    {
        step: '2',
        title: 'Create a Project',
        desc: 'Group services by team or environment, bind to a cluster & ingress domain, and sync Project Integrations.',
        route: '/projects',
        icon: Briefcase,
    },
    {
        step: '3',
        title: 'Deploy a Data Platform',
        desc: 'Use the Quickstart Blueprint Wizard or deploy individual services (PostgreSQL, Doris, Trino, Kafka, Superset).',
        route: '/getting-started',
        icon: Rocket,
    },
];

/**
 * Slide-over Quick Help drawer providing workflow guidance, core concepts, and tour triggers.
 */
const QuickHelpDrawer = ({ isOpen, onClose, darkMode, onOpenTour }) => {
    const navigate = useNavigate();

    if (!isOpen) return null;

    const goTo = (route) => {
        onClose();
        navigate(route);
    };

    return (
        <div className="fixed inset-0 z-[90] flex justify-end">
            <div
                className="fixed inset-0 bg-black/50 backdrop-blur-sm"
                onClick={onClose}
                aria-hidden="true"
            />
            <aside
                id="quick-help-drawer"
                className={cn(
                    'relative w-full max-w-md h-full border-l shadow-2xl flex flex-col z-10 overflow-y-auto',
                    darkMode
                        ? 'bg-[#0c0e12] border-slate-800 text-slate-100'
                        : 'bg-white border-slate-200 text-slate-900'
                )}
            >
                <div
                    className={cn(
                        'flex items-center justify-between px-6 py-5 border-b',
                        darkMode ? 'border-slate-800' : 'border-slate-200'
                    )}
                >
                    <div className="flex items-center gap-2.5">
                        <div className="p-2 rounded-xl bg-blue-500/15 text-blue-500">
                            <BookOpen size={18} />
                        </div>
                        <div>
                            <h2 className="text-lg font-bold">Citadel Quick Help</h2>
                            <p className="text-sm text-slate-500">Getting started &amp; core concepts</p>
                        </div>
                    </div>
                    <button
                        id="close-quick-help-btn"
                        type="button"
                        onClick={onClose}
                        aria-label="Close help drawer"
                        className={cn(
                            'p-2 rounded-lg transition-colors',
                            darkMode ? 'hover:bg-slate-800 text-slate-400' : 'hover:bg-slate-100 text-slate-500'
                        )}
                    >
                        <X size={18} />
                    </button>
                </div>

                <div className="p-6 space-y-6 flex-1">
                    {/* Quick Actions */}
                    <div className="grid grid-cols-2 gap-3">
                        <button
                            id="help-launch-wizard-btn"
                            type="button"
                            onClick={() => goTo('/getting-started')}
                            className="dxc-btn-primary py-2.5 px-3 text-sm font-semibold flex items-center justify-center gap-1.5"
                        >
                            <Rocket size={15} />
                            Quickstart Wizard
                        </button>
                        <button
                            id="help-start-tour-btn"
                            type="button"
                            onClick={() => {
                                onClose();
                                onOpenTour?.();
                            }}
                            className="dxc-btn-secondary py-2.5 px-3 text-sm font-semibold flex items-center justify-center gap-1.5"
                        >
                            <Compass size={15} />
                            30s UI Tour
                        </button>
                    </div>

                    {/* Workflow */}
                    <section className="space-y-3">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                            Deployment Workflow
                        </h3>
                        <div className="space-y-3">
                            {WORKFLOW_STEPS.map((item) => {
                                const Icon = item.icon;
                                return (
                                    <button
                                        key={item.step}
                                        type="button"
                                        onClick={() => goTo(item.route)}
                                        className={cn(
                                            'w-full text-left p-4 rounded-xl border transition-all flex items-start gap-3',
                                            darkMode
                                                ? 'bg-slate-900/60 border-slate-800 hover:border-blue-500/40'
                                                : 'bg-slate-50 border-slate-200 hover:border-blue-500/40'
                                        )}
                                    >
                                        <div className="w-8 h-8 rounded-lg bg-blue-500/15 text-blue-500 flex items-center justify-center shrink-0 mt-0.5">
                                            <Icon size={16} />
                                        </div>
                                        <div>
                                            <div className="text-sm font-bold">
                                                {item.step}. {item.title}
                                            </div>
                                            <p className="text-sm text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
                                                {item.desc}
                                            </p>
                                        </div>
                                    </button>
                                );
                            })}
                        </div>
                    </section>

                    {/* Glossary */}
                    <section className="space-y-3">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                            Core Concepts
                        </h3>
                        <div
                            className={cn(
                                'p-4 rounded-xl border space-y-3 text-sm',
                                darkMode ? 'bg-slate-900/40 border-slate-800' : 'bg-slate-50 border-slate-200'
                            )}
                        >
                            <div>
                                <span className="font-bold">K8s Cluster:</span>{' '}
                                <span className="text-slate-500 dark:text-slate-400">
                                    Target Kubernetes cluster managed via ArgoCD and operators.
                                </span>
                            </div>
                            <div>
                                <span className="font-bold">Project:</span>{' '}
                                <span className="text-slate-500 dark:text-slate-400">
                                    Isolated Kubernetes namespace + ArgoCD AppProject for your team or environment.
                                </span>
                            </div>
                            <div className="flex items-start gap-1.5">
                                <Layers size={14} className="text-blue-500 shrink-0 mt-0.5" />
                                <div>
                                    <span className="font-bold">Blueprint:</span>{' '}
                                    <span className="text-slate-500 dark:text-slate-400">
                                        Pre-wired combination of platform services (e.g., PostgreSQL + Hive Metastore + Trino + Superset) deployed together.
                                    </span>
                                </div>
                            </div>
                        </div>
                    </section>
                </div>
            </aside>
        </div>
    );
};

export default QuickHelpDrawer;
