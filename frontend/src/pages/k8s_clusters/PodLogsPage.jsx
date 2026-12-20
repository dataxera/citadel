// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
    ArrowLeft,
    Clock,
    Download,
    Pause,
    Play,
    ScrollText,
    Search,
    Trash2,
} from 'lucide-react';
import { cn } from '../../utils/cn';

const API_BASE = import.meta.env.VITE_API_URL || '/api/v1';
const TAIL_OPTIONS = [100, 500, 1000, 5000];

/**
 * Dedicated container log streaming page using authenticated fetch() + ReadableStream.
 */
const PodLogsPage = () => {
    const { id: clusterId, namespace = '', podName = '' } = useParams();
    const [searchParams] = useSearchParams();
    const navigate = useNavigate();
    const location = useLocation();

    const container = searchParams.get('container') || '';
    const backTarget = location.state?.from || `/k8s-clusters/${clusterId}?tab=pods`;

    const [tailLines, setTailLines] = useState(500);
    const [follow, setFollow] = useState(true);
    const [timestamps, setTimestamps] = useState(false);
    const [searchQuery, setSearchQuery] = useState('');
    const [logText, setLogText] = useState('');
    const [streamState, setStreamState] = useState('connecting');
    const [errorMessage, setErrorMessage] = useState('');

    const logBoxRef = useRef(null);
    const readerRef = useRef(null);
    const shouldAutoScrollRef = useRef(true);
    const hasInitialScrollRef = useRef(false);

    useEffect(() => {
        if (!clusterId || !namespace || !podName) {
            setStreamState('error');
            setErrorMessage('Missing cluster, namespace, or pod parameter.');
            return undefined;
        }

        const controller = new AbortController();
        const params = new URLSearchParams({
            tail_lines: String(tailLines),
            follow: follow ? 'true' : 'false',
            timestamps: timestamps ? 'true' : 'false',
        });
        if (container) {
            params.set('container', container);
        }

        const url = `${API_BASE}/k8s_clusters/${clusterId}/_pods/${encodeURIComponent(namespace)}/${encodeURIComponent(podName)}/_logs?${params.toString()}`;
        const token = localStorage.getItem('citadel-token');
        const headers = token ? { Authorization: `Bearer ${token}` } : {};

        const run = async () => {
            shouldAutoScrollRef.current = true;
            hasInitialScrollRef.current = false;
            setStreamState('connecting');
            setErrorMessage('');
            setLogText('');
            try {
                const response = await fetch(url, {
                    headers,
                    signal: controller.signal,
                });
                if (!response.ok) {
                    let detail = response.statusText || 'Failed to stream logs';
                    try {
                        const data = await response.json();
                        if (data?.detail) detail = data.detail;
                    } catch {
                        // Response body may not be JSON.
                    }
                    throw new Error(detail);
                }

                setStreamState('streaming');
                if (!response.body) {
                    const text = await response.text();
                    setLogText(text);
                    setStreamState('ended');
                    return;
                }

                const reader = response.body.getReader();
                readerRef.current = reader;
                const decoder = new TextDecoder('utf-8');
                while (true) {
                    const { value, done } = await reader.read();
                    if (done) break;
                    if (value) {
                        const chunk = decoder.decode(value, { stream: true });
                        setLogText((prev) => prev + chunk);
                    }
                }
                const remainder = decoder.decode();
                if (remainder) {
                    setLogText((prev) => prev + remainder);
                }
                setStreamState('ended');
            } catch (err) {
                if (err.name === 'AbortError') return;
                setStreamState('error');
                setErrorMessage(err.message || 'Failed to stream logs');
            } finally {
                readerRef.current = null;
            }
        };

        run();

        return () => {
            controller.abort();
            const activeReader = readerRef.current;
            readerRef.current = null;
            if (activeReader) {
                activeReader.cancel().catch(() => {});
            }
        };
    }, [clusterId, namespace, podName, container, tailLines, follow, timestamps]);

    const filteredLogText = useMemo(() => {
        const query = searchQuery.trim().toLowerCase();
        if (!query) return logText;
        return logText
            .split('\n')
            .filter((line) => line.toLowerCase().includes(query))
            .join('\n');
    }, [logText, searchQuery]);

    useLayoutEffect(() => {
        const el = logBoxRef.current;
        if (!el || !filteredLogText) return;
        if (!hasInitialScrollRef.current || shouldAutoScrollRef.current) {
            el.scrollTop = el.scrollHeight;
            hasInitialScrollRef.current = true;
            shouldAutoScrollRef.current = true;
        }
    }, [filteredLogText]);

    const handleScroll = () => {
        const el = logBoxRef.current;
        if (!el) return;
        const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
        shouldAutoScrollRef.current = distanceFromBottom <= 8;
    };

    const handleDownload = () => {
        const blob = new Blob([filteredLogText], { type: 'text/plain;charset=utf-8' });
        const objectUrl = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = objectUrl;
        link.download = `${namespace}-${podName}${container ? `-${container}` : ''}.log`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(objectUrl);
    };

    const badgeClass =
        streamState === 'streaming'
            ? 'dxc-badge-success'
            : streamState === 'connecting'
              ? 'dxc-badge-warning'
              : streamState === 'error'
                ? 'dxc-badge-danger'
                : 'dxc-badge-neutral';

    return (
        <div className="dxc-pod-logs-page flex flex-col h-[calc(100vh-8rem)] min-h-[480px] space-y-3 animate-in fade-in duration-300">
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
                <div className="flex items-center gap-3 min-w-0">
                    <button
                        id="pod-logs-back-btn"
                        type="button"
                        onClick={() => navigate(backTarget)}
                        className="dxc-btn-secondary h-9 px-3 text-xs inline-flex items-center gap-1.5 shrink-0"
                    >
                        <ArrowLeft size={14} />
                        <span>Back</span>
                    </button>
                    <div className="flex items-center gap-2 min-w-0">
                        <ScrollText size={16} className="text-blue-500 shrink-0" />
                        <h1 className="text-sm font-bold text-slate-900 dark:text-white truncate font-mono">
                            {namespace}/{podName}
                        </h1>
                        {container && (
                            <span className="px-2 py-0.5 rounded-md text-[11px] font-mono bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 shrink-0">
                                {container}
                            </span>
                        )}
                        <span className={cn(badgeClass, 'uppercase shrink-0')}>
                            {streamState}
                        </span>
                    </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                    <div className="relative">
                        <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
                        <input
                            id="pod-logs-search-input"
                            type="text"
                            value={searchQuery}
                            onChange={(e) => setSearchQuery(e.target.value)}
                            placeholder="Filter logs..."
                            className="h-9 pl-8 pr-3 w-44 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                        />
                    </div>
                    <select
                        id="pod-logs-tail-select"
                        aria-label="Tail lines"
                        value={tailLines}
                        onChange={(e) => setTailLines(Number(e.target.value))}
                        className="h-9 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2.5 text-xs font-mono text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                    >
                        {TAIL_OPTIONS.map((n) => (
                            <option key={n} value={n}>
                                Tail {n}
                            </option>
                        ))}
                    </select>
                    <button
                        id="pod-logs-follow-btn"
                        type="button"
                        onClick={() => setFollow((v) => !v)}
                        className={cn(
                            'dxc-btn-secondary h-9 px-3 text-xs inline-flex items-center gap-1.5',
                            follow && 'border-blue-500/50 text-blue-600 dark:text-blue-400',
                        )}
                    >
                        {follow ? <Pause size={13} /> : <Play size={13} />}
                        <span>{follow ? 'Pause' : 'Follow'}</span>
                    </button>
                    <button
                        id="pod-logs-timestamps-btn"
                        type="button"
                        onClick={() => setTimestamps((v) => !v)}
                        className={cn(
                            'dxc-btn-secondary h-9 px-3 text-xs inline-flex items-center gap-1.5',
                            timestamps && 'border-blue-500/50 text-blue-600 dark:text-blue-400',
                        )}
                    >
                        <Clock size={13} />
                        <span>Timestamps</span>
                    </button>
                    <button
                        id="pod-logs-download-btn"
                        type="button"
                        onClick={handleDownload}
                        disabled={!filteredLogText}
                        className="dxc-btn-secondary h-9 px-3 text-xs inline-flex items-center gap-1.5 disabled:opacity-50"
                    >
                        <Download size={13} />
                        <span>Download</span>
                    </button>
                    <button
                        id="pod-logs-clear-btn"
                        type="button"
                        onClick={() => setLogText('')}
                        className="dxc-btn-secondary h-9 px-3 text-xs inline-flex items-center gap-1.5"
                    >
                        <Trash2 size={13} />
                        <span>Clear</span>
                    </button>
                </div>
            </div>

            {errorMessage && (
                <div className="p-3 rounded-xl border border-red-500/30 bg-red-500/10 text-red-500 text-xs">
                    {errorMessage}
                </div>
            )}

            <pre
                ref={logBoxRef}
                onScroll={handleScroll}
                className="flex-1 min-h-0 rounded-2xl border border-slate-800 bg-[#0f172a] text-slate-200 p-4 overflow-auto font-mono text-xs leading-5 whitespace-pre-wrap break-words"
            >
                {filteredLogText || (streamState === 'connecting' ? 'Connecting to log stream...' : 'No logs received.')}
            </pre>
        </div>
    );
};

export default PodLogsPage;
