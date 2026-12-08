// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

pub mod db;
pub mod dns;
pub mod http;
pub mod ldap;
pub mod s3;
pub mod smtp;
pub mod tcp;

use crate::tls::TlsCertInfo;
use serde::{Deserialize, Serialize};

/// Structured diagnostic details returned alongside a probe outcome.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ProbeDetails {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub dns_resolved_ips: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tls_verified: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tls_subject: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tls_issuer: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tls_expires_at: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub tls_seconds_remaining: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub http_status: Option<u16>,
}

impl ProbeDetails {
    /// Populate TLS fields from parsed X.509 certificate metadata.
    pub fn with_tls_info(mut self, verified: bool, cert: Option<TlsCertInfo>) -> Self {
        self.tls_verified = Some(verified);
        if let Some(info) = cert {
            self.tls_subject = Some(info.subject);
            self.tls_issuer = Some(info.issuer);
            self.tls_expires_at = Some(info.expires_at.to_rfc3339());
            self.tls_seconds_remaining = Some(info.seconds_remaining);
        }
        self
    }
}

/// Standard response payload returned by all /api/v1/probe/* endpoints.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProbeResponse {
    pub status: String,
    pub message: String,
    pub latency_ms: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub details: Option<ProbeDetails>,
}

impl ProbeResponse {
    /// Construct a successful probe response.
    pub fn success(message: impl Into<String>, latency_ms: u64, details: Option<ProbeDetails>) -> Self {
        Self {
            status: "success".to_string(),
            message: message.into(),
            latency_ms,
            details,
        }
    }

    /// Construct a failed probe response.
    pub fn error(message: impl Into<String>, latency_ms: u64, details: Option<ProbeDetails>) -> Self {
        Self {
            status: "error".to_string(),
            message: message.into(),
            latency_ms,
            details,
        }
    }
}
