// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import PodLogsPage from '../PodLogsPage';

describe('PodLogsPage auto-scroll behavior', () => {
    const encoder = new TextEncoder();
    let streamController;

    beforeEach(() => {
        streamController = null;
        globalThis.fetch = vi.fn().mockImplementation(() => {
            const stream = new ReadableStream({
                start(controller) {
                    streamController = controller;
                },
            });
            return Promise.resolve({
                ok: true,
                body: stream,
            });
        });
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    const renderPage = () =>
        render(
            <MemoryRouter initialEntries={['/k8s-clusters/1/pods/apps/web-0/logs?container=app']}>
                <Routes>
                    <Route
                        path="/k8s-clusters/:id/pods/:namespace/:podName/logs"
                        element={<PodLogsPage />}
                    />
                </Routes>
            </MemoryRouter>,
        );

    it('scrolls to bottom on initial load, stops when user scrolls up, and resumes at bottom', async () => {
        renderPage();
        await waitFor(() => expect(streamController).not.toBeNull());

        const logBox = screen.getByText(/Connecting to log stream|No logs received/).closest('pre');
        let currentScrollHeight = 1000;
        Object.defineProperty(logBox, 'scrollHeight', {
            configurable: true,
            get: () => currentScrollHeight,
        });
        Object.defineProperty(logBox, 'clientHeight', {
            configurable: true,
            get: () => 200,
        });
        logBox.scrollTop = 0;

        // First chunk arrives -> scrolls to bottom automatically
        act(() => {
            streamController.enqueue(encoder.encode('line 1\nline 2\n'));
        });
        await waitFor(() => expect(logBox.textContent).toContain('line 1'));
        expect(logBox.scrollTop).toBe(1000);

        // User scrolls up away from bottom -> stops auto-scrolling
        logBox.scrollTop = 100;
        fireEvent.scroll(logBox);

        currentScrollHeight = 1400;
        act(() => {
            streamController.enqueue(encoder.encode('line 3\n'));
        });
        await waitFor(() => expect(logBox.textContent).toContain('line 3'));
        expect(logBox.scrollTop).toBe(100);

        // User scrolls back to bottom -> resumes auto-scrolling
        logBox.scrollTop = 1200; // 1400 - 1200 - 200 === 0
        fireEvent.scroll(logBox);

        currentScrollHeight = 1600;
        act(() => {
            streamController.enqueue(encoder.encode('line 4\n'));
        });
        await waitFor(() => expect(logBox.textContent).toContain('line 4'));
        expect(logBox.scrollTop).toBe(1600);

        act(() => {
            streamController.close();
        });
    });
});
