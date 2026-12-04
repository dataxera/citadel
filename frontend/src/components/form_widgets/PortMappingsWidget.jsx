/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { cn } from '../../utils/cn';
import { Plus, Trash2 } from 'lucide-react';

/**
 * PortMappingsWidget - Editor for LoadBalancer port forwarding rules.
 */
const PortMappingsWidget = React.memo(({ name, value, onChange, darkMode, isImmutable }) => {
    const [rows, setRows] = useState(() => {
        if (Array.isArray(value)) {
            return value.map((item) => ({
                name: item?.name || '',
                port: item?.port ?? '',
                target_port: item?.target_port ?? '',
                protocol: item?.protocol || 'TCP',
            }));
        }
        return [];
    });

    React.useEffect(() => {
        if (!Array.isArray(value)) {
            onChange(name, []);
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const inputBg = darkMode
        ? 'bg-slate-950 border-slate-800 text-slate-200'
        : 'bg-slate-100 border-slate-200 text-slate-900';
    const disabledBg = darkMode
        ? 'bg-slate-900 border-slate-800 text-slate-500'
        : 'bg-slate-200 border-slate-300 text-slate-400';

    const syncChanges = (currentRows) => {
        const cleaned = currentRows
            .filter((r) => r.port !== '' && !Number.isNaN(Number(r.port)))
            .map((r) => {
                const portNum = parseInt(r.port, 10);
                const targetNum =
                    r.target_port !== '' && !Number.isNaN(Number(r.target_port))
                        ? parseInt(r.target_port, 10)
                        : portNum;
                const entry = {
                    port: portNum,
                    target_port: targetNum,
                    protocol: r.protocol || 'TCP',
                };
                if (r.name && r.name.trim()) {
                    entry.name = r.name.trim();
                }
                return entry;
            });
        onChange(name, cleaned);
    };

    const handleRowChange = (index, field, val) => {
        const next = rows.map((row, idx) =>
            idx === index ? { ...row, [field]: val } : row
        );
        setRows(next);
        syncChanges(next);
    };

    const addRow = () => {
        const next = [...rows, { name: '', port: 8080, target_port: 8080, protocol: 'TCP' }];
        setRows(next);
        syncChanges(next);
    };

    const removeRow = (index) => {
        const next = rows.filter((_, i) => i !== index);
        setRows(next);
        syncChanges(next);
    };

    return (
        <div
            className={cn(
                'p-4 rounded-2xl border space-y-3',
                darkMode ? 'bg-slate-900/50 border-slate-800' : 'bg-slate-50 border-slate-200'
            )}
        >
            {rows.length > 0 && (
                <div className="grid grid-cols-12 gap-2 text-[10px] font-bold uppercase tracking-wider text-slate-500 px-1">
                    <span className="col-span-3">Name (Opt)</span>
                    <span className="col-span-3">LB Port</span>
                    <span className="col-span-3">Target Port</span>
                    <span className="col-span-2">Protocol</span>
                    <span className="col-span-1" />
                </div>
            )}
            <div className="space-y-2">
                {rows.map((row, index) => (
                    <div key={index} className="grid grid-cols-12 gap-2 items-center">
                        <input
                            type="text"
                            placeholder="http"
                            value={row.name}
                            onChange={(e) => handleRowChange(index, 'name', e.target.value)}
                            disabled={isImmutable}
                            className={cn(
                                'col-span-3 px-3 py-2 border rounded-xl text-xs font-mono focus:outline-none focus:border-blue-500',
                                isImmutable ? disabledBg : inputBg
                            )}
                        />
                        <input
                            type="number"
                            min={1}
                            max={65535}
                            placeholder="8080"
                            value={row.port}
                            onChange={(e) => handleRowChange(index, 'port', e.target.value)}
                            disabled={isImmutable}
                            className={cn(
                                'col-span-3 px-3 py-2 border rounded-xl text-xs font-mono focus:outline-none focus:border-blue-500',
                                isImmutable ? disabledBg : inputBg
                            )}
                        />
                        <input
                            type="number"
                            min={1}
                            max={65535}
                            placeholder="8080"
                            value={row.target_port}
                            onChange={(e) => handleRowChange(index, 'target_port', e.target.value)}
                            disabled={isImmutable}
                            className={cn(
                                'col-span-3 px-3 py-2 border rounded-xl text-xs font-mono focus:outline-none focus:border-blue-500',
                                isImmutable ? disabledBg : inputBg
                            )}
                        />
                        <select
                            value={row.protocol}
                            onChange={(e) => handleRowChange(index, 'protocol', e.target.value)}
                            disabled={isImmutable}
                            className={cn(
                                'col-span-2 px-2 py-2 border rounded-xl text-xs font-bold focus:outline-none focus:border-blue-500',
                                isImmutable ? disabledBg : inputBg
                            )}
                        >
                            <option value="TCP">TCP</option>
                            <option value="UDP">UDP</option>
                        </select>
                        <div className="col-span-1 flex justify-end">
                            {!isImmutable && (
                                <button
                                    type="button"
                                    onClick={() => removeRow(index)}
                                    className="p-2 text-slate-500 hover:text-rose-500 hover:bg-rose-500/10 rounded-xl transition-colors"
                                    title="Remove Port"
                                >
                                    <Trash2 size={16} />
                                </button>
                            )}
                        </div>
                    </div>
                ))}
                {rows.length === 0 && (
                    <p className="text-xs text-slate-500 italic text-center py-2">
                        No LoadBalancer ports configured. Add at least one port when LoadBalancer is enabled.
                    </p>
                )}
            </div>
            {!isImmutable && (
                <button
                    type="button"
                    onClick={addRow}
                    className="flex items-center gap-1.5 text-xs font-bold text-blue-500 hover:text-blue-400 transition-colors"
                >
                    <Plus size={14} />
                    <span>ADD PORT MAPPING</span>
                </button>
            )}
        </div>
    );
});

export default PortMappingsWidget;
