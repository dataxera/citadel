// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use crate::metrics::{CertLabels, CheckLabels, ProbeMetrics, TargetLabels};
use crate::probes::dns::{run_dns_probe, DnsProbeRequest};
use crate::probes::http::{run_http_probe, HttpProbeRequest};
use crate::probes::ldap::{run_ldap_probe, LdapProbeRequest};
use crate::probes::smtp::{run_smtp_probe, SmtpProbeRequest};
use crate::probes::tcp::{run_tcp_probe, TcpProbeRequest};
use crate::probes::ProbeResponse;
use chrono::{DateTime, Utc};
use notify::{EventKind, RecommendedWatcher, RecursiveMode, Watcher};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::{mpsc, RwLock};
use tracing::{debug, info, warn};

/// Declarative target definition loaded from targets.yaml or PUT /api/v1/targets.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TargetConfig {
    pub name: String,
    pub kind: String,
    #[serde(default)]
    pub host: Option<String>,
    #[serde(default)]
    pub port: Option<u16>,
    #[serde(default)]
    pub url: Option<String>,
    #[serde(default)]
    pub tls: bool,
    #[serde(default = "default_true")]
    pub verify_ssl: bool,
    #[serde(default)]
    pub expected_status: Option<u16>,
    #[serde(default = "default_interval")]
    pub interval_secs: u64,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
    #[serde(default = "default_failure_threshold")]
    pub failure_threshold: u32,
}

fn default_true() -> bool {
    true
}

fn default_interval() -> u64 {
    30
}

fn default_failure_threshold() -> u32 {
    2
}

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
struct TargetsFile {
    #[serde(default)]
    targets: Vec<TargetConfig>,
}

/// Runtime status snapshot for a single watched target.
#[derive(Debug, Clone, Serialize)]
pub struct TargetStatus {
    pub name: String,
    pub kind: String,
    pub status: String,
    pub consecutive_failures: u32,
    pub latency_ms: u64,
    pub last_checked_at: DateTime<Utc>,
    pub last_transition_at: DateTime<Utc>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_error: Option<String>,
}

pub type StatusStore = Arc<RwLock<HashMap<String, TargetStatus>>>;
pub type TargetList = Arc<RwLock<Vec<TargetConfig>>>;

/// Load targets from a YAML file; returns empty list if file does not exist.
pub fn load_targets_from_file(path: &Path) -> Vec<TargetConfig> {
    if !path.exists() {
        return Vec::new();
    }
    match fs::read_to_string(path) {
        Ok(content) => match serde_yaml::from_str::<TargetsFile>(&content) {
            Ok(parsed) => parsed.targets,
            Err(err) => {
                warn!("Failed to parse targets file {}: {err}", path.display());
                Vec::new()
            }
        },
        Err(err) => {
            warn!("Failed to read targets file {}: {err}", path.display());
            Vec::new()
        }
    }
}

/// Execute a single probe for a configured target.
async fn probe_target(
    target: &TargetConfig,
    trusted_certs_dir: &Path,
    default_timeout_secs: u64,
) -> ProbeResponse {
    match target.kind.to_ascii_lowercase().as_str() {
        "tcp" => {
            let req = TcpProbeRequest {
                host: target.host.clone().unwrap_or_default(),
                port: target.port.unwrap_or(0),
                tls: target.tls,
                verify_ssl: target.verify_ssl,
                timeout_secs: target.timeout_secs,
            };
            run_tcp_probe(&req, trusted_certs_dir, default_timeout_secs).await
        }
        "http" | "https" => {
            let req = HttpProbeRequest {
                url: target.url.clone().unwrap_or_default(),
                method: "GET".to_string(),
                verify_ssl: target.verify_ssl,
                expected_status: target.expected_status,
                timeout_secs: target.timeout_secs,
            };
            run_http_probe(&req, trusted_certs_dir, default_timeout_secs).await
        }
        "dns" => {
            let req = DnsProbeRequest {
                host: target.host.clone().unwrap_or_default(),
                port: target.port.unwrap_or(80),
                timeout_secs: target.timeout_secs,
            };
            run_dns_probe(&req, default_timeout_secs).await
        }
        "smtp" => {
            let req = SmtpProbeRequest {
                host: target.host.clone().unwrap_or_default(),
                port: target.port,
                encryption: if target.tls { "tls" } else { "starttls" }.to_string(),
                verify_ssl: target.verify_ssl,
                username: None,
                password: None,
                timeout_secs: target.timeout_secs,
            };
            run_smtp_probe(&req, trusted_certs_dir, default_timeout_secs).await
        }
        "ldap" => {
            let req = LdapProbeRequest {
                server_url: target.url.clone().unwrap_or_default(),
                bind_dn: None,
                bind_password: None,
                verify_ssl: target.verify_ssl,
                user_search_base: None,
                timeout_secs: target.timeout_secs,
            };
            run_ldap_probe(&req, trusted_certs_dir, default_timeout_secs).await
        }
        other => ProbeResponse::error(format!("Unsupported target kind '{other}'"), 0, None),
    }
}

