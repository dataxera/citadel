/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React, { useState } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { cn } from '../../utils/cn';

/**
 * TextAreaWidget - Multi-line text input
 */
const TextAreaWidget = React.memo(({ 
    name, 
    label, 
    widget, 
    value, 
    onChange, 
    isImmutable, 
    disabledBg, 
    inputBg, 
    hasError 
}) => {
    const isSecretTextArea = name.includes('kubeconfig');
    const [revealed, setRevealed] = useState(!isSecretTextArea);
    const rows = name.includes('description') ? 3 : 5;
    const isObjectValue = value !== null && typeof value === 'object';
    const displayValue = isObjectValue ? JSON.stringify(value, null, 2) : (value ?? '');
    const isCodeLike = isObjectValue || isSecretTextArea || name.includes('config') || name.includes('json') || name.includes('yaml');

    return (
        <div className="relative">
            {isSecretTextArea && (
                <button
                    type="button"
                    onClick={() => setRevealed((prev) => !prev)}
                    className="absolute right-3 top-2.5 z-10 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold bg-slate-200/80 hover:bg-slate-300/80 text-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700 dark:text-slate-300 transition-colors"
                    title={revealed ? 'Hide value' : 'Reveal value'}
                >
                    {revealed ? <EyeOff size={13} /> : <Eye size={13} />}
                    {revealed ? 'Hide' : 'Reveal'}
                </button>
            )}
            <textarea
                value={displayValue}
                disabled={isImmutable}
                readOnly={isSecretTextArea && !revealed}
                onChange={(e) => onChange(name, e.target.value)}
                placeholder={widget.placeholder || `Enter ${label.toLowerCase()}...`}
                rows={rows}
                className={cn(
                    "w-full px-3.5 py-2.5 rounded-xl border text-sm outline-none focus:ring-2 focus:ring-blue-500/20 transition-all",
                    isCodeLike && "font-mono text-xs",
                    isSecretTextArea && !revealed && "blur-sm select-none",
                    isImmutable ? disabledBg : inputBg,
                    isImmutable && "cursor-not-allowed opacity-80",
                    hasError && "border-rose-500 ring-1 ring-rose-500/50"
                )}
            />
        </div>
    );
});

TextAreaWidget.displayName = 'TextAreaWidget';

export default TextAreaWidget;
