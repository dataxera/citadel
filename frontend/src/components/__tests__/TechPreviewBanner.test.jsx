/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import TechPreviewBanner from '../TechPreviewBanner';

describe('TechPreviewBanner', () => {
    it('renders banner with service label', () => {
        render(<TechPreviewBanner serviceLabel="Apache Doris (Disaggregated)" />);

        expect(screen.getByRole('status')).toHaveAttribute('id', 'platform-tech-preview-banner');
        expect(screen.getByText('Tech Preview')).toBeInTheDocument();
        expect(screen.getByText('Apache Doris (Disaggregated) is in Tech Preview')).toBeInTheDocument();
    });

    it('uses fallback label when serviceLabel is omitted', () => {
        render(<TechPreviewBanner />);

        expect(screen.getByText('This service is in Tech Preview')).toBeInTheDocument();
    });
});
