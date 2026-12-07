// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useMemo, useState } from 'react';
import Select from 'react-select';
import { Radio } from 'lucide-react';
import apiClient from '../services/api';
import { cn } from '../utils/cn';
import { getSelectStyles } from './form_widgets/widgetStyles';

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

    const options = useMemo(
        () => [
            { value: '', label: 'Direct (Citadel Backend)' },
            ...projects.map((proj) => ({
                value: String(proj.id),
                label: `In-Cluster: ${proj.title || proj.name}`,
            })),
        ],
        [projects],
    );

    const selectedOption =
        options.find((opt) => opt.value === probeProjectId) || options[0];

    const selectStyles = useMemo(() => {
        const baseStyles = getSelectStyles(darkMode, false);
        return {
            ...baseStyles,
            control: (base, state) => ({
                ...baseStyles.control(base, state),
                border: 'none',
                borderRadius: 0,
                boxShadow: 'none',
                background: 'transparent',
                minHeight: '42px',
                '&:hover': {
                    borderColor: 'transparent',
                },
            }),
            menu: (base) => ({
                ...baseStyles.menu(base),
                borderRadius: '0.75rem',
                marginTop: '6px',
                marginBottom: '6px',
            }),
            menuPortal: (base) => ({
                ...base,
                zIndex: 9999,
            }),
        };
    }, [darkMode]);

    return (
        <div
            className={cn(
                'dxc-probe-test-controls w-full flex flex-col sm:flex-row items-stretch rounded-xl border transition-colors',
                darkMode
                    ? 'bg-slate-950 border-slate-800 text-slate-200'
                    : 'bg-slate-100 border-slate-200 text-slate-900',
            )}
        >
            <div className="flex-1 min-w-0 flex items-center">
                <span
                    className={cn(
                        'pl-3.5 pr-1 text-xs font-semibold uppercase tracking-wider whitespace-nowrap select-none',
                        darkMode ? 'text-slate-400' : 'text-slate-500',
                    )}
                >
                    Test via
                </span>
                <div className="flex-1 min-w-0">
                    <Select
                        aria-label="Test Connection Target Project"
                        value={selectedOption}
                        options={options}
                        onChange={(selected) =>
                            setProbeProjectId(selected ? selected.value : '')
                        }
                        isDisabled={testingConnection}
                        isSearchable={false}
                        isClearable={false}
                        menuPlacement="top"
                        menuPortalTarget={typeof document !== 'undefined' ? document.body : undefined}
                        styles={selectStyles}
                        className="dxc-probe-project-select"
                        classNamePrefix="react-select"
                    />
                </div>
            </div>
            <button
                type="button"
                onClick={() =>
                    onTest(formData, probeProjectId ? Number(probeProjectId) : null)
                }
                disabled={testingConnection}
                className={cn(
                    'dxc-test-connection-btn shrink-0 px-5 py-2.5 border-t sm:border-t-0 sm:border-l rounded-b-xl sm:rounded-b-none sm:rounded-r-xl flex items-center justify-center gap-2 text-sm font-semibold transition-colors disabled:opacity-50',
                    darkMode
                        ? 'border-slate-800 bg-slate-900/70 hover:bg-slate-800 text-slate-200'
                        : 'border-slate-200 bg-white/80 hover:bg-white text-slate-700',
                )}
            >
                {testingConnection ? (
                    <Radio className="animate-pulse" size={16} />
                ) : (
                    <Radio size={16} />
                )}
                TEST CONNECTION
            </button>
        </div>
    );
};

export default ProbeTestControls;
