// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

const STEP_PHASE_WEIGHT = {
    creating: 1,
    running: 1,
    provisioning: 2,
    deploying: 2,
    completed: 3,
};

/**
 * Compute percentage progress (0-100) across deployment steps using 3 phases per service:
 * resource creation (1/3), resource provisioning (2/3), and resource online/completed (3/3).
 */
export const computeDeployProgressPercent = (deploySteps = {}, fallbackTotal = 0) => {
    const entries = Object.values(deploySteps || {});
    const total = entries.length || fallbackTotal;
    if (total <= 0) return 0;
    const points = entries.reduce((sum, step) => sum + (STEP_PHASE_WEIGHT[step?.status] || 0), 0);
    return Math.round((points / (total * 3)) * 100);
};
