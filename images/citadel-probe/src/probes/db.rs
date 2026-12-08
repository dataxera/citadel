// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use super::{ProbeDetails, ProbeResponse};
use crate::tls::{build_rustls_config, load_root_store};
use base64::Engine as _;
use mongodb::bson::doc;
use mongodb::options::{ClientOptions, Credential, ServerAddress, Tls, TlsOptions};
use mysql_async::prelude::Queryable;
use mysql_async::{OptsBuilder, SslOpts};
use reqwest::Certificate;
use serde::Deserialize;
use std::fs;
use std::path::Path;
use std::time::{Duration, Instant};
use tiberius::{AuthMethod, Client as MssqlClient, Config as MssqlConfig, EncryptionLevel};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::TcpStream;
use tokio::time::timeout;
use tokio_postgres::NoTls;
use tokio_postgres_rustls::MakeRustlsConnect;
use tokio_rustls::TlsConnector;
use tokio_util::compat::TokioAsyncWriteCompatExt;

#[derive(Debug, Deserialize)]
pub struct DbProbeRequest {
    pub engine: String,
    pub host: String,
    #[serde(default)]
    pub port: Option<u16>,
    #[serde(default)]
    pub database: Option<String>,
    #[serde(default)]
    pub schema_name: Option<String>,
    #[serde(default)]
    pub login: Option<String>,
    #[serde(default)]
    pub password: Option<String>,
    #[serde(default)]
    pub enable_ssl: bool,
    #[serde(default)]
    pub verify_ssl: bool,
    #[serde(default)]
    pub timeout_secs: Option<u64>,
}

/// Return the default TCP port for a supported database engine.
pub fn default_port_for_engine(engine: &str) -> Option<u16> {
    match engine {
        "postgresql" => Some(5432),
        "mysql" | "mariadb" => Some(3306),
        "trino" => Some(8080),
        "mssql" => Some(1433),
        "oracle" => Some(1521),
        "mongodb" => Some(27017),
        _ => None,
    }
}

/// Dispatch an authenticated/protocol-level database probe for the requested engine.
pub async fn run_db_probe(
    req: &DbProbeRequest,
    trusted_certs_dir: &Path,
    default_timeout_secs: u64,
) -> ProbeResponse {
    let start = Instant::now();
    let engine = req.engine.trim().to_ascii_lowercase();
    if engine.is_empty() {
        return ProbeResponse::error("Engine is required", 0, None);
    }
    let default_port = match default_port_for_engine(&engine) {
        Some(p) => p,
        None => {
            return ProbeResponse::error(
                format!("Unsupported database engine: {engine}"),
                0,
                None,
            );
        }
    };

    let host = req.host.trim();
    if host.is_empty() {
        return ProbeResponse::error("Host is required", 0, None);
    }

    let port = req.port.unwrap_or(default_port);
    if port == 0 {
        return ProbeResponse::error("Port must be between 1 and 65535", 0, None);
    }

    let timeout_dur = Duration::from_secs(req.timeout_secs.unwrap_or(default_timeout_secs));
    let outcome = match engine.as_str() {
        "postgresql" => probe_postgresql(req, host, port, trusted_certs_dir, timeout_dur).await,
        "mysql" | "mariadb" => {
            probe_mysql(&engine, req, host, port, trusted_certs_dir, timeout_dur).await
        }
        "trino" => probe_trino(req, host, port, trusted_certs_dir, timeout_dur).await,
        "mssql" => probe_mssql(req, host, port, timeout_dur).await,
        "oracle" => probe_oracle(req, host, port, trusted_certs_dir, timeout_dur).await,
        "mongodb" => probe_mongodb(req, host, port, timeout_dur).await,
        _ => Err((format!("Unsupported database engine: {engine}"), None)),
    };

    let latency_ms = start.elapsed().as_millis() as u64;
    match outcome {
        Ok((msg, details)) => ProbeResponse::success(msg, latency_ms, details),
        Err((msg, details)) => ProbeResponse::error(msg, latency_ms, details),
    }
}