/// Spawn the background scheduler and file watcher for `targets.yaml`.
pub fn spawn_scheduler(
    targets_file: PathBuf,
    trusted_certs_dir: PathBuf,
    default_timeout_secs: u64,
    targets_store: TargetList,
    status_store: StatusStore,
    metrics: Arc<ProbeMetrics>,
) {
    let initial = load_targets_from_file(&targets_file);
    info!("Loaded {} initial watch targets", initial.len());
    if let Ok(mut guard) = targets_store.try_write() {
        *guard = initial;
    }

    let (reload_tx, mut reload_rx) = mpsc::channel::<()>(8);

    // Watch targets file parent directory for ConfigMap updates
    if let Some(parent) = targets_file.parent() {
        let parent_buf = parent.to_path_buf();
        let tx = reload_tx.clone();
        std::thread::spawn(move || {
            let rt_tx = tx;
            let mut watcher: RecommendedWatcher = match notify::recommended_watcher(move |res: Result<notify::Event, _>| {
                if let Ok(ev) = res {
                    if matches!(ev.kind, EventKind::Create(_) | EventKind::Modify(_) | EventKind::Remove(_)) {
                        let _ = rt_tx.blocking_send(());
                    }
                }
            }) {
                Ok(w) => w,
                Err(err) => {
                    warn!("Unable to start file watcher: {err}");
                    return;
                }
            };
            if parent_buf.exists() {
                if let Err(err) = watcher.watch(&parent_buf, RecursiveMode::NonRecursive) {
                    warn!("Failed to watch {}: {err}", parent_buf.display());
                    return;
                }
            }
            loop {
                std::thread::sleep(Duration::from_secs(60));
            }
        });
    }

    tokio::spawn(async move {
        let mut last_run: HashMap<String, tokio::time::Instant> = HashMap::new();
        let mut tick = tokio::time::interval(Duration::from_secs(5));

        loop {
            tokio::select! {
                _ = tick.tick() => {}
                Some(_) = reload_rx.recv() => {
                    let reloaded = load_targets_from_file(&targets_file);
                    info!("Reloaded {} watch targets from {}", reloaded.len(), targets_file.display());
                    let mut guard = targets_store.write().await;
                    *guard = reloaded;
                }
            }

            let targets_snapshot = targets_store.read().await.clone();
            let now_inst = tokio::time::Instant::now();

            for target in targets_snapshot {
                let interval = Duration::from_secs(target.interval_secs.max(5));
                let due = last_run
                    .get(&target.name)
                    .map(|prev| now_inst.duration_since(*prev) >= interval)
                    .unwrap_or(true);

                if !due {
                    continue;
                }
                last_run.insert(target.name.clone(), now_inst);

                let resp = probe_target(&target, &trusted_certs_dir, default_timeout_secs).await;
                let is_ok = resp.status == "success";
                let now_utc = Utc::now();

                let target_labels = TargetLabels {
                    target: target.name.clone(),
                    kind: target.kind.clone(),
                };
                metrics
                    .target_latency_seconds
                    .get_or_create(&target_labels)
                    .observe(resp.latency_ms as f64 / 1000.0);

                metrics
                    .checks_total
                    .get_or_create(&CheckLabels {
                        target: target.name.clone(),
                        kind: target.kind.clone(),
                        result: resp.status.clone(),
                    })
                    .inc();

                if let Some(secs) = resp.details.as_ref().and_then(|d| d.tls_seconds_remaining) {
                    metrics
                        .tls_cert_expiry_seconds
                        .get_or_create(&CertLabels {
                            target: target.name.clone(),
                        })
                        .set(secs);
                }

                let mut statuses = status_store.write().await;
                let prev = statuses.get(&target.name).cloned();
                let consecutive_failures = if is_ok {
                    0
                } else {
                    prev.as_ref().map(|p| p.consecutive_failures + 1).unwrap_or(1)
                };

                let new_status = if is_ok {
                    "online".to_string()
                } else if consecutive_failures >= target.failure_threshold.max(1) {
                    "offline".to_string()
                } else {
                    "degraded".to_string()
                };

                metrics
                    .target_up
                    .get_or_create(&target_labels)
                    .set(if new_status == "online" { 1 } else { 0 });

                let last_transition_at = match &prev {
                    Some(p) if p.status == new_status => p.last_transition_at,
                    _ => now_utc,
                };

                debug!("Target '{}' status={} latency={}ms", target.name, new_status, resp.latency_ms);
                statuses.insert(
                    target.name.clone(),
                    TargetStatus {
                        name: target.name,
                        kind: target.kind,
                        status: new_status,
                        consecutive_failures,
                        latency_ms: resp.latency_ms,
                        last_checked_at: now_utc,
                        last_transition_at,
                        last_error: if is_ok { None } else { Some(resp.message) },
                    },
                );
            }
        }
    });
}
