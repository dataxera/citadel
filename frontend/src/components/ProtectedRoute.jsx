import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../providers/AuthProvider';
import LicenseAgreementModal from './LicenseAgreementModal';

export const ProtectedRoute = ({ children }) => {
    const { user, loading, edition } = useAuth();
    const location = useLocation();

    if (loading) {
        return (
            <div className="min-h-screen bg-[#08090b] flex flex-col items-center justify-center">
                <div className="w-12 h-12 border-4 border-blue-600 border-t-transparent rounded-full animate-spin mb-4" />
                <p className="text-slate-500 font-medium animate-pulse">Authenticating...</p>
            </div>
        );
    }

    if (!user) {
        return <Navigate to="/login" state={{ from: location }} replace />;
    }

    const requiresLicenseAcceptance =
        !user.license_accepted ||
        (edition && user.license_accepted_edition !== edition);

    if (requiresLicenseAcceptance) {
        return <LicenseAgreementModal />;
    }

    return children;
};
