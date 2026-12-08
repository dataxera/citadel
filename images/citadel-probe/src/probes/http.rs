// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use super::{ProbeDetails, ProbeResponse};
use crate::tls::load_root_store;
use reqwest::Certificate;
use serde::Deserialize;
use std::fs;
use std::path::Path;
use std::time::{Duration, Instant};

#[derive(Debug, Deserialize)]
pub struct HttpProbeRequest {
    pub url: String,
    #[serde(default = "default_method")]
    pub method: String,
    #[serde(default = "default_true")]
    pub verify_ssl: bool,
    #[serde(default)]
    pub expected_status: Option<u16>,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

fn default_method() -> String {
    "GET".to_string()
}

fn default_true() -> bool {
    true
}

/// Perform an HTTP/HTTPS reachability and status-code probe.
pub async fn run_http_probe(
    req: &HttpProbeRequest,
    trusted_certs_dir: &Path,
    default_timeout_secs: u64,
) -> ProbeResponse {
    let start = Instant::now();
    let url = req.url.trim();
    if url.is_empty() {
        return ProbeResponse::error("URL is required", 0, None);
    }

    let timeout_dur = Duration::from_secs(req.timeout_secs.unwrap_or(default_timeout_secs));
    let mut builder = reqwest::Client::builder()
        .timeout(timeout_dur)
        .danger_accept_invalid_certs(!req.verify_ssl);

    if req.verify_ssl && trusted_certs_dir.exists() {
        if let Ok(entries) = fs::read_dir(trusted_certs_dir) {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_file() {
                    if let Ok(bytes) = fs::read(&path) {
                        if let Ok(cert) = Certificate::from_pem(&bytes) {
                            builder = builder.add_root_certificate(cert);
                        }
                    }
                }
            }
        }
        // Also ensure native roots are respected by reqwest's rustls-tls default.
        let _ = load_root_store(trusted_certs_dir);
    }

    let client = match builder.build() {
        Ok(c) => c,
        Err(err) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            return ProbeResponse::error(format!("Failed to build HTTP client: {err}"), latency_ms, None);
        }
    };

    let method = reqwest::Method::from_bytes(req.method.trim().to_ascii_uppercase().as_bytes())
        .unwrap_or(reqwest::Method::GET);

    match client.request(method, url).send().await {
        Ok(resp) => {
            let status_code = resp.status().as_u16();
            let latency_ms = start.elapsed().as_millis() as u64;
            let details = ProbeDetails {
                http_status: Some(status_code),
                tls_verified: Some(req.verify_ssl),
                ..Default::default()
            };

            let ok = match req.expected_status {
                Some(expected) => status_code == expected,
                None => status_code < 500 && status_code != 403,
            };

            if ok {
                ProbeResponse::success(
                    format!("HTTP probe to '{url}' returned {status_code}"),
                    latency_ms,
                    Some(details),
                )
            } else {
                ProbeResponse::error(
                    format!("HTTP probe to '{url}' returned unexpected status {status_code}"),
                    latency_ms,
                    Some(details),
                )
            }
        }
        Err(err) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(format!("HTTP request to '{url}' failed: {err}"), latency_ms, None)
        }
    }
}
