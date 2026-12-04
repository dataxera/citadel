// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use super::{ProbeDetails, ProbeResponse};
use crate::tls::load_root_store;
use lettre::transport::smtp::authentication::Credentials;
use lettre::transport::smtp::client::{Tls, TlsParameters};
use lettre::{AsyncSmtpTransport, AsyncTransport, Tokio1Executor};
use serde::Deserialize;
use std::fs;
use std::path::Path;
use std::time::{Duration, Instant};

#[derive(Debug, Deserialize)]
pub struct SmtpProbeRequest {
    pub host: String,
    #[serde(default)]
    pub port: Option<u16>,
    #[serde(default = "default_encryption")]
    pub encryption: String,
    #[serde(default = "default_true")]
    pub verify_ssl: bool,
    #[serde(default)]
    pub username: Option<String>,
    #[serde(default)]
    pub password: Option<String>,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

fn default_encryption() -> String {
    "starttls".to_string()
}

fn default_true() -> bool {
    true
}

fn default_smtp_port(encryption: &str) -> u16 {
    match encryption {
        "none" => 25,
        "tls" => 465,
        _ => 587,
    }
}

/// Build a `lettre` TlsParameters instance honoring `verify_ssl` and mounted project CAs.
fn build_tls_parameters(
    host: &str,
    verify_ssl: bool,
    trusted_certs_dir: &Path,
) -> Result<TlsParameters, String> {
    let mut builder = TlsParameters::builder(host.to_string())
        .dangerous_accept_invalid_certs(!verify_ssl)
        .dangerous_accept_invalid_hostnames(!verify_ssl);

    if verify_ssl && trusted_certs_dir.exists() {
        if let Ok(entries) = fs::read_dir(trusted_certs_dir) {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_file() {
                    if let Ok(pem_bytes) = fs::read(&path) {
                        if let Ok(cert) =
                            lettre::transport::smtp::client::Certificate::from_pem(&pem_bytes)
                        {
                            builder = builder.add_root_certificate(cert);
                        }
                    }
                }
            }
        }
        let _ = load_root_store(trusted_certs_dir);
    }

    builder.build_rustls().map_err(|e| format!("TLS setup failed: {e}"))
}

/// Test SMTP connectivity, TLS negotiation, and optional authentication from inside the cluster.
pub async fn run_smtp_probe(
    req: &SmtpProbeRequest,
    trusted_certs_dir: &Path,
    default_timeout_secs: u64,
) -> ProbeResponse {
    let start = Instant::now();
    let host = req.host.trim();
    if host.is_empty() {
        return ProbeResponse::error("SMTP host is required", 0, None);
    }

    let encryption = req.encryption.trim().to_ascii_lowercase();
    if !matches!(encryption.as_str(), "none" | "starttls" | "tls") {
        return ProbeResponse::error("Encryption must be one of: none, starttls, tls", 0, None);
    }

    let port = req.port.unwrap_or_else(|| default_smtp_port(&encryption));
    if port == 0 {
        return ProbeResponse::error("SMTP port must be between 1 and 65535", 0, None);
    }

    let timeout_dur = Duration::from_secs(req.timeout_secs.unwrap_or(default_timeout_secs));

    let mut transport_builder = match encryption.as_str() {
        "none" => AsyncSmtpTransport::<Tokio1Executor>::builder_dangerous(host)
            .port(port)
            .tls(Tls::None),
        "starttls" => {
            let tls_params = match build_tls_parameters(host, req.verify_ssl, trusted_certs_dir) {
                Ok(p) => p,
                Err(msg) => return ProbeResponse::error(msg, start.elapsed().as_millis() as u64, None),
            };
            AsyncSmtpTransport::<Tokio1Executor>::builder_dangerous(host)
                .port(port)
                .tls(Tls::Required(tls_params))
        }
        "tls" => {
            let tls_params = match build_tls_parameters(host, req.verify_ssl, trusted_certs_dir) {
                Ok(p) => p,
                Err(msg) => return ProbeResponse::error(msg, start.elapsed().as_millis() as u64, None),
            };
            AsyncSmtpTransport::<Tokio1Executor>::builder_dangerous(host)
                .port(port)
                .tls(Tls::Wrapper(tls_params))
        }
        _ => unreachable!(),
    };

    transport_builder = transport_builder.timeout(Some(timeout_dur));

    if let (Some(user), Some(pass)) = (&req.username, &req.password) {
        if !user.is_empty() && !pass.is_empty() {
            transport_builder =
                transport_builder.credentials(Credentials::new(user.clone(), pass.clone()));
        }
    }

    let mailer: AsyncSmtpTransport<Tokio1Executor> = transport_builder.build();
    match mailer.test_connection().await {
        Ok(true) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::success(
                format!("Successfully connected to SMTP server at '{host}:{port}' ({encryption})"),
                latency_ms,
                Some(ProbeDetails {
                    tls_verified: Some(if encryption == "none" { false } else { req.verify_ssl }),
                    ..Default::default()
                }),
            )
        }
        Ok(false) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(
                format!("SMTP server at '{host}:{port}' rejected NOOP check"),
                latency_ms,
                None,
            )
        }
        Err(err) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(
                format!("SMTP connection to '{host}:{port}' failed: {err}"),
                latency_ms,
                None,
            )
        }
    }
}
