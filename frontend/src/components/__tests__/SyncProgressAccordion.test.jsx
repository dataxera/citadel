// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import SyncProgressAccordion from '../SyncProgressAccordion';

describe('SyncProgressAccordion', () => {
    it('hides the Resume button while progress is in_progress', () => {
        render(
            <SyncProgressAccordion
                id="test-progress"
                status="in_progress"
                title="Deployment in Progress"
                completedCount={1}
                totalCount={3}
                onResume={vi.fn()}
                resumeId="test-resume-btn"
            />,
        );

        expect(screen.queryByRole('button', { name: /^resume$/i })).not.toBeInTheDocument();
    });

    it('hides the Resume button when progress is completed', () => {
        render(
            <SyncProgressAccordion
                id="test-progress"
                status="completed"
                title="Deployment Completed"
                completedCount={3}
                totalCount={3}
                onResume={vi.fn()}
                resumeId="test-resume-btn"
            />,
        );

        expect(screen.queryByRole('button', { name: /^resume$/i })).not.toBeInTheDocument();
    });

    it('shows the Resume button when status is error and invokes onResume on click', () => {
        const onResume = vi.fn();
        render(
            <SyncProgressAccordion
                id="test-progress"
                toggleId="test-toggle"
                status="error"
                title="Deployment Failed"
                completedCount={1}
                totalCount={3}
                onResume={onResume}
                resumeId="test-resume-btn"
            />,
        );

        const resumeBtn = screen.getByRole('button', { name: /^resume$/i });
        expect(resumeBtn).toBeInTheDocument();

        fireEvent.click(resumeBtn);
        expect(onResume).toHaveBeenCalledTimes(1);
    });

    it('shows the Resume button when status is failed', () => {
        render(
            <SyncProgressAccordion
                id="test-progress"
                status="failed"
                title="Deployment Failed"
                completedCount={1}
                totalCount={3}
                onResume={vi.fn()}
                resumeId="test-resume-btn"
            />,
        );

        expect(screen.getByRole('button', { name: /^resume$/i })).toBeInTheDocument();
    });

    it('does not show the Resume button on error when onResume is not provided', () => {
        render(
            <SyncProgressAccordion
                id="test-progress"
                status="error"
                title="Deployment Failed"
                completedCount={1}
                totalCount={3}
            />,
        );

        expect(screen.queryByRole('button', { name: /^resume$/i })).not.toBeInTheDocument();
    });
});
