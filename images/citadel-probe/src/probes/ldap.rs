// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use super::{ProbeDetails, ProbeResponse};
use crate::tls::build_rustls_config;
use ldap3::{LdapConnAsync, LdapConnSettings, Scope, SearchEntry};
use serde::Deserialize;
use std::path::Path;
use std::time::{Duration, Instant};

#[derive(Debug, Deserialize)]
pub struct LdapProbeRequest {
    pub server_url: String,
    #[serde(default)]
    pub bind_dn: Option<String>,
    #[serde(default)]
    pub bind_password: Option<String>,
    #[serde(default = "default_true")]
    pub verify_ssl: bool,
    #[serde(default)]
    pub user_search_base: Option<String>,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

fn default_true() -> bool {
    true
}

/// Test LDAP/LDAPS connectivity, optional TLS verification, and bind from inside the cluster.
pub async fn run_ldap_probe(
    req: &LdapProbeRequest,
    trusted_certs_dir: &Path,
    default_timeout_secs: u64,
) -> ProbeResponse {
    let start = Instant::now();
    let server_url = req.server_url.trim();
    if server_url.is_empty() {
        return ProbeResponse::error("Server URL is required", 0, None);
    }
    if !(server_url.starts_with("ldap://") || server_url.starts_with("ldaps://")) {
        return ProbeResponse::error("Server URL must start with ldap:// or ldaps://", 0, None);
    }

    let timeout_dur = Duration::from_secs(req.timeout_secs.unwrap_or(default_timeout_secs));
    let tls_cfg = build_rustls_config(req.verify_ssl, trusted_certs_dir);
    let settings = LdapConnSettings::new()
        .set_conn_timeout(timeout_dur)
        .set_config(tls_cfg);

    let (conn, mut ldap) = match LdapConnAsync::with_settings(settings, server_url).await {
        Ok(pair) => pair,
        Err(err) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            return ProbeResponse::error(
                format!("Failed to connect to LDAP server at '{server_url}': {err}"),
                latency_ms,
                None,
            );
        }
    };

    ldap3::drive!(conn);

    let message = match (&req.bind_dn, &req.bind_password) {
        (Some(dn), Some(pw)) if !dn.is_empty() && !pw.is_empty() => {
            match ldap.simple_bind(dn, pw).await {
                Ok(res) => match res.success() {
                    Ok(_) => format!("Successfully connected and bound to LDAP server at '{server_url}'"),
                    Err(err) => {
                        let _ = ldap.unbind().await;
                        let latency_ms = start.elapsed().as_millis() as u64;
                        return ProbeResponse::error(
                            format!("LDAP bind failed at '{server_url}': {err}"),
                            latency_ms,
                            None,
                        );
                    }
                },
                Err(err) => {
                    let _ = ldap.unbind().await;
                    let latency_ms = start.elapsed().as_millis() as u64;
                    return ProbeResponse::error(
                        format!("LDAP bind error at '{server_url}': {err}"),
                        latency_ms,
                        None,
                    );
                }
            }
        }
        _ => format!("Successfully connected to LDAP server at '{server_url}'"),
    };

    // Optional base DN check if provided
    if let Some(base) = &req.user_search_base {
        let base = base.trim();
        if !base.is_empty() {
            if let Ok(search_res) = ldap
                .search(base, Scope::Base, "(objectClass=*)", vec!["dn"])
                .await
            {
                if let Ok((entries, _)) = search_res.success() {
                    let _parsed: Vec<SearchEntry> =
                        entries.into_iter().map(SearchEntry::construct).collect();
                }
            }
        }
    }

    let _ = ldap.unbind().await;
    let latency_ms = start.elapsed().as_millis() as u64;
    ProbeResponse::success(
        message,
        latency_ms,
        Some(ProbeDetails {
            tls_verified: Some(if server_url.starts_with("ldaps://") {
                req.verify_ssl
            } else {
                false
            }),
            ..Default::default()
        }),
    )
}
