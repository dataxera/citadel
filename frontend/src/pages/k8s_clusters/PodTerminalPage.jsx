// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, RefreshCw, Terminal as TerminalIcon } from 'lucide-react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import apiClient from '../../services/api';
import { cn } from '../../utils/cn';

const API_BASE = import.meta.env.VITE_API_URL || '/api/v1';

const buildExecWebSocketUrl = (clusterId, namespace, podName, ticket) => {
    const encodedNs = encodeURIComponent(namespace);
    const encodedPod = encodeURIComponent(podName);
    const encodedTicket = encodeURIComponent(ticket);
    const relativePath = `${API_BASE}/k8s_clusters/${clusterId}/_pods/${encodedNs}/${encodedPod}/_exec?ticket=${encodedTicket}`;

    if (relativePath.startsWith('http://') || relativePath.startsWith('https://')) {
        return relativePath.replace(/^http/, 'ws');
    }
    const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${wsProtocol}//${window.location.host}${relativePath}`;
};

const STATUS_BADGE_CLASSES = {
    connecting: 'dxc-badge-warning',
    connected: 'dxc-badge-success',
    disconnected: 'dxc-badge-neutral',
    error: 'dxc-badge-danger',
};

/**
 * Dedicated interactive container terminal page powered by xterm.js and a
 * ticket-authenticated WebSocket bridged to Kubernetes pod exec.
 */
