// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use super::{ProbeDetails, ProbeResponse};
use crate::tls::{build_rustls_config, parse_leaf_cert};
use rustls::pki_types::ServerName;
use serde::Deserialize;
use std::path::Path;
use std::time::{Duration, Instant};
use tokio::net::TcpStream;
use tokio::time::timeout;
use tokio_rustls::TlsConnector;

#[derive(Debug, Deserialize)]
pub struct TcpProbeRequest {
    pub host: String,
    pub port: u16,
    #[serde(default)]
    pub tls: bool,
    #[serde(default = "default_true")]
    pub verify_ssl: bool,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

fn default_true() -> bool {
    true
}

/// Perform a TCP (and optional TLS) connectivity probe against `host:port`.
pub async fn run_tcp_probe(
    req: &TcpProbeRequest,
    trusted_certs_dir: &Path,
    default_timeout_secs: u64,
) -> ProbeResponse {
    let start = Instant::now();
    let host = req.host.trim();
    if host.is_empty() {
        return ProbeResponse::error("Host is required", 0, None);
    }
    if req.port == 0 {
        return ProbeResponse::error("Port must be between 1 and 65535", 0, None);
    }

    let timeout_dur = Duration::from_secs(req.timeout_secs.unwrap_or(default_timeout_secs));
    let addr = format!("{host}:{}", req.port);

    let stream = match timeout(timeout_dur, TcpStream::connect(&addr)).await {
        Ok(Ok(s)) => s,
        Ok(Err(err)) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            return ProbeResponse::error(
                format!("TCP connection to {addr} failed: {err}"),
                latency_ms,
                None,
            );
        }
        Err(_) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            return ProbeResponse::error(
                format!("TCP connection to {addr} timed out after {}s", timeout_dur.as_secs()),
                latency_ms,
                None,
            );
        }
    };

    if !req.tls {
        let latency_ms = start.elapsed().as_millis() as u64;
        return ProbeResponse::success(
            format!("TCP connection to {addr} succeeded"),
            latency_ms,
            None,
        );
    }

    let tls_cfg = build_rustls_config(req.verify_ssl, trusted_certs_dir);
    let connector = TlsConnector::from(tls_cfg);
    let server_name = match ServerName::try_from(host.to_string()) {
        Ok(sn) => sn,
        Err(err) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            return ProbeResponse::error(format!("Invalid TLS server name '{host}': {err}"), latency_ms, None);
        }
    };

    match timeout(timeout_dur, connector.connect(server_name, stream)).await {
        Ok(Ok(tls_stream)) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            let (_, conn) = tls_stream.get_ref();
            let cert_info = conn
                .peer_certificates()
                .and_then(|certs| certs.first())
                .and_then(|leaf| parse_leaf_cert(leaf.as_ref()));

            let details = ProbeDetails::default().with_tls_info(req.verify_ssl, cert_info);
            ProbeResponse::success(
                format!("TCP + TLS connection to {addr} succeeded"),
                latency_ms,
                Some(details),
            )
        }
        Ok(Err(err)) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(
                format!("TLS handshake with {addr} failed: {err}"),
                latency_ms,
                None,
            )
        }
        Err(_) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(
                format!("TLS handshake with {addr} timed out"),
                latency_ms,
                None,
            )
        }
    }
}
