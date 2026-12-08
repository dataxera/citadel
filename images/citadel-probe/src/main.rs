// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

mod auth;
mod config;
mod metrics;
mod probes;
mod scheduler;
mod tls;

use auth::{bearer_auth, AuthState};
use axum::{
    extract::State,
    http::{header, StatusCode},
    middleware,
    response::IntoResponse,
    routing::{get, post, put},
    Json, Router,
};
use config::AgentConfig;
use metrics::ProbeMetrics;
use probes::db::{run_db_probe, DbProbeRequest};
use probes::dns::{run_dns_probe, DnsProbeRequest};
use probes::http::{run_http_probe, HttpProbeRequest};
use probes::ldap::{run_ldap_probe, LdapProbeRequest};
use probes::s3::{run_s3_probe, S3ProbeRequest};
use probes::smtp::{run_smtp_probe, SmtpProbeRequest};
use probes::tcp::{run_tcp_probe, TcpProbeRequest};
use scheduler::{spawn_scheduler, StatusStore, TargetConfig, TargetList, TargetStatus};
use serde::Deserialize;
use serde_json::json;
use std::collections::HashMap;
use std::sync::Arc;
use tokio::net::TcpListener;
use tokio::signal;
use tokio::sync::RwLock;
use tower_http::trace::TraceLayer;
use tracing::info;
use tracing_subscriber::{layer::SubscriberExt, util::SubscriberInitExt, EnvFilter};

#[derive(Clone)]
struct AppState {
    config: AgentConfig,
    metrics: Arc<ProbeMetrics>,
    targets: TargetList,
    statuses: StatusStore,
}

#[derive(Deserialize)]
struct UpdateTargetsRequest {
    targets: Vec<TargetConfig>,
}

async fn healthz() -> impl IntoResponse {
    Json(json!({ "status": "ok" }))
}

async fn metrics_handler(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    let body = state.metrics.render();
    (
        StatusCode::OK,
        [(
            header::CONTENT_TYPE,
            "application/openmetrics-text; version=1.0.0; charset=utf-8",
        )],
        body,
    )
}

async fn status_handler(State(state): State<Arc<AppState>>) -> impl IntoResponse {
    let statuses: HashMap<String, TargetStatus> = state.statuses.read().await.clone();
    let total = statuses.len();
    let online = statuses.values().filter(|s| s.status == "online").count();
    let offline = statuses.values().filter(|s| s.status == "offline").count();
    let degraded = statuses.values().filter(|s| s.status == "degraded").count();

    Json(json!({
        "status": "ok",
        "summary": {
            "total": total,
            "online": online,
            "degraded": degraded,
            "offline": offline
        },
        "targets": statuses
    }))
}

async fn update_targets_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<UpdateTargetsRequest>,
) -> impl IntoResponse {
    let count = payload.targets.len();
    {
        let mut guard = state.targets.write().await;
        *guard = payload.targets;
    }
    Json(json!({
        "status": "success",
        "message": format!("Updated {count} watch targets")
    }))
}

async fn probe_smtp_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<SmtpProbeRequest>,
) -> impl IntoResponse {
    let resp = run_smtp_probe(
        &payload,
        &state.config.trusted_certs_dir,
        state.config.default_timeout_secs,
    )
    .await;
    Json(resp)
}

async fn probe_ldap_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<LdapProbeRequest>,
) -> impl IntoResponse {
    let resp = run_ldap_probe(
        &payload,
        &state.config.trusted_certs_dir,
        state.config.default_timeout_secs,
    )
    .await;
    Json(resp)
}

async fn probe_tcp_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<TcpProbeRequest>,
) -> impl IntoResponse {
    let resp = run_tcp_probe(
        &payload,
        &state.config.trusted_certs_dir,
        state.config.default_timeout_secs,
    )
    .await;
    Json(resp)
}

async fn probe_http_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<HttpProbeRequest>,
) -> impl IntoResponse {
    let resp = run_http_probe(
        &payload,
        &state.config.trusted_certs_dir,
        state.config.default_timeout_secs,
    )
    .await;
    Json(resp)
}

async fn probe_dns_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<DnsProbeRequest>,
) -> impl IntoResponse {
    let resp = run_dns_probe(&payload, state.config.default_timeout_secs).await;
    Json(resp)
}

async fn probe_s3_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<S3ProbeRequest>,
) -> impl IntoResponse {
    let resp = run_s3_probe(
        &payload,
        &state.config.trusted_certs_dir,
        state.config.default_timeout_secs,
    )
    .await;
    Json(resp)
}

async fn probe_db_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<DbProbeRequest>,
) -> impl IntoResponse {
    let resp = run_db_probe(
        &payload,
        &state.config.trusted_certs_dir,
        state.config.default_timeout_secs,
    )
    .await;
    Json(resp)
}

fn build_router(state: Arc<AppState>, auth_state: Arc<AuthState>) -> Router {
    let protected = Router::new()
        .route("/api/v1/status", get(status_handler))
        .route("/api/v1/targets", put(update_targets_handler))
        .route("/api/v1/probe/smtp", post(probe_smtp_handler))
        .route("/api/v1/probe/ldap", post(probe_ldap_handler))
        .route("/api/v1/probe/tcp", post(probe_tcp_handler))
        .route("/api/v1/probe/http", post(probe_http_handler))
        .route("/api/v1/probe/dns", post(probe_dns_handler))
        .route("/api/v1/probe/s3", post(probe_s3_handler))
        .route("/api/v1/probe/db", post(probe_db_handler))
        .route_layer(middleware::from_fn_with_state(auth_state, bearer_auth));

    Router::new()
        .route("/healthz", get(healthz))
        .route("/metrics", get(metrics_handler))
        .merge(protected)
        .layer(TraceLayer::new_for_http())
        .with_state(state)
}

async fn shutdown_signal() {
    let ctrl_c = async {
        let _ = signal::ctrl_c().await;
    };
    #[cfg(unix)]
    let terminate = async {
        if let Ok(mut sig) = signal::unix::signal(signal::unix::SignalKind::terminate()) {
            sig.recv().await;
        }
    };
    #[cfg(not(unix))]
    let terminate = std::future::pending::<()>();

    tokio::select! {
        _ = ctrl_c => {},
        _ = terminate => {},
    }
    info!("Shutdown signal received");
}

#[tokio::main]
async fn main() {
    tracing_subscriber::registry()
        .with(EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")))
        .with(tracing_subscriber::fmt::layer())
        .init();

    let cfg = AgentConfig::from_env();
    let metrics = ProbeMetrics::new();
    let targets: TargetList = Arc::new(RwLock::new(Vec::new()));
    let statuses: StatusStore = Arc::new(RwLock::new(HashMap::new()));

    spawn_scheduler(
        cfg.targets_file.clone(),
        cfg.trusted_certs_dir.clone(),
        cfg.default_timeout_secs,
        targets.clone(),
        statuses.clone(),
        metrics.clone(),
    );

    let auth_state = Arc::new(AuthState {
        expected_token: cfg.bearer_token.clone(),
    });
    let app_state = Arc::new(AppState {
        config: cfg.clone(),
        metrics,
        targets,
        statuses,
    });

    let router = build_router(app_state, auth_state);
    let listener = TcpListener::bind(&cfg.listen_addr)
        .await
        .expect("Failed to bind listen address");

    info!("citadel-probe listening on {}", cfg.listen_addr);
    axum::serve(listener, router)
        .with_graceful_shutdown(shutdown_signal())
        .await
        .expect("HTTP server error");
}
