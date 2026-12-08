// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import ResourceCreatePage from '../ResourceCreatePage';
import PageLayout from '../PageLayout';
import apiClient from '../../services/api';

vi.mock('../../services/api', () => ({
    default: {
        get: vi.fn(),
        post: vi.fn(),
        put: vi.fn(),
    },
}));

vi.mock('../../providers/AuthProvider', () => ({
    useAuth: () => ({ user: { id: 1 } }),
}));

describe('ResourceCreatePage', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        apiClient.get.mockImplementation((url) => {
            if (url.endsWith('/_permissions')) {
                return Promise.resolve({
                    data: { data: { list: true, view: true, create: true, update: true, delete: true, execute: true } },
                });
            }
            if (url.endsWith('/_create-form')) {
                return Promise.resolve({
                    data: {
                        data: {
                            jsonschema: {
                                properties: {
                                    name: { type: 'string', title: 'Name' },
                                },
                            },
                            widgets: {
                                name: { order: 1, type: 'text' },
                            },
                            immutable_fields: [],
                            internal_fields: [],
                        },
                    },
                });
            }
            return Promise.resolve({ data: { data: [] } });
        });
    });

    it('renders page header, breadcrumb, and DynamicForm when create is permitted', async () => {
        const onBack = vi.fn();
        render(
            <ResourceCreatePage
                title="Create New Project"
                description="Tenant management"
                breadcrumbParent="Project Registry"
                entityPath="/projects"
                onBack={onBack}
                canCreate={true}
            />
        );

        expect(screen.getByText('Project Registry')).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Create New Project' })).toBeInTheDocument();

        await waitFor(() => {
            expect(screen.getByRole('button', { name: /create resource/i })).toBeInTheDocument();
        });

        fireEvent.click(screen.getByRole('button', { name: /back/i }));
        expect(onBack).toHaveBeenCalledTimes(1);
    });

    it('renders Permission Denied when canCreate is false', () => {
        const onBack = vi.fn();
        render(
            <ResourceCreatePage
                title="Create New Project"
                entityPath="/projects"
                onBack={onBack}
                canCreate={false}
            />
        );

        expect(screen.getByText('Permission Denied')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /create resource/i })).not.toBeInTheDocument();
    });
});

describe('PageLayout route-based create navigation', () => {
    it('navigates to createConfig.to instead of opening a modal', async () => {
        render(
            <MemoryRouter initialEntries={['/projects']}>
                <Routes>
                    <Route
                        path="/projects"
                        element={(
                            <PageLayout
                                title="Project Registry"
                                canCreate={true}
                                createConfig={{
                                    buttonText: 'New Project',
                                    to: '/projects/new',
                                }}
                            >
                                <div>Listing Content</div>
                            </PageLayout>
                        )}
                    />
                    <Route path="/projects/new" element={<div>New Project Page</div>} />
                </Routes>
            </MemoryRouter>
        );

        fireEvent.click(screen.getByRole('button', { name: /new project/i }));

        await waitFor(() => {
            expect(screen.getByText('New Project Page')).toBeInTheDocument();
        });
    });
});
