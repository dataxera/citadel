// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useState } from 'react';
import { Key, Copy, Check, Shield } from 'lucide-react';
import PanelCard from '../../components/PanelCard';
import ConfigServiceView, { ConfigKeyValueRow } from '../../components/ConfigServiceView';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';
import { cn } from '../../utils/cn';

const SSHPublicKeyCopy = ({ publicKey, darkMode }) => {
    const [copied, setCopied] = useState(false);

    if (!publicKey) {
        return <span className="text-sm text-slate-400 italic">No public key available</span>;
    }

    const handleCopy = () => {
        navigator.clipboard?.writeText(publicKey);
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
    };

    return (
        <div className={cn(
            'p-3 rounded-xl border flex items-start justify-between gap-3 text-sm font-mono',
            darkMode ? 'bg-slate-950/60 border-slate-800 text-slate-300' : 'bg-slate-50 border-slate-200 text-slate-700',
        )}>
            <div className="break-all flex-1 select-all select-text text-xs leading-relaxed">
                {publicKey}
            </div>
            <button
                type="button"
                onClick={handleCopy}
                className="px-2.5 py-1.5 hover:bg-slate-200 dark:hover:bg-slate-800 rounded-lg transition-colors text-slate-400 hover:text-blue-500 flex items-center gap-1.5 shrink-0 text-xs font-sans font-semibold"
                title="Copy Public Key"
            >
                {copied ? <Check size={14} className="text-emerald-500" /> : <Copy size={14} />}
                <span>{copied ? 'Copied!' : 'Copy'}</span>
            </button>
        </div>
    );
};

/**
 * Detail page for an SSH Key with Overview and Configuration tabs.
 */
const ServiceView = ({
    darkMode,
    selectedProject,
    sshKey,
    sshKeysHook,
    onBack,
    initialTab = DEFAULT_SERVICE_TAB,
}) => {
    const { fetchKeys } = sshKeysHook;

    if (!sshKey) return null;

    const keySizeDisplay = sshKey.algorithm === 'rsa' && sshKey.key_size
        ? `${sshKey.key_size} bits`
        : 'N/A';

    const renderOverviewTab = () => (
        <div className="space-y-6">
            <PanelCard
                darkMode={darkMode}
                icon={Key}
                iconColorClass="text-amber-400"
                iconBgClass="bg-amber-500/10"
                title="SSH Key Details"
            >
                <ConfigKeyValueRow label="Algorithm">
                    <span className="uppercase font-mono font-semibold">{sshKey.algorithm}</span>
                </ConfigKeyValueRow>
                <ConfigKeyValueRow label="Key Size" value={keySizeDisplay} mono />
                <ConfigKeyValueRow label="Description" value={sshKey.description} />
            </PanelCard>

            <PanelCard
                darkMode={darkMode}
                icon={Shield}
                iconColorClass="text-emerald-400"
                iconBgClass="bg-emerald-500/10"
                title="Public Key (Deploy Key)"
                subtitle="Add this public key to your Git provider or target host to authorize SSH access."
            >
                <SSHPublicKeyCopy publicKey={sshKey.public_key} darkMode={darkMode} />
            </PanelCard>
        </div>
    );

    return (
        <ConfigServiceView
            darkMode={darkMode}
            item={sshKey}
            entityPath="/ssh_keys"
            icon={Key}
            iconClassName="text-amber-400"
            selectedProject={selectedProject}
            onBack={onBack}
            initialTab={initialTab}
            configurationTitle="SSH Key Configuration"
            metaContent={
                <span className="text-xs font-mono uppercase text-slate-500 dark:text-slate-400">
                    {sshKey.algorithm}{sshKey.algorithm === 'rsa' && sshKey.key_size ? ` (${sshKey.key_size} bits)` : ''}
                </span>
            }
            renderOverviewTab={renderOverviewTab}
            onRefreshData={() => fetchKeys?.()}
        />
    );
};

export default ServiceView;
