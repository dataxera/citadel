// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ContainerSelectModal from '../ContainerSelectModal';

const samplePod = {
    name: 'api-0',
    namespace: 'apps',
    containers: ['web', 'proxy'],
    init_containers: ['init-migrate'],
};

describe('ContainerSelectModal', () => {
    it('pre-selects first container and returns selected container and shell in terminal mode', () => {
        const onConfirm = vi.fn();
        render(
            <ContainerSelectModal
                isOpen
                mode="terminal"
                pod={samplePod}
                onClose={vi.fn()}
                onConfirm={onConfirm}
            />
        );

        expect(screen.getByText('Open Container Terminal')).toBeInTheDocument();
        expect(screen.getByText('init')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('radio', { name: /proxy/i }));
        fireEvent.change(screen.getByLabelText('Shell'), { target: { value: '/bin/sh' } });
        fireEvent.click(screen.getByRole('button', { name: 'Open Terminal' }));

        expect(onConfirm).toHaveBeenCalledWith('proxy', { shell: '/bin/sh' });
    });

    it('hides shell selector in logs mode and returns selected container', () => {
        const onConfirm = vi.fn();
        render(
            <ContainerSelectModal
                isOpen
                mode="logs"
                pod={samplePod}
                onClose={vi.fn()}
                onConfirm={onConfirm}
            />
        );

        expect(screen.getByText('View Container Logs')).toBeInTheDocument();
        expect(screen.queryByLabelText('Shell')).not.toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: 'View Logs' }));
        expect(onConfirm).toHaveBeenCalledWith('web', {});
    });
});
