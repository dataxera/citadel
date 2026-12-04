// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use chrono::{DateTime, Utc};
use rustls::client::danger::{HandshakeSignatureValid, ServerCertVerified, ServerCertVerifier};
use rustls::pki_types::{CertificateDer, ServerName, UnixTime};
use rustls::{ClientConfig, DigitallySignedStruct, RootCertStore, SignatureScheme};
use std::fs::{self, File};
use std::io::BufReader;
use std::path::Path;
use std::sync::Arc;
use tracing::{debug, warn};
use x509_parser::prelude::*;

/// Extracted metadata from a peer X.509 certificate.
#[derive(Debug, Clone, serde::Serialize)]
pub struct TlsCertInfo {
    pub subject: String,
    pub issuer: String,
    pub expires_at: DateTime<Utc>,
    pub seconds_remaining: i64,
}

/// Load system root certificates plus any .crt/.pem files in `trusted_certs_dir`.
pub fn load_root_store(trusted_certs_dir: &Path) -> RootCertStore {
    let mut store = RootCertStore::empty();

    let native_result = rustls_native_certs::load_native_certs();
    for cert in native_result.certs {
        if let Err(err) = store.add(cert) {
            debug!("Skipping native root cert: {err}");
        }
    }
    for err in native_result.errors {
        debug!("Native cert load warning: {err}");
    }

    if trusted_certs_dir.exists() {
        if let Ok(entries) = fs::read_dir(trusted_certs_dir) {
            for entry in entries.flatten() {
                let path = entry.path();
                if !path.is_file() {
                    continue;
                }
                let ext = path
                    .extension()
                    .and_then(|e| e.to_str())
                    .map(|s| s.to_ascii_lowercase())
                    .unwrap_or_default();
                if !matches!(ext.as_str(), "crt" | "pem" | "cer") {
                    continue;
                }
                if let Ok(file) = File::open(&path) {
                    let mut reader = BufReader::new(file);
                    let certs = rustls_pemfile::certs(&mut reader);
                    for cert_res in certs {
                        match cert_res {
                            Ok(cert) => {
                                if let Err(err) = store.add(cert) {
                                    warn!("Failed to add trusted cert {}: {err}", path.display());
                                }
                            }
                            Err(err) => {
                                warn!("Failed to parse PEM cert {}: {err}", path.display());
                            }
                        }
                    }
                }
            }
        }
    }

    store
}

/// Build a `rustls::ClientConfig` honoring `verify_ssl` and mounted project CAs.
pub fn build_rustls_config(verify_ssl: bool, trusted_certs_dir: &Path) -> Arc<ClientConfig> {
    if verify_ssl {
        let store = load_root_store(trusted_certs_dir);
        Arc::new(
            ClientConfig::builder()
                .with_root_certificates(store)
                .with_no_client_auth(),
        )
    } else {
        Arc::new(
            ClientConfig::builder()
                .dangerous()
                .with_custom_certificate_verifier(Arc::new(InsecureNoVerifier))
                .with_no_client_auth(),
        )
    }
}

/// Parse leaf X.509 certificate metadata from DER bytes.
pub fn parse_leaf_cert(der: &[u8]) -> Option<TlsCertInfo> {
    let (_, cert) = X509Certificate::from_der(der).ok()?;
    let subject = cert.subject().to_string();
    let issuer = cert.issuer().to_string();
    let not_after_ts = cert.validity().not_after.timestamp();
    let expires_at = DateTime::from_timestamp(not_after_ts, 0)?;
    let seconds_remaining = (expires_at - Utc::now()).num_seconds();

    Some(TlsCertInfo {
        subject,
        issuer,
        expires_at,
        seconds_remaining,
    })
}

#[derive(Debug)]
struct InsecureNoVerifier;

impl ServerCertVerifier for InsecureNoVerifier {
    fn verify_server_cert(
        &self,
        _end_entity: &CertificateDer<'_>,
        _intermediates: &[CertificateDer<'_>],
        _server_name: &ServerName<'_>,
        _ocsp_response: &[u8],
        _now: UnixTime,
    ) -> Result<ServerCertVerified, rustls::Error> {
        Ok(ServerCertVerified::assertion())
    }

    fn verify_tls12_signature(
        &self,
        _message: &[u8],
        _cert: &CertificateDer<'_>,
        _dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        Ok(HandshakeSignatureValid::assertion())
    }

    fn verify_tls13_signature(
        &self,
        _message: &[u8],
        _cert: &CertificateDer<'_>,
        _dss: &DigitallySignedStruct,
    ) -> Result<HandshakeSignatureValid, rustls::Error> {
        Ok(HandshakeSignatureValid::assertion())
    }

    fn supported_verify_schemes(&self) -> Vec<SignatureScheme> {
        vec![
            SignatureScheme::RSA_PKCS1_SHA256,
            SignatureScheme::RSA_PKCS1_SHA384,
            SignatureScheme::RSA_PKCS1_SHA512,
            SignatureScheme::ECDSA_NISTP256_SHA256,
            SignatureScheme::ECDSA_NISTP384_SHA384,
            SignatureScheme::RSA_PSS_SHA256,
            SignatureScheme::RSA_PSS_SHA384,
            SignatureScheme::RSA_PSS_SHA512,
            SignatureScheme::ED25519,
        ]
    }
}
