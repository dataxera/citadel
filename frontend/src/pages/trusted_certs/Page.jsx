/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/
import React from 'react';
import { useOutletContext, useParams, useNavigate, useMatch, useSearchParams } from 'react-router-dom';
import { ShieldCheck } from 'lucide-react';
import { useTrustedCerts } from '../../hooks/useResources';
import { ResourceLoading, ResourceNotFound } from '../../components/ResourceRouteState';
import ResourceCreatePage from '../../components/ResourceCreatePage';
import TechPreviewBanner from '../../components/TechPreviewBanner';
import { DEFAULT_SERVICE_TAB } from '../../components/service_tabs';
import ListingView from './ListingView';
import ServiceView from './ServiceView';

const TrustedCertsPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const { id } = useParams();
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const isCreateRoute = Boolean(useMatch('/trusted-certs/new'));
    const certsHook = useTrustedCerts();

    const handleSelectCert = (cert, tab = DEFAULT_SERVICE_TAB) => {
        const suffix = tab && tab !== DEFAULT_SERVICE_TAB ? `?tab=${encodeURIComponent(tab)}` : '';
        navigate(`/trusted-certs/${cert.id}${suffix}`);
    };

    const handleBack = () => {
        navigate('/trusted-certs');
    };

    if (isCreateRoute) {
        return (
            <ResourceCreatePage
                title="Import Trusted Certificate"
                description="Import external CA and trusted certificates. Deployed platform services will automatically import them into JVM truststores."
                breadcrumbParent="Trusted Certificates"
                icon={ShieldCheck}
                entityPath="/trusted_certs"
                initialData={{ project_id: selectedProject?.id }}
                darkMode={darkMode}
                onBack={handleBack}
                onSuccess={async (created) => {
                    await certsHook.fetchCerts?.();
                    navigate(created?.id ? `/trusted-certs/${created.id}` : '/trusted-certs');
                }}
            />
        );
    }

    if (id) {
        const browsingCert = certsHook.certs.find(c => String(c.id) === String(id));

        if (!browsingCert) {
            if (certsHook.loading) {
                return <ResourceLoading message="Loading trusted certificate..." />;
            }
            return (
                <ResourceNotFound
                    title="Trusted Certificate Not Found"
                    description="The requested trusted certificate could not be found or may have been deleted."
                    onBack={handleBack}
                />
            );
        }

        return (
            <ServiceView
                darkMode={darkMode}
                selectedProject={selectedProject}
                browsingCert={browsingCert}
                initialTab={searchParams.get('tab') || DEFAULT_SERVICE_TAB}
                onBack={handleBack}
                certsHook={certsHook}
            />
        );
    }

    return (
        <>
            <TechPreviewBanner serviceLabel="Trusted Certificates" />
            <ListingView
                darkMode={darkMode}
                selectedProject={selectedProject}
                certsHook={certsHook}
                onSelectCert={handleSelectCert}
            />
        </>
    );
};

export default TrustedCertsPage;
