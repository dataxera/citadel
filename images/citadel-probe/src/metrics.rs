// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

use prometheus_client::encoding::text::encode;
use prometheus_client::encoding::EncodeLabelSet;
use prometheus_client::metrics::counter::Counter;
use prometheus_client::metrics::family::Family;
use prometheus_client::metrics::gauge::Gauge;
use prometheus_client::metrics::histogram::{exponential_buckets, Histogram};
use prometheus_client::registry::Registry;
use std::sync::atomic::AtomicI64;
use std::sync::Arc;

#[derive(Clone, Debug, Hash, PartialEq, Eq, EncodeLabelSet)]
pub struct TargetLabels {
    pub target: String,
    pub kind: String,
}

#[derive(Clone, Debug, Hash, PartialEq, Eq, EncodeLabelSet)]
pub struct CheckLabels {
    pub target: String,
    pub kind: String,
    pub result: String,
}

#[derive(Clone, Debug, Hash, PartialEq, Eq, EncodeLabelSet)]
pub struct CertLabels {
    pub target: String,
}

/// Prometheus metrics registry for watched targets and probe executions.
pub struct ProbeMetrics {
    registry: Registry,
    pub target_up: Family<TargetLabels, Gauge<i64, AtomicI64>>,
    pub target_latency_seconds: Family<TargetLabels, Histogram>,
    pub tls_cert_expiry_seconds: Family<CertLabels, Gauge<i64, AtomicI64>>,
    pub checks_total: Family<CheckLabels, Counter>,
}

impl ProbeMetrics {
    /// Initialize and register all Prometheus metrics.
    pub fn new() -> Arc<Self> {
        let mut registry = Registry::default();

        let target_up = Family::<TargetLabels, Gauge<i64, AtomicI64>>::default();
        let target_latency_seconds =
            Family::<TargetLabels, Histogram>::new_with_constructor(|| {
                Histogram::new(exponential_buckets(0.005, 2.0, 12))
            });
        let tls_cert_expiry_seconds = Family::<CertLabels, Gauge<i64, AtomicI64>>::default();
        let checks_total = Family::<CheckLabels, Counter>::default();

        registry.register(
            "citadel_probe_target_up",
            "Whether the watched target is currently reachable (1 = up, 0 = down)",
            target_up.clone(),
        );
        registry.register(
            "citadel_probe_target_latency_seconds",
            "Observed probe latency in seconds for watched targets",
            target_latency_seconds.clone(),
        );
        registry.register(
            "citadel_probe_tls_cert_expiry_seconds",
            "Seconds remaining until the target TLS certificate expires",
            tls_cert_expiry_seconds.clone(),
        );
        registry.register(
            "citadel_probe_checks_total",
            "Total number of probe checks executed by target and result",
            checks_total.clone(),
        );

        Arc::new(Self {
            registry,
            target_up,
            target_latency_seconds,
            tls_cert_expiry_seconds,
            checks_total,
        })
    }

    /// Render all metrics in Prometheus/OpenMetrics text exposition format.
    pub fn render(&self) -> String {
        let mut buf = String::new();
        let _ = encode(&mut buf, &self.registry);
        buf
    }
}
