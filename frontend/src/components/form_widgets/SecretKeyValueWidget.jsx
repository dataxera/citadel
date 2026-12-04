/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { cn } from '../../utils/cn';
import { Eye, EyeOff, Lock, Plus, Trash2 } from 'lucide-react';

/**
 * SecretKeyValueWidget - Key-Value editor for secret environment variables.
 * Preserves "__REDACTED__" entries unless overwritten or removed.
 */
const SecretKeyValueWidget = React.memo(({ name, value, onChange, darkMode, isImmutable }) => {
    const [items, setItems] = useState(() => {
        if (value && typeof value === 'object' && !Array.isArray(value)) {
            return Object.entries(value).map(([k, v]) => ({
                key: k,
                value: v == null ? '' : String(v),
                revealed: false,
            }));
        }
        return [];
    });

    React.useEffect(() => {
        if (!value || typeof value !== 'object' || Array.isArray(value)) {
            onChange(name, {});
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const inputBg = darkMode
        ? 'bg-slate-950 border-slate-800 text-slate-200'
        : 'bg-slate-100 border-slate-200 text-slate-900';
    const disabledBg = darkMode
        ? 'bg-slate-900 border-slate-800 text-slate-500'
        : 'bg-slate-200 border-slate-300 text-slate-400';

    const syncChanges = (currentItems) => {
        const obj = {};
        currentItems.forEach((item) => {
            const trimmedKey = item.key.trim();
            if (trimmedKey) {
                obj[trimmedKey] = item.value;
            }
        });
        onChange(name, obj);
    };

    const handleItemChange = (index, field, val) => {
        const newItems = items.map((item, idx) =>
            idx === index ? { ...item, [field]: val } : item
        );
        setItems(newItems);
        syncChanges(newItems);
    };

    const toggleReveal = (index) => {
        setItems((prev) =>
            prev.map((item, idx) =>
                idx === index ? { ...item, revealed: !item.revealed } : item
            )
        );
    };

    const addItem = () => {
        setItems([...items, { key: '', value: '', revealed: false }]);
    };

    const removeItem = (index) => {
        const newItems = items.filter((_, i) => i !== index);
        setItems(newItems);
        syncChanges(newItems);
    };

    return (
        <div
            className={cn(
                'p-4 rounded-2xl border space-y-4',
                darkMode ? 'bg-slate-900/50 border-slate-800' : 'bg-slate-50 border-slate-200'
            )}
        >
            <div className="space-y-3">
                {items.map((item, index) => {
                    const isRedacted = item.value === '__REDACTED__';
                    return (
                        <div key={index} className="flex flex-wrap sm:flex-nowrap items-center gap-2">
                            <input
                                type="text"
                                placeholder="SECRET_KEY"
                                value={item.key}
                                onChange={(e) => handleItemChange(index, 'key', e.target.value)}
                                disabled={isImmutable}
                                className={cn(
                                    'flex-1 min-w-[140px] px-3 py-2 border rounded-xl text-xs font-mono focus:outline-none focus:border-blue-500',
                                    isImmutable ? disabledBg : inputBg
                                )}
                            />
                            <div className="flex-1 min-w-[180px] relative flex items-center">
                                <input
                                    type={!isRedacted && item.revealed ? 'text' : 'password'}
                                    placeholder={isRedacted ? 'Encrypted (unchanged)' : 'Secret value'}
                                    value={isRedacted ? '' : item.value}
                                    onChange={(e) => handleItemChange(index, 'value', e.target.value)}
                                    disabled={isImmutable}
                                    className={cn(
                                        'w-full px-3 py-2 pr-9 border rounded-xl text-xs font-mono focus:outline-none focus:border-blue-500',
                                        isImmutable ? disabledBg : inputBg
                                    )}
                                />
                                {isRedacted ? (
                                    <span
                                        title="Stored encrypted on server"
                                        className="absolute right-2.5 text-emerald-500 pointer-events-none"
                                    >
                                        <Lock size={14} />
                                    </span>
                                ) : (
                                    <button
                                        type="button"
                                        onClick={() => toggleReveal(index)}
                                        disabled={isImmutable}
                                        className="absolute right-2.5 text-slate-400 hover:text-slate-200 transition-colors"
                                        title={item.revealed ? 'Hide secret' : 'Show secret'}
                                    >
                                        {item.revealed ? <EyeOff size={14} /> : <Eye size={14} />}
                                    </button>
                                )}
                            </div>
                            {!isImmutable && (
                                <button
                                    type="button"
                                    onClick={() => removeItem(index)}
                                    className="p-2 text-slate-500 hover:text-rose-500 hover:bg-rose-500/10 rounded-xl transition-colors"
                                    title="Remove Secret"
                                >
                                    <Trash2 size={16} />
                                </button>
                            )}
                        </div>
                    );
                })}
                {items.length === 0 && (
                    <p className="text-xs text-slate-500 italic text-center py-2">
                        No secret environment variables configured.
                    </p>
                )}
            </div>
            {!isImmutable && (
                <button
                    type="button"
                    onClick={addItem}
                    className="flex items-center gap-1.5 text-xs font-bold text-blue-500 hover:text-blue-400 transition-colors"
                >
                    <Plus size={14} />
                    <span>ADD SECRET</span>
                </button>
            )}
        </div>
    );
});

export default SecretKeyValueWidget;