const PodTerminalPage = () => {
    const { id: clusterId, namespace = '', podName = '' } = useParams();
    const [searchParams] = useSearchParams();
    const navigate = useNavigate();
    const location = useLocation();

    const container = searchParams.get('container') || '';
    const shell = searchParams.get('shell') || 'auto';
    const backTarget = location.state?.from || `/k8s-clusters/${clusterId}?tab=pods`;

    const containerRef = useRef(null);
    const termRef = useRef(null);
    const fitRef = useRef(null);
    const wsRef = useRef(null);

    const [status, setStatus] = useState('connecting');
    const [statusMessage, setStatusMessage] = useState('');
    const [reconnectSeq, setReconnectSeq] = useState(0);

    const sendResize = useCallback(() => {
        const ws = wsRef.current;
        const term = termRef.current;
        if (!ws || ws.readyState !== WebSocket.OPEN || !term) return;
        ws.send(
            JSON.stringify({
                type: 'resize',
                cols: term.cols,
                rows: term.rows,
            }),
        );
    }, []);

    const disconnectSocket = useCallback(() => {
        const ws = wsRef.current;
        if (!ws) return;
        wsRef.current = null;
        ws.onopen = null;
        ws.onmessage = null;
        ws.onerror = null;
        ws.onclose = null;
        try {
            if (ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({ type: 'close' }));
            }
        } catch {
            // Ignore errors while signaling disconnect.
        }
        try {
            if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
                ws.close(1000, 'Client left page');
            }
        } catch {
            // Ignore close errors.
        }
    }, []);

    useEffect(() => {
        const handlePageExit = () => disconnectSocket();
        window.addEventListener('beforeunload', handlePageExit);
        window.addEventListener('pagehide', handlePageExit);
        return () => {
            window.removeEventListener('beforeunload', handlePageExit);
            window.removeEventListener('pagehide', handlePageExit);
        };
    }, [disconnectSocket]);

    useEffect(() => {
        if (!containerRef.current || !clusterId || !namespace || !podName || !container) {
            setStatus('error');
            setStatusMessage('Missing cluster, namespace, pod, or container parameter.');
            return undefined;
        }

        let cancelled = false;
        const term = new Terminal({
            cursorBlink: true,
            fontSize: 13,
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
            theme: {
                background: '#0f172a',
                foreground: '#e2e8f0',
                cursor: '#60a5fa',
            },
        });
        const fitAddon = new FitAddon();
        term.loadAddon(fitAddon);
        term.open(containerRef.current);
        fitAddon.fit();

        termRef.current = term;
        fitRef.current = fitAddon;

        const dataDisposable = term.onData((data) => {
            const ws = wsRef.current;
            if (ws && ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({ type: 'input', data }));
            }
        });

        const resizeObserver = new ResizeObserver(() => {
            try {
                fitAddon.fit();
                sendResize();
            } catch {
                // Ignore transient layout sizing errors during unmount.
            }
        });
        resizeObserver.observe(containerRef.current);

        const connect = async () => {
            setStatus('connecting');
            setStatusMessage('');
            term.writeln(`Connecting to ${namespace}/${podName} (${container})...`);
            try {
                const ticketResp = await apiClient.post(
                    `/k8s_clusters/${clusterId}/_pods/${encodeURIComponent(namespace)}/${encodeURIComponent(podName)}/_exec-ticket`,
                    { container, shell },
                );
                if (cancelled) return;
                const ticket = ticketResp.data?.ticket;
                if (!ticket) {
                    throw new Error('Backend did not return an exec ticket.');
                }

                const wsUrl = buildExecWebSocketUrl(clusterId, namespace, podName, ticket);
                const ws = new WebSocket(wsUrl);
                wsRef.current = ws;

                ws.onopen = () => {
                    if (cancelled) return;
                    setStatus('connected');
                    term.clear();
                    fitAddon.fit();
                    sendResize();
                    term.focus();
                };

                ws.onmessage = (event) => {
                    if (cancelled) return;
                    try {
                        const msg = JSON.parse(event.data);
                        if (msg.type === 'output' && typeof msg.data === 'string') {
                            term.write(msg.data);
                        } else if (msg.type === 'exit') {
                            setStatus('disconnected');
                            setStatusMessage(msg.message || 'Session closed');
                            term.writeln(`\r\n[${msg.message || 'Session closed'}]`);
                        } else if (msg.type === 'error') {
                            setStatus('error');
                            setStatusMessage(msg.message || 'Terminal error');
                            term.writeln(`\r\n[Error: ${msg.message || 'Terminal error'}]`);
                        }
                    } catch {
                        term.write(event.data);
                    }
                };

                ws.onerror = () => {
                    if (cancelled) return;
                    setStatus('error');
                    setStatusMessage('WebSocket connection error.');
                };

                ws.onclose = (event) => {
                    if (cancelled) return;
                    if (event.code === 4401) {
                        setStatus('error');
                        setStatusMessage('Session ticket rejected or expired.');
                    } else {
                        setStatus((prev) => (prev === 'error' ? prev : 'disconnected'));
                    }
                };
            } catch (err) {
                if (cancelled) return;
                const detail = err.response?.data?.detail || err.message || 'Failed to start terminal session';
                setStatus('error');
                setStatusMessage(detail);
                term.writeln(`\r\n[Error: ${detail}]`);
            }
        };

        connect();

        return () => {
            cancelled = true;
            resizeObserver.disconnect();
            dataDisposable.dispose();
            disconnectSocket();
            term.dispose();
            termRef.current = null;
            fitRef.current = null;
        };
    }, [clusterId, namespace, podName, container, shell, reconnectSeq, sendResize, disconnectSocket]);

    return (
        <div className="dxc-pod-terminal-page flex flex-col h-[calc(100vh-8rem)] min-h-[480px] space-y-3 animate-in fade-in duration-300">
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
                <div className="flex items-center gap-3 min-w-0">
                    <button
                        id="pod-terminal-back-btn"
                        type="button"
                        onClick={() => navigate(backTarget)}
                        className="dxc-btn-secondary h-9 px-3 text-xs inline-flex items-center gap-1.5 shrink-0"
                    >
                        <ArrowLeft size={14} />
                        <span>Back</span>
                    </button>
                    <div className="min-w-0">
                        <div className="flex items-center gap-2">
                            <TerminalIcon size={16} className="text-blue-500 shrink-0" />
                            <h1 className="text-sm font-bold text-slate-900 dark:text-white truncate font-mono">
                                {namespace}/{podName}
                            </h1>
                            <span className="px-2 py-0.5 rounded-md text-[11px] font-mono bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 shrink-0">
                                {container || '—'}
                            </span>
                        </div>
                        {statusMessage && (
                            <p className="text-xs text-slate-500 dark:text-slate-400 truncate mt-0.5">
                                {statusMessage}
                            </p>
                        )}
                    </div>
                </div>
                <div className="flex items-center gap-2">
                    <span className={cn(STATUS_BADGE_CLASSES[status] || 'dxc-badge-neutral', 'uppercase')}>
                        {status}
                    </span>
                    <button
                        id="pod-terminal-reconnect-btn"
                        type="button"
                        onClick={() => setReconnectSeq((n) => n + 1)}
                        className="dxc-btn-secondary h-9 px-3 text-xs inline-flex items-center gap-1.5"
                    >
                        <RefreshCw size={13} />
                        <span>Reconnect</span>
                    </button>
                </div>
            </div>

            <div className="flex-1 min-h-0 rounded-2xl border border-slate-800 bg-[#0f172a] overflow-hidden p-2">
                <div ref={containerRef} className="w-full h-full" />
            </div>
        </div>
    );
};

export default PodTerminalPage;
