/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { cn } from '../../utils/cn';

const INLINE_TOKEN_RE = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\(https?:\/\/[^\s)]+\))/g;

function renderInline(text, keyPrefix, darkMode) {
    const parts = text.split(INLINE_TOKEN_RE);
    return parts.map((part, idx) => {
        const key = `${keyPrefix}-${idx}`;
        if (!part) return null;

        if (part.startsWith('`') && part.endsWith('`') && part.length >= 2) {
            return (
                <code
                    key={key}
                    className={cn(
                        'px-1.5 py-0.5 rounded font-mono text-xs',
                        darkMode ? 'bg-slate-800 text-sky-300' : 'bg-slate-100 text-sky-700'
                    )}
                >
                    {part.slice(1, -1)}
                </code>
            );
        }

        if (part.startsWith('**') && part.endsWith('**') && part.length >= 4) {
            return (
                <strong
                    key={key}
                    className={darkMode ? 'font-semibold text-slate-100' : 'font-semibold text-slate-900'}
                >
                    {part.slice(2, -2)}
                </strong>
            );
        }

        const linkMatch = part.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
        if (linkMatch) {
            return (
                <a
                    key={key}
                    href={linkMatch[2]}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-blue-400 hover:underline"
                >
                    {linkMatch[1]}
                </a>
            );
        }

        return <React.Fragment key={key}>{part}</React.Fragment>;
    });
}

function parseBlocks(markdown) {
    const lines = (markdown || '').replace(/\r\n/g, '\n').split('\n');
    const blocks = [];
    let i = 0;

    while (i < lines.length) {
        const line = lines[i];

        if (!line.trim()) {
            i += 1;
            continue;
        }

        if (line.trim().startsWith('```')) {
            const codeLines = [];
            i += 1;
            while (i < lines.length && !lines[i].trim().startsWith('```')) {
                codeLines.push(lines[i]);
                i += 1;
            }
            if (i < lines.length) i += 1;
            blocks.push({ type: 'code', content: codeLines.join('\n') });
            continue;
        }

        const headingMatch = line.match(/^(#{2,4})\s+(.+)$/);
        if (headingMatch) {
            blocks.push({
                type: 'heading',
                level: headingMatch[1].length,
                content: headingMatch[2].trim(),
            });
            i += 1;
            continue;
        }

        if (/^\s*[-*]\s+/.test(line)) {
            const items = [];
            while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
                const indent = lines[i].match(/^(\s*)/)[1].length;
                items.push({
                    nested: indent >= 2,
                    content: lines[i].replace(/^\s*[-*]\s+/, ''),
                });
                i += 1;
            }
            blocks.push({ type: 'ul', items });
            continue;
        }

        if (/^\s*\d+\.\s+/.test(line)) {
            const items = [];
            while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
                items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
                i += 1;
            }
            blocks.push({ type: 'ol', items });
            continue;
        }

        const paraLines = [];
        while (
            i < lines.length &&
            lines[i].trim() &&
            !lines[i].trim().startsWith('```') &&
            !/^(#{2,4})\s+/.test(lines[i]) &&
            !/^\s*[-*]\s+/.test(lines[i]) &&
            !/^\s*\d+\.\s+/.test(lines[i])
        ) {
            paraLines.push(lines[i].trim());
            i += 1;
        }
        if (paraLines.length > 0) {
            blocks.push({ type: 'paragraph', content: paraLines.join(' ') });
        }
    }

    return blocks;
}

const ChangelogContent = ({ markdown, darkMode = true }) => {
    const blocks = parseBlocks(markdown);
    if (blocks.length === 0) return null;

    return (
        <div
            className={cn(
                'space-y-3 text-xs leading-relaxed',
                darkMode ? 'text-slate-300' : 'text-slate-700'
            )}
        >
            {blocks.map((block, idx) => {
                if (block.type === 'heading') {
                    const cls =
                        block.level === 2
                            ? 'text-sm font-bold pt-2'
                            : 'text-xs font-bold uppercase tracking-wider pt-2';
                    return (
                        <h4
                            key={`h-${idx}`}
                            className={cn(
                                cls,
                                darkMode ? 'text-slate-100' : 'text-slate-900'
                            )}
                        >
                            {renderInline(block.content, `h-${idx}`, darkMode)}
                        </h4>
                    );
                }

                if (block.type === 'code') {
                    return (
                        <pre
                            key={`c-${idx}`}
                            className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-slate-300 overflow-x-auto"
                        >
                            <code>{block.content}</code>
                        </pre>
                    );
                }

                if (block.type === 'ul') {
                    return (
                        <ul key={`ul-${idx}`} className="space-y-1.5 list-disc pl-5">
                            {block.items.map((item, itemIdx) => (
                                <li
                                    key={`li-${idx}-${itemIdx}`}
                                    className={item.nested ? 'ml-4 list-[circle]' : undefined}
                                >
                                    {renderInline(item.content, `li-${idx}-${itemIdx}`, darkMode)}
                                </li>
                            ))}
                        </ul>
                    );
                }

                if (block.type === 'ol') {
                    return (
                        <ol key={`ol-${idx}`} className="space-y-1.5 list-decimal pl-5">
                            {block.items.map((item, itemIdx) => (
                                <li key={`oli-${idx}-${itemIdx}`}>
                                    {renderInline(item, `oli-${idx}-${itemIdx}`, darkMode)}
                                </li>
                            ))}
                        </ol>
                    );
                }

                return (
                    <p key={`p-${idx}`}>
                        {renderInline(block.content, `p-${idx}`, darkMode)}
                    </p>
                );
            })}
        </div>
    );
};

export default ChangelogContent;
