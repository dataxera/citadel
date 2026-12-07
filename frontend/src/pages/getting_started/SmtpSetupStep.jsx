/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { Mail } from 'lucide-react';
import OptionalConfigSetupStep from './OptionalConfigSetupStep';

/**
 * Sub-step for configuring or selecting an optional SMTP server
 * when creating a new project inside the Quickstart Wizard.
 */
const SmtpSetupStep = ({
    smtpConfigs = [],
    loading = false,
    selectedSmtpId,
    onSelectSmtp,
    onSmtpCreated,
    darkMode,
    onBack,
    onNext,
}) => (
    <OptionalConfigSetupStep
        idPrefix="smtp"
        entityPath="/smtp_configs"
        icon={Mail}
        iconClassName="text-amber-500"
        createTitle="Configure SMTP Server (Optional)"
        selectTitle="Select SMTP Server (Optional)"
        createDescription="Connect an SMTP server for email alerts and notifications across your project services, or skip this step if you do not use SMTP."
        selectDescription="Choose an SMTP configuration to bind to your new project, or select No SMTP to skip."
        skipCardTitle="No SMTP (Skip)"
        skipCardDescription="Proceed without binding an SMTP server to the project."
        skipButtonLabel="Skip SMTP & Continue"
        backLabel="Back to LDAP"
        nextLabel="Continue to Project Details"
        configs={smtpConfigs}
        loading={loading}
        selectedId={selectedSmtpId}
        onSelect={onSelectSmtp}
        onCreated={onSmtpCreated}
        getBadgeText={(cfg) => (cfg.encryption ? cfg.encryption.toUpperCase() : 'SMTP')}
        getSubtitleText={(cfg) =>
            cfg.host ? `${cfg.host}:${cfg.port}${cfg.from_email ? ` (${cfg.from_email})` : ''}` : ''
        }
        darkMode={darkMode}
        onBack={onBack}
        onNext={onNext}
    />
);

export default SmtpSetupStep;
