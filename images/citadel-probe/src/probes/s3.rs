// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use super::{ProbeDetails, ProbeResponse};
use crate::tls::load_root_store;
use chrono::{DateTime, Utc};
use hmac::{Hmac, Mac};
use reqwest::Certificate;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::fs;
use std::path::Path;
use std::time::{Duration, Instant};
use url::Url;

type HmacSha256 = Hmac<Sha256>;

const EMPTY_PAYLOAD_SHA256: &str =
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";

#[derive(Debug, Deserialize)]
pub struct S3ProbeRequest {
    pub region: String,
    pub access_key: String,
    #[serde(default)]
    pub secret_key: Option<String>,
    #[serde(default)]
    pub endpoint_url: Option<String>,
    #[serde(default = "default_true")]
    pub verify_ssl: bool,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

fn default_true() -> bool {
    true
}

fn sha256_hex(data: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(data);
    hex::encode(hasher.finalize())
}

fn hmac_sha256(key: &[u8], data: &[u8]) -> Vec<u8> {
    let mut mac = HmacSha256::new_from_slice(key).expect("HMAC accepts any key size");
    mac.update(data);
    mac.finalize().into_bytes().to_vec()
}

/// Build the target S3 URL from an optional custom endpoint and AWS region.
pub fn resolve_s3_target_url(region: &str, endpoint_url: Option<&str>) -> Result<Url, String> {
    let raw = match endpoint_url.map(str::trim).filter(|s| !s.is_empty()) {
        Some(ep) => ep.to_string(),
        None => format!("https://s3.{}.amazonaws.com", region.trim()),
    };
    let mut parsed = Url::parse(&raw).map_err(|e| format!("Invalid S3 endpoint URL '{raw}': {e}"))?;
    if parsed.path().is_empty() {
        parsed.set_path("/");
    }
    Ok(parsed)
}

/// Compute AWS Signature Version 4 headers for a GET ListBuckets request.
pub fn build_sigv4_headers(
    url: &Url,
    region: &str,
    access_key: &str,
    secret_key: &str,
    now: DateTime<Utc>,
) -> (String, String, String) {
    let amz_date = now.format("%Y%m%dT%H%M%SZ").to_string();
    let date_stamp = now.format("%Y%m%d").to_string();

    let host = match url.port() {
        Some(port) => format!("{}:{port}", url.host_str().unwrap_or_default()),
        None => url.host_str().unwrap_or_default().to_string(),
    };
    let canonical_uri = if url.path().is_empty() { "/" } else { url.path() };
    let canonical_query = url.query().unwrap_or("");

    let canonical_headers = format!(
        "host:{host}\nx-amz-content-sha256:{EMPTY_PAYLOAD_SHA256}\nx-amz-date:{amz_date}\n"
    );
    let signed_headers = "host;x-amz-content-sha256;x-amz-date";

    let canonical_request = format!(
        "GET\n{canonical_uri}\n{canonical_query}\n{canonical_headers}\n{signed_headers}\n{EMPTY_PAYLOAD_SHA256}"
    );

    let credential_scope = format!("{date_stamp}/{region}/s3/aws4_request");
    let string_to_sign = format!(
        "AWS4-HMAC-SHA256\n{amz_date}\n{credential_scope}\n{}",
        sha256_hex(canonical_request.as_bytes())
    );

    let k_secret = format!("AWS4{secret_key}");
    let k_date = hmac_sha256(k_secret.as_bytes(), date_stamp.as_bytes());
    let k_region = hmac_sha256(&k_date, region.as_bytes());
    let k_service = hmac_sha256(&k_region, b"s3");
    let k_signing = hmac_sha256(&k_service, b"aws4_request");
    let signature = hex::encode(hmac_sha256(&k_signing, string_to_sign.as_bytes()));

    let authorization = format!(
        "AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, SignedHeaders={signed_headers}, Signature={signature}"
    );

    (amz_date, host, authorization)
}

/// Perform an authenticated S3 ListBuckets connectivity probe using AWS SigV4.
pub async fn run_s3_probe(
    req: &S3ProbeRequest,
    trusted_certs_dir: &Path,
    default_timeout_secs: u64,
) -> ProbeResponse {
    let start = Instant::now();
    let region = req.region.trim();
    if region.is_empty() {
        return ProbeResponse::error("Region is required", 0, None);
    }
    let access_key = req.access_key.trim();
    if access_key.is_empty() {
        return ProbeResponse::error("Access key is required", 0, None);
    }
    let secret_key = req.secret_key.as_deref().unwrap_or("");
    if secret_key.is_empty() {
        return ProbeResponse::error("Secret key is required for in-cluster S3 probe", 0, None);
    }

    let url = match resolve_s3_target_url(region, req.endpoint_url.as_deref()) {
        Ok(u) => u,
        Err(msg) => return ProbeResponse::error(msg, 0, None),
    };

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
        let _ = load_root_store(trusted_certs_dir);
    }

