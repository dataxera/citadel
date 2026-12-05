/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

import React from 'react';
import { BookA } from 'lucide-react';
import OptionalConfigSetupStep from './OptionalConfigSetupStep';

/**
 * Sub-step for configuring or selecting an optional LDAP directory
 * when creating a new project inside the Quickstart Wizard.
 */
const LdapSetupStep = ({
    ldapConfigs = [],
    loading = false,
    selectedLdapId,
    onSelectLdap,
    onLdapCreated,
    darkMode,
    onBack,
    onNext,
}) => (
    <OptionalConfigSetupStep
        idPrefix="ldap"
        entityPath="/ldap_configs"
        icon={BookA}
        iconClassName="text-blue-500"
        createTitle="Configure LDAP Directory (Optional)"
        selectTitle="Select LDAP Directory (Optional)"
        createDescription="Connect an LDAP directory for centralized user authentication across your project services, or skip this step if you do not use LDAP."
        selectDescription="Choose an LDAP configuration to bind to your new project, or select No LDAP to skip."
        skipCardTitle="No LDAP (Skip)"
        skipCardDescription="Proceed without binding an LDAP directory to the project."
        skipButtonLabel="Skip LDAP & Continue"
        backLabel="Back to Cluster"
        nextLabel="Continue to SMTP"
        initialFormData={{ verify_ssl: true }}
        configs={ldapConfigs}
        loading={loading}
        selectedId={selectedLdapId}
        onSelect={onSelectLdap}
        onCreated={onLdapCreated}
        getBadgeText={(cfg) => (cfg.server_url?.startsWith('ldaps') ? 'LDAPS' : 'LDAP')}
        getSubtitleText={(cfg) => cfg.server_url}
        darkMode={darkMode}
        onBack={onBack}
        onNext={onNext}
    />
);

export default LdapSetupStep;
