// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useState } from 'react';
import { Radio } from 'lucide-react';
import apiClient from '../services/api';
import { cn } from '../utils/cn';

/**
 * Renders an optional Project selector (for in-cluster citadel-probe routing)
 * alongside the Test Connection button. Falls back to direct backend execution
 * when no project is selected.
 */
const ProbeTestControls = ({
    darkMode,
    selectedProject,
    testingConnection,
    onTest,
    formData,
}) => {
    const [projects, setProjects] = useState([]);
    const [probeProjectId, setProbeProjectId] = useState(
        selectedProject?.id ? String(selectedProject.id) : '',
    );

    useEffect(() => {
        let active = true;
        apiClient
            .get('/projects', { params: { page_size: 100 } })
            .then((res) => {
                if (active) {
                    setProjects(res.data?.data || []);
                }
            })
            .catch(() => {
                // Non-fatal: selector stays on Direct fallback
            });
        return () => {
            active = false;
        };
    }, []);

    return (
        <div className="dxc-probe-test-controls flex flex-wrap items-center gap-3">
            <select
                aria-label="Test Connection Target Project"
                value={probeProjectId}
                onChange={(e) => setProbeProjectId(e.target.value)}
                disabled={testingConnection}
                className={cn(
                    'dxc-probe-project-select px-3 py-3.5 rounded-xl border text-sm font-medium outline-none transition-colors',
                    darkMode
                        ? 'bg-slate-900 border-slate-700 text-slate-200'
                        : 'bg-white border-slate-200 text-slate-800',
                )}
            >
                <option value="">Direct (Citadel Backend)</option>
                {projects.map((proj) => (
                    <option key={proj.id} value={String(proj.id)}>
                        In-Cluster: {proj.title || proj.name}
                    </option>
                ))}
            </select>
            <button
                type="button"
                onClick={() =>
                    onTest(formData, probeProjectId ? Number(probeProjectId) : null)
                }
                disabled={testingConnection}
                className="dxc-test-connection-btn dxc-btn-secondary px-6 py-4"
            >
                {testingConnection ? (
                    <Radio className="animate-pulse" size={18} />
                ) : (
                    <Radio size={18} />
                )}
                TEST CONNECTION
            </button>
        </div>
    );
};

export default ProbeTestControls;