    let client = match builder.build() {
        Ok(c) => c,
        Err(err) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            return ProbeResponse::error(
                format!("Failed to build HTTP client: {err}"),
                latency_ms,
                None,
            );
        }
    };

    let (amz_date, host, authorization) =
        build_sigv4_headers(&url, region, access_key, secret_key, Utc::now());

    let request = client
        .get(url.clone())
        .header("host", host)
        .header("x-amz-date", amz_date)
        .header("x-amz-content-sha256", EMPTY_PAYLOAD_SHA256)
        .header("authorization", authorization);

    match request.send().await {
        Ok(resp) => {
            let status_code = resp.status().as_u16();
            let latency_ms = start.elapsed().as_millis() as u64;
            let details = ProbeDetails {
                http_status: Some(status_code),
                tls_verified: Some(req.verify_ssl),
                ..Default::default()
            };

            if (200..300).contains(&status_code) {
                ProbeResponse::success(
                    format!("Successfully connected to S3 in region '{region}'"),
                    latency_ms,
                    Some(details),
                )
            } else if status_code == 403 {
                ProbeResponse::error(
                    format!("Access denied (HTTP 403) connecting to S3 at '{url}'"),
                    latency_ms,
                    Some(details),
                )
            } else {
                ProbeResponse::error(
                    format!("S3 connection to '{url}' failed with HTTP {status_code}"),
                    latency_ms,
                    Some(details),
                )
            }
        }
        Err(err) => {
            let latency_ms = start.elapsed().as_millis() as u64;
            ProbeResponse::error(format!("S3 request to '{url}' failed: {err}"), latency_ms, None)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::TimeZone;

    #[test]
    fn test_resolve_s3_target_url_defaults_to_aws() {
        let url = resolve_s3_target_url("us-east-1", None).unwrap();
        assert_eq!(url.as_str(), "https://s3.us-east-1.amazonaws.com/");
    }

    #[test]
    fn test_resolve_s3_target_url_uses_custom_endpoint() {
        let url = resolve_s3_target_url("us-east-1", Some("https://minio.internal:9000")).unwrap();
        assert_eq!(url.as_str(), "https://minio.internal:9000/");
    }

    #[test]
    fn test_build_sigv4_headers_deterministic() {
        let url = Url::parse("https://s3.us-east-1.amazonaws.com/").unwrap();
        let dt = Utc.with_ymd_and_hms(2026, 1, 2, 3, 4, 5).unwrap();
        let (amz_date, host, auth) = build_sigv4_headers(
            &url,
            "us-east-1",
            "AKIAIOSFODNN7EXAMPLE",
            "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            dt,
        );
        assert_eq!(amz_date, "20260102T030405Z");
        assert_eq!(host, "s3.us-east-1.amazonaws.com");
        assert!(auth.starts_with(
            "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20260102/us-east-1/s3/aws4_request, SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature="
        ));
        assert_eq!(auth.split("Signature=").nth(1).unwrap().len(), 64);
    }
}