async fn probe_postgresql(
    req: &DbProbeRequest,
    host: &str,
    port: u16,
    trusted_certs_dir: &Path,
    timeout_dur: Duration,
) -> Result<(String, Option<ProbeDetails>), (String, Option<ProbeDetails>)> {
    let mut cfg = tokio_postgres::Config::new();
    cfg.host(host);
    cfg.port(port);
    cfg.connect_timeout(timeout_dur);
    if let Some(user) = req.login.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        cfg.user(user);
    }
    if let Some(pass) = req.password.as_deref() {
        cfg.password(pass);
    }
    if let Some(db) = req.database.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        cfg.dbname(db);
    }

    let fut = async {
        if req.enable_ssl {
            let rustls_cfg = (*build_rustls_config(req.verify_ssl, trusted_certs_dir)).clone();
            let tls = MakeRustlsConnect::new(rustls_cfg);
            let (client, connection) = cfg
                .connect(tls)
                .await
                .map_err(|e| (format!("PostgreSQL connection failed: {e}"), None))?;
            tokio::spawn(async move {
                let _ = connection.await;
            });
            client
                .simple_query("SELECT 1")
                .await
                .map_err(|e| (format!("PostgreSQL query failed: {e}"), None))?;
        } else {
            let (client, connection) = cfg
                .connect(NoTls)
                .await
                .map_err(|e| (format!("PostgreSQL connection failed: {e}"), None))?;
            tokio::spawn(async move {
                let _ = connection.await;
            });
            client
                .simple_query("SELECT 1")
                .await
                .map_err(|e| (format!("PostgreSQL query failed: {e}"), None))?;
        }
        Ok::<(), (String, Option<ProbeDetails>)>(())
    };

    timeout(timeout_dur, fut)
        .await
        .map_err(|_| {
            (
                format!(
                    "PostgreSQL connection to {host}:{port} timed out after {}s",
                    timeout_dur.as_secs()
                ),
                None,
            )
        })??;

    Ok((
        format!("Successfully connected to postgresql at {host}:{port}"),
        None,
    ))
}

async fn probe_mysql(
    engine: &str,
    req: &DbProbeRequest,
    host: &str,
    port: u16,
    trusted_certs_dir: &Path,
    timeout_dur: Duration,
) -> Result<(String, Option<ProbeDetails>), (String, Option<ProbeDetails>)> {
    let mut opts = OptsBuilder::default()
        .ip_or_hostname(host)
        .tcp_port(port);

    if let Some(user) = req.login.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        opts = opts.user(Some(user));
    }
    if let Some(pass) = req.password.as_deref() {
        opts = opts.pass(Some(pass));
    }
    if let Some(db) = req.database.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        opts = opts.db_name(Some(db));
    }
    if req.enable_ssl {
        let mut ssl_opts = SslOpts::default()
            .with_danger_accept_invalid_certs(!req.verify_ssl)
            .with_danger_skip_domain_validation(!req.verify_ssl);
        if req.verify_ssl && trusted_certs_dir.exists() {
            let _ = load_root_store(trusted_certs_dir);
        }
        let _ = &mut ssl_opts;
        opts = opts.ssl_opts(Some(ssl_opts));
    }

    let pool = mysql_async::Pool::new(opts);
    let pool_clone = pool.clone();
    let fut = async move {
        let mut conn = pool_clone
            .get_conn()
            .await
            .map_err(|e| (format!("{engine} connection failed: {e}"), None))?;
        conn.query_drop("SELECT 1")
            .await
            .map_err(|e| (format!("{engine} query failed: {e}"), None))?;
        drop(conn);
        let _ = pool_clone.disconnect().await;
        Ok::<(), (String, Option<ProbeDetails>)>(())
    };

    match timeout(timeout_dur, fut).await {
        Ok(res) => res?,
        Err(_) => {
            let _ = pool.disconnect().await;
            return Err((
                format!(
                    "{engine} connection to {host}:{port} timed out after {}s",
                    timeout_dur.as_secs()
                ),
                None,
            ));
        }
    }

    Ok((
        format!("Successfully connected to {engine} at {host}:{port}"),
        None,
    ))
}

