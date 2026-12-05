/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import {
    ArrowLeft,
    ArrowRight,
    Briefcase,
    Compass,
    Monitor,
    Rocket,
    Server,
    X,
} from 'lucide-react';
import { cn } from '../utils/cn';

const TOUR_SLIDES = [
    {
        title: '1. Fleet Overview',
        icon: Monitor,
        description:
            'Your operational home base. Monitor Kubernetes cluster capacity, triage Action Required items, view active alerts, and check platform service health at a glance.',
    },
    {
        title: '2. Project Context Switcher',
        icon: Briefcase,
        description:
            'Use the Context dropdown in the top header to scope the entire UI to a specific Project—or select "All Projects" for a global fleet view.',
    },
    {
        title: '3. Environment First, Then Platform Services',
        icon: Server,
        description:
            'Start in the Environment section (K8s Clusters → Projects) to register your cluster and namespace before deploying databases, engines, or BI tools.',
    },
    {
        title: '4. Quickstart Blueprint Wizard',
        icon: Rocket,
        description:
            'Want a fast start? Open the Quickstart Wizard to provision a pre-wired stack (like PostgreSQL, SQL Lakehouse, or Apache Doris) in a single click.',
    },
];

/**
 * Lightweight 4-slide UI orientation modal triggered from Quick Help.
 */
const GuidedTourModal = ({ isOpen, onClose, darkMode }) => {
    const [slideIndex, setSlideIndex] = useState(0);

    if (!isOpen) return null;

    const slide = TOUR_SLIDES[slideIndex];
    const Icon = slide.icon;

    const handleClose = () => {
        setSlideIndex(0);
        onClose();
    };

    return (
        <div className="fixed inset-0 z-[100] flex items-center justify-center p-4">
            <div
                className="fixed inset-0 bg-black/60 backdrop-blur-sm"
                onClick={handleClose}
                aria-hidden="true"
            />
            <div
                id="guided-tour-modal"
                className={cn(
                    'relative w-full max-w-lg rounded-2xl border shadow-2xl p-6 z-10 space-y-5',
                    darkMode
                        ? 'bg-[#0c0e12] border-slate-800 text-slate-100'
                        : 'bg-white border-slate-200 text-slate-900'
                )}
            >
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-blue-500">
                        <Compass size={15} />
                        Citadel 30s Tour ({slideIndex + 1} / {TOUR_SLIDES.length})
                    </div>
                    <button
                        id="close-tour-modal-btn"
                        type="button"
                        onClick={handleClose}
                        aria-label="Close tour"
                        className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                    >
                        <X size={18} />
                    </button>
                </div>

                <div className="p-5 rounded-xl bg-blue-500/10 border border-blue-500/20 flex items-start gap-4">
                    <div className="p-3 rounded-xl bg-blue-500/20 text-blue-500 shrink-0">
                        <Icon size={24} />
                    </div>
                    <div>
                        <h3 className="text-lg font-bold">{slide.title}</h3>
                        <p className="text-sm text-slate-600 dark:text-slate-300 mt-1.5 leading-relaxed">
                            {slide.description}
                        </p>
                    </div>
                </div>

                <div className="flex items-center justify-between pt-1">
                    <div className="flex items-center gap-1.5">
                        {TOUR_SLIDES.map((s, idx) => (
                            <span
                                key={s.title}
                                className={cn(
                                    'w-2 h-2 rounded-full transition-all',
                                    idx === slideIndex ? 'bg-blue-500 w-5' : 'bg-slate-300 dark:bg-slate-700'
                                )}
                            />
                        ))}
                    </div>
                    <div className="flex items-center gap-2">
                        {slideIndex > 0 && (
                            <button
                                type="button"
                                onClick={() => setSlideIndex((i) => i - 1)}
                                className="dxc-btn-secondary px-3 py-1.5 text-xs font-semibold flex items-center gap-1"
                            >
                                <ArrowLeft size={14} />
                                Back
                            </button>
                        )}
                        {slideIndex < TOUR_SLIDES.length - 1 ? (
                            <button
                                id="tour-next-btn"
                                type="button"
                                onClick={() => setSlideIndex((i) => i + 1)}
                                className="dxc-btn-primary px-4 py-1.5 text-xs font-semibold flex items-center gap-1"
                            >
                                Next
                                <ArrowRight size={14} />
                            </button>
                        ) : (
                            <button
                                id="tour-finish-btn"
                                type="button"
                                onClick={handleClose}
                                className="dxc-btn-primary px-4 py-1.5 text-xs font-semibold"
                            >
                                Got it
                            </button>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
};

export default GuidedTourModal;
