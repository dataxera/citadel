// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use super::{ProbeDetails, ProbeResponse};
use serde::Deserialize;
use std::time::{Duration, Instant};
use tokio::net::lookup_host;
use tokio::time::timeout;

#[derive(Debug, Deserialize)]
pub struct DnsProbeRequest {
    pub host: String,
    #[serde(default = "default_port")]
    pub port: u16,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

fn default_port() -> u16 {
    80
}

/// Resolve a hostname via the pod's cluster DNS (CoreDNS) and return all resolved IPs.
pub async fn run_dns_probe(req: &DnsProbeRequest, default_timeout_secs: u64) -> ProbeResponse {
    let start = Instant::now();
    let host = req.host.trim();
    if host.is_empty() {
        return ProbeResponse::error("Host is required", 0, None);
    }

    let timeout_dur = Duration::from_secs(req.timeout_secs.unwrap_or(default_timeout_secs));
    let target = format!("{host}:{}", req.port);

    let lookup_res = timeout(timeout_dur, lookup_host(&target)).await;
    match lookup_res {
        Ok(Ok(addrs)) => {
            let ips: Vec<String> = addrs.map(|a| a.ip().to_string()).collect();
            let latency_ms = start.elapsed().as_millis() as u64;
            if ips.is_empty() {
                ProbeResponse::error(format!("DNS lookup for '{host}' returned no addresses"), latency_ms, None)
            } else {
                ProbeResponse::success(
                    format!("Resolved '{host}' to {}", ips.join(", ")),
                    latency_ms,
                    Some(ProbeDetails {
                        dns_resolved_ips: Some(ips),
                        ..Default::default()
                    }),
                )
            }
        }
        Ok(Err(err)) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(format!("DNS resolution failed for '{host}': {err}"), latency_ms, None)
        }
        Err(_) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(format!("DNS resolution timed out for '{host}'"), latency_ms, None)
        }
    }
}