async fn probe_trino(
    req: &DbProbeRequest,
    host: &str,
    port: u16,
    trusted_certs_dir: &Path,
    timeout_dur: Duration,
) -> Result<(String, Option<ProbeDetails>), (String, Option<ProbeDetails>)> {
    let scheme = if req.enable_ssl { "https" } else { "http" };
    let url = format!("{scheme}://{host}:{port}/v1/statement");

    let mut builder = reqwest::Client::builder()
        .timeout(timeout_dur)
        .danger_accept_invalid_certs(!req.verify_ssl);

    if matches!(host, "localhost" | "127.0.0.1" | "::1") {
        builder = builder.no_proxy();
    }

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
    }

    let client = builder
        .build()
        .map_err(|e| (format!("Failed to build HTTP client for Trino: {e}"), None))?;

    let user = req
        .login
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("citadel");

    let mut request = client
        .post(&url)
        .header("X-Trino-User", user)
        .body("SELECT 1");

    if let Some(catalog) = req.database.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        request = request.header("X-Trino-Catalog", catalog);
    }
    if let Some(schema) = req.schema_name.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        request = request.header("X-Trino-Schema", schema);
    }
    if let (Some(u), Some(p)) = (
        req.login.as_deref().map(str::trim).filter(|s| !s.is_empty()),
        req.password.as_deref(),
    ) {
        let encoded = base64::engine::general_purpose::STANDARD.encode(format!("{u}:{p}"));
        request = request.header("Authorization", format!("Basic {encoded}"));
    }

    let resp = request
        .send()
        .await
        .map_err(|e| (format!("Trino request to {url} failed: {e}"), None))?;

    let status = resp.status();
    let details = ProbeDetails {
        http_status: Some(status.as_u16()),
        ..Default::default()
    };

    if status.as_u16() == 401 || status.as_u16() == 403 {
        return Err((
            format!("Trino authentication failed (HTTP {}) at {url}", status.as_u16()),
            Some(details),
        ));
    }
    if !status.is_success() {
        let body = resp.text().await.unwrap_or_default();
        return Err((
            format!("Trino returned HTTP {} at {url}: {body}", status.as_u16()),
            Some(details),
        ));
    }

    let body: serde_json::Value = resp
        .json()
        .await
        .map_err(|e| (format!("Invalid JSON response from Trino: {e}"), Some(details.clone())))?;

    if let Some(err) = body.get("error") {
        let msg = err
            .get("message")
            .and_then(|m| m.as_str())
            .unwrap_or("Unknown Trino query error");
        return Err((format!("Trino query error: {msg}"), Some(details)));
    }

    Ok((
        format!("Successfully connected to trino at {host}:{port}"),
        Some(details),
    ))
}

