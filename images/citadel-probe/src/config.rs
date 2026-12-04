// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use std::env;
use std::fs;
use std::path::PathBuf;

/// Runtime configuration for the citadel-probe agent.
#[derive(Debug, Clone)]
pub struct AgentConfig {
    /// Socket address to bind the HTTP server (e.g. "0.0.0.0:8080").
    pub listen_addr: String,
    /// Optional bearer token required for API endpoints (/api/v1/*).
    pub bearer_token: Option<String>,
    /// Directory containing project trusted CA certificates (.crt / .pem).
    pub trusted_certs_dir: PathBuf,
    /// Path to the declarative watch targets YAML file.
    pub targets_file: PathBuf,
    /// Default probe timeout in seconds when not specified per target.
    pub default_timeout_secs: u64,
}

impl AgentConfig {
    /// Load agent configuration from environment variables with sensible defaults.
    pub fn from_env() -> Self {
        let listen_addr =
            env::var("LISTEN_ADDR").unwrap_or_else(|_| "0.0.0.0:8080".to_string());

        let bearer_token = env::var("BEARER_TOKEN")
            .ok()
            .filter(|s| !s.trim().is_empty())
            .or_else(|| {
                env::var("BEARER_TOKEN_FILE")
                    .ok()
                    .and_then(|path| fs::read_to_string(path).ok())
                    .map(|s| s.trim().to_string())
                    .filter(|s| !s.is_empty())
            });

        let trusted_certs_dir = PathBuf::from(
            env::var("TRUSTED_CERTS_DIR")
                .unwrap_or_else(|_| "/etc/ssl/certs/citadel-trusted".to_string()),
        );

        let targets_file = PathBuf::from(
            env::var("TARGETS_FILE")
                .unwrap_or_else(|_| "/etc/citadel-probe/targets.yaml".to_string()),
        );

        let default_timeout_secs = env::var("DEFAULT_TIMEOUT_SECS")
            .ok()
            .and_then(|v| v.parse::<u64>().ok())
            .unwrap_or(5);

        Self {
            listen_addr,
            bearer_token,
            trusted_certs_dir,
            targets_file,
            default_timeout_secs,
        }
    }
}
