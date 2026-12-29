/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import TechPreviewBanner from '../TechPreviewBanner';

describe('TechPreviewBanner', () => {
    it('renders compact pill badge with tooltip for service label', () => {
        render(<TechPreviewBanner serviceLabel="Apache Doris (Disaggregated)" />);

        const badge = screen.getByRole('status');
        expect(badge).toHaveAttribute('id', 'platform-tech-preview-banner');
        expect(badge).toHaveAttribute('title', 'Apache Doris (Disaggregated) is in Tech Preview');
        expect(screen.getByText('Tech Preview')).toBeInTheDocument();
        expect(screen.queryByText(/not yet recommended for production workloads/i)).not.toBeInTheDocument();
    });

    it('uses fallback tooltip when serviceLabel is omitted', () => {
        render(<TechPreviewBanner />);

        const badge = screen.getByRole('status');
        expect(badge).toHaveAttribute('title', 'Tech Preview');
        expect(screen.getByText('Tech Preview')).toBeInTheDocument();
    });
});