async fn probe_mssql(
    req: &DbProbeRequest,
    host: &str,
    port: u16,
    timeout_dur: Duration,
) -> Result<(String, Option<ProbeDetails>), (String, Option<ProbeDetails>)> {
    let mut config = MssqlConfig::new();
    config.host(host);
    config.port(port);

    if let Some(db) = req.database.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        config.database(db);
    }
    if let Some(user) = req.login.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        let pass = req.password.as_deref().unwrap_or("");
        config.authentication(AuthMethod::sql_server(user, pass));
    }
    if req.enable_ssl {
        config.encryption(EncryptionLevel::Required);
        if !req.verify_ssl {
            config.trust_cert();
        }
    } else {
        config.encryption(EncryptionLevel::NotSupported);
    }

    let addr = format!("{host}:{port}");
    let fut = async {
        let tcp = TcpStream::connect(&addr)
            .await
            .map_err(|e| (format!("MSSQL TCP connection to {addr} failed: {e}"), None))?;
        tcp.set_nodelay(true).ok();
        let mut client = MssqlClient::connect(config, tcp.compat_write())
            .await
            .map_err(|e| (format!("MSSQL connection failed: {e}"), None))?;
        client
            .simple_query("SELECT 1")
            .await
            .map_err(|e| (format!("MSSQL query failed: {e}"), None))?
            .into_results()
            .await
            .map_err(|e| (format!("MSSQL result error: {e}"), None))?;
        Ok::<(), (String, Option<ProbeDetails>)>(())
    };

    timeout(timeout_dur, fut)
        .await
        .map_err(|_| {
            (
                format!(
                    "MSSQL connection to {addr} timed out after {}s",
                    timeout_dur.as_secs()
                ),
                None,
            )
        })??;

    Ok((
        format!("Successfully connected to mssql at {host}:{port}"),
        None,
    ))
}

/// Build an Oracle TNS CONNECT packet for the given host, port, and service name.
pub fn build_tns_connect_packet(host: &str, port: u16, service_name: &str) -> Vec<u8> {
    let connect_data = format!(
        "(DESCRIPTION=(ADDRESS=(PROTOCOL=TCP)(HOST={host})(PORT={port}))(CONNECT_DATA=(SERVICE_NAME={service_name})))"
    );
    let data_bytes = connect_data.as_bytes();
    let header_len: u16 = 34;
    let total_len: u16 = header_len + (data_bytes.len() as u16);

    let mut pkt = Vec::with_capacity(total_len as usize);
    // 8-byte TNS packet header
    pkt.extend_from_slice(&total_len.to_be_bytes()); // Packet length
    pkt.extend_from_slice(&0u16.to_be_bytes()); // Packet checksum
    pkt.push(0x01); // Packet type: CONNECT
    pkt.push(0x00); // Reserved
    pkt.extend_from_slice(&0u16.to_be_bytes()); // Header checksum

    // 26-byte TNS CONNECT payload
    pkt.extend_from_slice(&313u16.to_be_bytes()); // Version (313)
    pkt.extend_from_slice(&300u16.to_be_bytes()); // Version compatible (300)
    pkt.extend_from_slice(&0u16.to_be_bytes()); // Service options
    pkt.extend_from_slice(&8192u16.to_be_bytes()); // SDU size
    pkt.extend_from_slice(&32767u16.to_be_bytes()); // Max TDU size
    pkt.extend_from_slice(&0x7f08u16.to_be_bytes()); // NT protocol characteristics
    pkt.extend_from_slice(&0u16.to_be_bytes()); // Line turnaround
    pkt.extend_from_slice(&1u16.to_be_bytes()); // Value of 1
    pkt.extend_from_slice(&(data_bytes.len() as u16).to_be_bytes()); // Connect data length
    pkt.extend_from_slice(&header_len.to_be_bytes()); // Connect data offset (34)
    pkt.extend_from_slice(&0u32.to_be_bytes()); // Max receivable data
    pkt.push(0x01); // Connect flags 0
    pkt.push(0x01); // Connect flags 1
    pkt.extend_from_slice(data_bytes);
    pkt
}

