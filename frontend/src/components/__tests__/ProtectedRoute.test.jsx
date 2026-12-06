// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ProtectedRoute } from '../ProtectedRoute';

let mockAuthState = {};

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => mockAuthState,
}));

vi.mock('../LicenseAgreementModal', () => ({
    default: () => <div data-testid="license-modal">License Modal</div>,
}));

describe('ProtectedRoute license gating', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    it('shows license modal when user has not accepted license', () => {
        mockAuthState = {
            loading: false,
            edition: 'community',
            user: { id: 1, license_accepted: false, license_accepted_edition: null },
        };

        render(
            <MemoryRouter>
                <ProtectedRoute>
                    <div data-testid="app-content">Protected App</div>
                </ProtectedRoute>
            </MemoryRouter>
        );

        expect(screen.getByTestId('license-modal')).toBeInTheDocument();
        expect(screen.queryByTestId('app-content')).not.toBeInTheDocument();
    });

    it('shows license modal when deployment edition changed from community to enterprise', () => {
        mockAuthState = {
            loading: false,
            edition: 'enterprise',
            user: { id: 1, license_accepted: true, license_accepted_edition: 'community' },
        };

        render(
            <MemoryRouter>
                <ProtectedRoute>
                    <div data-testid="app-content">Protected App</div>
                </ProtectedRoute>
            </MemoryRouter>
        );

        expect(screen.getByTestId('license-modal')).toBeInTheDocument();
        expect(screen.queryByTestId('app-content')).not.toBeInTheDocument();
    });

    it('shows license modal when deployment edition changed from enterprise to community', () => {
        mockAuthState = {
            loading: false,
            edition: 'community',
            user: { id: 1, license_accepted: true, license_accepted_edition: 'enterprise' },
        };

        render(
            <MemoryRouter>
                <ProtectedRoute>
                    <div data-testid="app-content">Protected App</div>
                </ProtectedRoute>
            </MemoryRouter>
        );

        expect(screen.getByTestId('license-modal')).toBeInTheDocument();
        expect(screen.queryByTestId('app-content')).not.toBeInTheDocument();
    });

    it('renders children when user accepted the active edition license', () => {
        mockAuthState = {
            loading: false,
            edition: 'enterprise',
            user: { id: 1, license_accepted: true, license_accepted_edition: 'enterprise' },
        };

        render(
            <MemoryRouter>
                <ProtectedRoute>
                    <div data-testid="app-content">Protected App</div>
                </ProtectedRoute>
            </MemoryRouter>
        );

        expect(screen.queryByTestId('license-modal')).not.toBeInTheDocument();
        expect(screen.getByTestId('app-content')).toBeInTheDocument();
    });
});
