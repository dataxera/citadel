# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from citadel.fw.k8s_metrics import (
    find_alertmanager_service,
    find_prometheus_service,
    proxy_json_get,
    query_metrics_api_pod_usage,
    query_prometheus_pod_usage,
    query_prometheus_volume_stats,
)


def test_proxy_json_get_uses_object_response_type():
    """Ensure proxy_json_get uses response_type='object' so ApiClient does not stringify JSON with single quotes."""
    k8s_client = MagicMock()
    k8s_client.call_api.return_value = {"status": "success", "data": {"result": []}}

    result = proxy_json_get(
        k8s_client,
        namespace="monitoring",
        svc_name="prom",
        port=9090,
        subpath="/api/v1/query",
        query_params=[("query", "up")],
    )

    assert result == {"status": "success", "data": {"result": []}}
    call_kwargs = k8s_client.call_api.call_args.kwargs
    assert call_kwargs["response_type"] == "object"
    assert call_kwargs["auth_settings"] == ["BearerToken"]
    assert call_kwargs["_return_http_data_only"] is True


def test_find_prometheus_and_alertmanager_services():
    """Verify service discovery locates Prometheus and Alertmanager ports."""
    core_v1 = MagicMock()
    core_v1.list_service_for_all_namespaces.return_value = SimpleNamespace(
        items=[
            SimpleNamespace(
                metadata=SimpleNamespace(namespace="monitoring", name="prom-svc"),
                spec=SimpleNamespace(ports=[SimpleNamespace(name="http-web", port=9090)]),
            )
        ]
    )
    assert find_prometheus_service(core_v1) == ("monitoring", "prom-svc", 9090)

    core_v1.list_service_for_all_namespaces.return_value = SimpleNamespace(
        items=[
            SimpleNamespace(
                metadata=SimpleNamespace(namespace="monitoring", name="am-svc"),
                spec=SimpleNamespace(ports=[SimpleNamespace(name="http-web", port=9093)]),
            )
        ]
    )
    assert find_alertmanager_service(core_v1) == ("monitoring", "am-svc", 9093)


def test_query_prometheus_volume_stats_with_namespace_filter():
    """Verify query_prometheus_volume_stats scopes PromQL to namespace when provided."""
    core_v1 = MagicMock()
    k8s_client = MagicMock()
    prom_info = ("monitoring", "prom-svc", 9090)

    seen_queries = []

    def _mock_call_api(_path, _method, **kwargs):
        assert kwargs.get("response_type") == "object"
        q = dict(kwargs.get("query_params") or []).get("query", "")
        seen_queries.append(q)
        if "used_bytes" in q:
            return {
                "data": {
                    "result": [
                        {
                            "metric": {"namespace": "proj-1", "persistentvolumeclaim": "pg-1"},
                            "value": [1700000000, str(2 * 1024**3)],
                        }
                    ]
                }
            }
        return {"data": {"result": []}}

    k8s_client.call_api.side_effect = _mock_call_api

    stats = query_prometheus_volume_stats(
        core_v1, k8s_client, namespace="proj-1", prom_info=prom_info
    )
    assert any('namespace="proj-1"' in q for q in seen_queries)
    assert stats[("proj-1", "pg-1")]["used_bytes"] == pytest.approx(2 * 1024**3)


def test_query_prometheus_pod_usage_and_metrics_fallback():
    """Verify pod CPU/RAM queries from Prometheus and metrics.k8s.io fallback."""
    k8s_client = MagicMock()
    k8s_client.call_api.side_effect = lambda _p, _m, **kw: (
        {"data": {"result": [{"metric": {"pod": "p1"}, "value": [1, "0.25"]}]}}
        if "cpu" in dict(kw.get("query_params") or []).get("query", "")
        else {"data": {"result": [{"metric": {"pod": "p1"}, "value": [1, str(1024**3)]}]}}
    )
    cpu, mem = query_prometheus_pod_usage(
        k8s_client, ("monitoring", "prom", 9090), "ns", {"p1"}
    )
    assert cpu == {"p1": pytest.approx(0.25)}
    assert mem == {"p1": pytest.approx(1.0)}

    custom_api = MagicMock()
    custom_api.list_namespaced_custom_object.return_value = {
        "items": [
            {
                "metadata": {"name": "p1"},
                "containers": [{"usage": {"cpu": "500m", "memory": "1Gi"}}],
            }
        ]
    }
    cpu_fb, mem_fb = query_metrics_api_pod_usage(
        custom_api, "ns", {"p1"}, lambda _v: 0.5, lambda _v: 1.0
    )
    assert cpu_fb == {"p1": pytest.approx(0.5)}
    assert mem_fb == {"p1": pytest.approx(1.0)}