async fn probe_oracle(
    req: &DbProbeRequest,
    host: &str,
    port: u16,
    trusted_certs_dir: &Path,
    timeout_dur: Duration,
) -> Result<(String, Option<ProbeDetails>), (String, Option<ProbeDetails>)> {
    let service_name = req
        .database
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("ORCL");
    let pkt = build_tns_connect_packet(host, port, service_name);
    let addr = format!("{host}:{port}");

    let fut = async {
        let tcp = TcpStream::connect(&addr)
            .await
            .map_err(|e| (format!("Oracle TCP connection to {addr} failed: {e}"), None))?;

        let mut hdr = [0u8; 8];
        let mut extra = Vec::new();
        if req.enable_ssl {
            let tls_cfg = build_rustls_config(req.verify_ssl, trusted_certs_dir);
            let connector = TlsConnector::from(tls_cfg);
            let server_name = rustls::pki_types::ServerName::try_from(host.to_string())
                .map_err(|e| (format!("Invalid Oracle TLS server name '{host}': {e}"), None))?;
            let mut tls_stream = connector
                .connect(server_name, tcp)
                .await
                .map_err(|e| (format!("Oracle TLS handshake failed: {e}"), None))?;
            tls_stream
                .write_all(&pkt)
                .await
                .map_err(|e| (format!("Oracle TNS write failed: {e}"), None))?;
            tls_stream
                .read_exact(&mut hdr)
                .await
                .map_err(|e| (format!("Oracle TNS read failed: {e}"), None))?;
            let resp_len = u16::from_be_bytes([hdr[0], hdr[1]]) as usize;
            if resp_len > 8 && resp_len <= 4096 {
                extra.resize(resp_len - 8, 0);
                let _ = tls_stream.read_exact(&mut extra).await;
            }
        } else {
            let mut stream = tcp;
            stream
                .write_all(&pkt)
                .await
                .map_err(|e| (format!("Oracle TNS write failed: {e}"), None))?;
            stream
                .read_exact(&mut hdr)
                .await
                .map_err(|e| (format!("Oracle TNS read failed: {e}"), None))?;
            let resp_len = u16::from_be_bytes([hdr[0], hdr[1]]) as usize;
            if resp_len > 8 && resp_len <= 4096 {
                extra.resize(resp_len - 8, 0);
                let _ = stream.read_exact(&mut extra).await;
            }
        }

        let pkt_type = hdr[4];
        match pkt_type {
            0x02 | 0x05 | 0x0b => Ok(()), // ACCEPT, REDIRECT, RESEND
            0x04 => {
                let reason = String::from_utf8_lossy(&extra);
                Err((format!("Oracle TNS listener refused connection: {reason}"), None))
            }
            other => Err((
                format!("Unexpected Oracle TNS response packet type: 0x{other:02x}"),
                None,
            )),
        }
    };

    timeout(timeout_dur, fut)
        .await
        .map_err(|_| {
            (
                format!(
                    "Oracle TNS connection to {addr} timed out after {}s",
                    timeout_dur.as_secs()
                ),
                None,
            )
        })??;

    Ok((
        format!("Successfully connected to oracle at {host}:{port}"),
        None,
    ))
}

