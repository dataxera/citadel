// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ProbeTestControls from '../ProbeTestControls';
import apiClient from '../../services/api';

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
    },
}));

describe('ProbeTestControls', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.get.mockResolvedValue({
            data: {
                data: [
                    { id: 1, name: 'analytics', title: 'Analytics' },
                    { id: 2, name: 'staging', title: 'Staging' },
                ],
            },
        });
    });

    it('renders project selector and test button inside a single unified widget', async () => {
        const onTest = vi.fn();
        const formData = { host: 'ldap.example.com' };

        render(
            <ProbeTestControls
                darkMode={true}
                selectedProject={null}
                testingConnection={false}
                onTest={onTest}
                formData={formData}
            />,
        );

        const combobox = await screen.findByRole('combobox', {
            name: 'Test Connection Target Project',
        });
        const button = screen.getByRole('button', { name: /TEST CONNECTION/i });
        const container = combobox.closest('.dxc-probe-test-controls');

        expect(container).toBeInTheDocument();
        expect(container).toContainElement(combobox);
        expect(container).toContainElement(button);
        expect(screen.getByText('Test via')).toBeInTheDocument();

        // Open react-select menu and select Staging
        fireEvent.keyDown(combobox, { key: 'ArrowDown' });

        await waitFor(() => {
            expect(screen.getByText('In-Cluster: Staging')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByText('In-Cluster: Staging'));
        fireEvent.click(button);

        expect(onTest).toHaveBeenCalledWith(formData, 2);
    });

    it('passes null project id when Direct (Citadel Backend) is selected', async () => {
        const onTest = vi.fn();
        const formData = { host: 'smtp.example.com' };

        render(
            <ProbeTestControls
                darkMode={false}
                selectedProject={null}
                testingConnection={false}
                onTest={onTest}
                formData={formData}
            />,
        );

        const button = screen.getByRole('button', { name: /TEST CONNECTION/i });
        fireEvent.click(button);

        expect(onTest).toHaveBeenCalledWith(formData, null);
    });
});
