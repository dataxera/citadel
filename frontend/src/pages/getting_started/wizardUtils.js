/*
SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
SPDX-License-Identifier: AGPLv3+
*/

export const DOMAIN_PATTERN = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/i;

/**
 * Extract unique LoadBalancer IP/hostname targets from project ingress ports.
 *
 * @param {Object|null} projectState - Project state returned by /projects/{id}/_state.
 * @returns {string[]} Unique LoadBalancer IP or hostname strings.
 */
export const extractLoadBalancerTargets = (projectState) => {
    const seen = new Set();
    const targets = [];
    (projectState?.ingress_ports || []).forEach((port) => {
        (port?.load_balancer_ips || []).forEach((ip) => {
            const trimmed = String(ip || '').trim();
            if (trimmed && !seen.has(trimmed)) {
                seen.add(trimmed);
                targets.push(trimmed);
            }
        });
    });
    return targets;
};