async fn probe_mongodb(
    req: &DbProbeRequest,
    host: &str,
    port: u16,
    timeout_dur: Duration,
) -> Result<(String, Option<ProbeDetails>), (String, Option<ProbeDetails>)> {
    let mut opts = ClientOptions::builder()
        .hosts(vec![ServerAddress::Tcp {
            host: host.to_string(),
            port: Some(port),
        }])
        .connect_timeout(timeout_dur)
        .server_selection_timeout(timeout_dur)
        .build();

    if let Some(user) = req.login.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        let cred = Credential::builder()
            .username(user.to_string())
            .password(req.password.clone())
            .source(
                req.database
                    .as_deref()
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(str::to_string),
            )
            .build();
        opts.credential = Some(cred);
    }

    if req.enable_ssl {
        let tls_opts = TlsOptions::builder()
            .allow_invalid_certificates(!req.verify_ssl)
            .build();
        opts.tls = Some(Tls::Enabled(tls_opts));
    }
    let client = mongodb::Client::with_options(opts)
        .map_err(|e| (format!("MongoDB client configuration failed: {e}"), None))?;

    let db_name = req
        .database
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("admin");

    timeout(
        timeout_dur,
        client.database(db_name).run_command(doc! { "ping": 1 }),
    )
    .await
    .map_err(|_| {
        (
            format!(
                "MongoDB connection to {host}:{port} timed out after {}s",
                timeout_dur.as_secs()
            ),
            None,
        )
    })?
    .map_err(|e| (format!("MongoDB ping failed: {e}"), None))?;

    Ok((
        format!("Successfully connected to mongodb at {host}:{port}"),
        None,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::{body::Body, extract::Request, http::StatusCode, routing::post, Router};
    use std::path::PathBuf;
    use tokio::net::TcpListener;

    fn base_req(engine: &str, host: &str, port: Option<u16>) -> DbProbeRequest {
        DbProbeRequest {
            engine: engine.to_string(),
            host: host.to_string(),
            port,
            database: None,
            schema_name: None,
            login: None,
            password: None,
            enable_ssl: false,
            verify_ssl: false,
            timeout_secs: Some(2),
        }
    }

    #[test]
    fn test_default_port_for_engine_all_seven_engines() {
        assert_eq!(default_port_for_engine("postgresql"), Some(5432));
        assert_eq!(default_port_for_engine("mysql"), Some(3306));
        assert_eq!(default_port_for_engine("mariadb"), Some(3306));
        assert_eq!(default_port_for_engine("trino"), Some(8080));
        assert_eq!(default_port_for_engine("mssql"), Some(1433));
        assert_eq!(default_port_for_engine("oracle"), Some(1521));
        assert_eq!(default_port_for_engine("mongodb"), Some(27017));
        assert_eq!(default_port_for_engine("unknown"), None);
    }

    #[tokio::test]
    async fn test_run_db_probe_validation_errors() {
        let certs = PathBuf::from("/nonexistent");

        let resp = run_db_probe(&base_req("", "localhost", None), &certs, 5).await;
        assert_eq!(resp.status, "error");
        assert!(resp.message.contains("Engine is required"));

        let resp = run_db_probe(&base_req("sqlite", "localhost", None), &certs, 5).await;
        assert_eq!(resp.status, "error");
        assert!(resp.message.contains("Unsupported database engine"));

        let resp = run_db_probe(&base_req("postgresql", "   ", None), &certs, 5).await;
        assert_eq!(resp.status, "error");
        assert!(resp.message.contains("Host is required"));

        let resp = run_db_probe(&base_req("postgresql", "localhost", Some(0)), &certs, 5).await;
        assert_eq!(resp.status, "error");
        assert!(resp.message.contains("Port must be between 1 and 65535"));
    }

    #[test]
    fn test_build_tns_connect_packet_structure() {
        let pkt = build_tns_connect_packet("oracle.internal", 1521, "FREEPDB1");
        let total_len = u16::from_be_bytes([pkt[0], pkt[1]]) as usize;
        assert_eq!(total_len, pkt.len());
        assert_eq!(pkt[4], 0x01); // TNS CONNECT
        let connect_off = u16::from_be_bytes([pkt[26], pkt[27]]);
        assert_eq!(connect_off, 34);
        let payload = String::from_utf8_lossy(&pkt[34..]);
        assert!(payload.contains("(HOST=oracle.internal)"));
        assert!(payload.contains("(PORT=1521)"));
        assert!(payload.contains("(SERVICE_NAME=FREEPDB1)"));
    }

    #[tokio::test]
    async fn test_probe_oracle_accept_and_refuse() {
        let certs = PathBuf::from("/nonexistent");

        // Case 1: TNS ACCEPT (0x02)
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tokio::spawn(async move {
            if let Ok((mut sock, _)) = listener.accept().await {
                let mut buf = [0u8; 512];
                let _ = sock.read(&mut buf).await;
                let accept_pkt: [u8; 8] = [0x00, 0x08, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00];
                let _ = sock.write_all(&accept_pkt).await;
            }
        });

        let mut req = base_req("oracle", "127.0.0.1", Some(port));
        req.database = Some("ORCLPDB1".to_string());
        let resp = run_db_probe(&req, &certs, 5).await;
        assert_eq!(resp.status, "success", "expected success: {}", resp.message);

        // Case 2: TNS REFUSE (0x04)
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tokio::spawn(async move {
            if let Ok((mut sock, _)) = listener.accept().await {
                let mut buf = [0u8; 512];
                let _ = sock.read(&mut buf).await;
                let reason = b"ORA-12514: TNS:listener does not currently know of service";
                let total_len = (8 + reason.len()) as u16;
                let mut refuse_pkt = Vec::with_capacity(total_len as usize);
                refuse_pkt.extend_from_slice(&total_len.to_be_bytes());
                refuse_pkt.extend_from_slice(&[0x00, 0x00, 0x04, 0x00, 0x00, 0x00]);
                refuse_pkt.extend_from_slice(reason);
                let _ = sock.write_all(&refuse_pkt).await;
            }
        });

        let req = base_req("oracle", "127.0.0.1", Some(port));
        let resp = run_db_probe(&req, &certs, 5).await;
        assert_eq!(resp.status, "error");
        assert!(resp.message.contains("ORA-12514"));
    }

    #[tokio::test]
    async fn test_probe_trino_http_success_auth_failure_and_query_error() {
        let certs = PathBuf::from("/nonexistent");

        let app = Router::new().route(
            "/v1/statement",
            post(|req: Request<Body>| async move {
                let user = req
                    .headers()
                    .get("X-Trino-User")
                    .and_then(|v| v.to_str().ok())
                    .unwrap_or("");
                let auth = req
                    .headers()
                    .get("Authorization")
                    .and_then(|v| v.to_str().ok())
                    .unwrap_or("");
                if user == "baduser" {
                    return (StatusCode::UNAUTHORIZED, "Unauthorized".to_string());
                }
                if user == "queryerr" {
                    return (
                        StatusCode::OK,
                        r#"{"error":{"message":"Catalog does not exist"}}"#.to_string(),
                    );
                }
                assert!(auth.starts_with("Basic "));
                (
                    StatusCode::OK,
                    r#"{"id":"20261208_001","stats":{"state":"FINISHED"}}"#.to_string(),
                )
            }),
        );

        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        tokio::spawn(async move {
            let _ = axum::serve(listener, app).await;
        });

        let mut ok_req = base_req("trino", "localhost", Some(port));
        ok_req.login = Some("alice".to_string());
        ok_req.password = Some("secret".to_string());
        ok_req.database = Some("hive".to_string());
        ok_req.schema_name = Some("default".to_string());
        let resp = run_db_probe(&ok_req, &certs, 5).await;
        assert_eq!(resp.status, "success", "expected success: {}", resp.message);
        assert_eq!(resp.details.as_ref().and_then(|d| d.http_status), Some(200));

        let mut auth_req = base_req("trino", "localhost", Some(port));
        auth_req.login = Some("baduser".to_string());
        let resp = run_db_probe(&auth_req, &certs, 5).await;
        assert_eq!(resp.status, "error");
        assert!(resp.message.contains("401"));

        let mut err_req = base_req("trino", "localhost", Some(port));
        err_req.login = Some("queryerr".to_string());
        let resp = run_db_probe(&err_req, &certs, 5).await;
        assert_eq!(resp.status, "error");
        assert!(resp.message.contains("Catalog does not exist"));
    }

    #[tokio::test]
    async fn test_probe_unreachable_engines_return_error() {
        let certs = PathBuf::from("/nonexistent");
        // Bind and immediately drop a listener to get an unused local port
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let closed_port = listener.local_addr().unwrap().port();
        drop(listener);

        for engine in ["postgresql", "mysql", "mariadb", "mssql", "mongodb"] {
            let mut req = base_req(engine, "127.0.0.1", Some(closed_port));
            req.timeout_secs = Some(1);
            let resp = run_db_probe(&req, &certs, 1).await;
            assert_eq!(
                resp.status, "error",
                "expected error for closed port on {engine}"
            );
        }
    }
}
