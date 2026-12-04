// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React from 'react';
import { useOutletContext } from 'react-router-dom';
import { useSmtpConfigs } from '../../hooks/useResources';
import ListingView from './ListingView';

const SmtpConfigPage = () => {
    const { darkMode, selectedProject } = useOutletContext();
    const smtpConfigsHook = useSmtpConfigs();

    return (
        <ListingView
            darkMode={darkMode}
            selectedProject={selectedProject}
            smtpConfigsHook={smtpConfigsHook}
        />
    );
};

export default SmtpConfigPage;
