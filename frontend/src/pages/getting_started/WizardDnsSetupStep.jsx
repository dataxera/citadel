/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight, Check, Copy, Globe, Info } from 'lucide-react';
import { extractLoadBalancerTargets } from './wizardUtils';

const IPV4_PATTERN = /^\d{1,3}(?:\.\d{1,3}){3}$/;

/**
 * Wizard step instructing the user to configure a DNS CNAME/A record
 * for their project's wildcard ingress domain pointing to the Envoy Gateway LoadBalancer.
 */
const WizardDnsSetupStep = ({
    project,
    projectState,
    onBack,
    onNext,
    nextLabel = 'Next: Configure',
}) => {
    const [copiedKey, setCopiedKey] = useState(null);
    const ingressDomain = project?.ingress_domain?.trim() || '';
    const wildcardHost = ingressDomain ? `*.${ingressDomain}` : '';
    const lbTargets = useMemo(() => extractLoadBalancerTargets(projectState), [projectState]);

    const handleCopy = (key, value) => {
        if (!value) return;
        navigator.clipboard?.writeText(value).catch(() => {});
        setCopiedKey(key);
        setTimeout(() => {
            setCopiedKey((prev) => (prev === key ? null : prev));
        }, 1800);
    };

    return (
        <div id="wizard-dns-step" className="dxc-card p-6 border border-slate-200 dark:border-slate-800 space-y-5">
            <div>
                <h3 className="text-lg font-bold text-slate-900 dark:text-white flex items-center gap-2">
                    <Globe size={18} className="text-indigo-500" />
                    Configure DNS CNAME Record
                </h3>
                <p className="text-sm text-slate-500 dark:text-slate-400 mt-1">
                    Your project <strong className="text-slate-800 dark:text-slate-200">{project?.title}</strong> is synced and its Envoy Gateway LoadBalancer is ready. Configure the following DNS record in your DNS provider so deployed services are reachable over HTTPS.
                </p>
            </div>

            <div className="p-4 rounded-xl bg-indigo-500/5 border border-indigo-500/25 space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                    <div className="p-3 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 space-y-1">
                        <span className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
                            Host / Name
                        </span>
                        <div className="flex items-center justify-between gap-2">
                            <code id="wizard-dns-wildcard-host" className="text-xs font-mono font-semibold text-slate-900 dark:text-white truncate">
                                {wildcardHost}
                            </code>
                            <button
                                type="button"
                                onClick={() => handleCopy('host', wildcardHost)}
                                title="Copy wildcard domain"
                                className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500 shrink-0"
                            >
                                {copiedKey === 'host' ? <Check size={14} className="text-emerald-500" /> : <Copy size={14} />}
                            </button>
                        </div>
                    </div>

                    <div className="p-3 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 space-y-1">
                        <span className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
                            Record Type
                        </span>
                        <div className="text-xs font-mono font-bold text-indigo-600 dark:text-indigo-400">
                            {lbTargets.some((t) => IPV4_PATTERN.test(t)) ? 'A (or CNAME for hostname)' : 'CNAME'}
                        </div>
                    </div>

                    <div className="p-3 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 space-y-1">
                        <span className="block text-[10px] font-bold uppercase tracking-wider text-slate-500">
                            Target / LoadBalancer
                        </span>
                        {lbTargets.length === 0 ? (
                            <span className="text-xs text-slate-500 italic">Pending LoadBalancer IP...</span>
                        ) : (
                            <div className="space-y-1">
                                {lbTargets.map((target) => (
                                    <div key={target} className="flex items-center justify-between gap-2">
                                        <code className="text-xs font-mono font-semibold text-slate-900 dark:text-white truncate wizard-dns-lb-target">
                                            {target}
                                        </code>
                                        <button
                                            type="button"
                                            onClick={() => handleCopy(`target-${target}`, target)}
                                            title="Copy LoadBalancer target"
                                            className="p-1 rounded hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-500 shrink-0"
                                        >
                                            {copiedKey === `target-${target}` ? <Check size={14} className="text-emerald-500" /> : <Copy size={14} />}
                                        </button>
                                    </div>
                                ))}
                            </div>
                        )}
                    </div>
                </div>

                <div className="flex items-start gap-2.5 text-xs text-slate-600 dark:text-slate-300">
                    <Info size={15} className="text-indigo-500 shrink-0 mt-0.5" />
                    <span>
                        Point <strong>{wildcardHost}</strong> to the LoadBalancer target above. Deployed services will be accessible at{' '}
                        <code className="font-mono text-indigo-600 dark:text-indigo-300">
                            https://&lt;service-name&gt;.{ingressDomain}
                        </code>
                        .
                    </span>
                </div>
            </div>

            <div className="flex justify-between pt-2">
                <button
                    id="wizard-dns-back-btn"
                    type="button"
                    onClick={onBack}
                    className="dxc-btn-secondary px-4 py-2 text-sm font-semibold flex items-center gap-2"
                >
                    <ArrowLeft size={16} />
                    Back to Target Project
                </button>
                <button
                    id="wizard-dns-next-btn"
                    type="button"
                    onClick={onNext}
                    className="dxc-btn-primary px-5 py-2.5 text-sm font-semibold flex items-center gap-2"
                >
                    {nextLabel}
                    <ArrowRight size={16} />
                </button>
            </div>
        </div>
    );
};

export default WizardDnsSetupStep;
