# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

from citadel.fw.argocd_drift import diff_argo_source, has_argo_source_drift


def test_diff_argo_source_returns_empty_when_matching():
    """diff_argo_source should return an empty list when live and expected sources match."""
    expected = {
        "repoURL": "https://charts.example.com/",
        "chart": "my-chart",
        "targetRevision": "1.2.3",
        "helm": {
            "values": "replicaCount: 2\nimage:\n  tag: v1.0\n",
        },
    }
    live_app = {
        "spec": {
            "source": {
                "repoURL": "https://charts.example.com",
                "chart": "my-chart",
                "targetRevision": "1.2.3",
                "helm": {
                    "valuesObject": {
                        "replicaCount": 2,
                        "image": {"tag": "v1.0"},
                    }
                },
            }
        }
    }

    assert has_argo_source_drift(expected, live_app) is False
    assert diff_argo_source(expected, live_app) == []


def test_diff_argo_source_detects_nested_values_and_top_level_changes():
    """diff_argo_source should pinpoint changed top-level fields and nested Helm value paths."""
    expected = {
        "repoURL": "https://charts.example.com",
        "chart": "my-chart",
        "targetRevision": "2.0.0",
        "helm": {
            "values": (
                "replicaCount: 3\n"
                "image:\n"
                "  repository: ghcr.io/example/app\n"
                "  tag: v2.0\n"
                "newFeature:\n"
                "  enabled: true\n"
            ),
        },
    }
    live_app = {
        "spec": {
            "source": {
                "repoURL": "https://charts.example.com",
                "chart": "my-chart",
                "targetRevision": "1.0.0",
                "helm": {
                    "values": (
                        "replicaCount: 1\n"
                        "image:\n"
                        "  repository: ghcr.io/example/app\n"
                        "  tag: v1.0\n"
                        "legacyFlag: false\n"
                    ),
                },
            }
        }
    }

    assert has_argo_source_drift(expected, live_app) is True
    changes = diff_argo_source(expected, live_app)

    by_path = {c["path"]: c for c in changes}
    assert by_path["targetRevision"] == {
        "path": "targetRevision",
        "change_type": "modified",
        "live": "1.0.0",
        "expected": "2.0.0",
    }
    assert by_path["values.replicaCount"] == {
        "path": "values.replicaCount",
        "change_type": "modified",
        "live": 1,
        "expected": 3,
    }
    assert by_path["values.image.tag"] == {
        "path": "values.image.tag",
        "change_type": "modified",
        "live": "v1.0",
        "expected": "v2.0",
    }
    assert by_path["values.newFeature"] == {
        "path": "values.newFeature",
        "change_type": "added",
        "live": None,
        "expected": {"enabled": True},
    }
    assert by_path["values.legacyFlag"] == {
        "path": "values.legacyFlag",
        "change_type": "removed",
        "live": False,
        "expected": None,
    }
    assert "values.image.repository" not in by_path


def test_diff_argo_source_redacts_sensitive_keys():
    """diff_argo_source should detect secret changes while redacting sensitive values."""
    expected = {
        "repoURL": "https://charts.example.com",
        "chart": "my-chart",
        "targetRevision": "1.0.0",
        "helm": {
            "values": "auth:\n  adminPassword: new-secret\n  clientSecret: sec-2\n  username: admin\n",
        },
    }
    live_app = {
        "spec": {
            "source": {
                "repoURL": "https://charts.example.com",
                "chart": "my-chart",
                "targetRevision": "1.0.0",
                "helm": {
                    "values": "auth:\n  adminPassword: old-secret\n  clientSecret: sec-1\n  username: admin\n",
                },
            }
        }
    }

    changes = diff_argo_source(expected, live_app)
    by_path = {c["path"]: c for c in changes}
    assert by_path["values.auth.adminPassword"] == {
        "path": "values.auth.adminPassword",
        "change_type": "modified",
        "live": "__REDACTED__",
        "expected": "__REDACTED__",
    }
    assert by_path["values.auth.clientSecret"] == {
        "path": "values.auth.clientSecret",
        "change_type": "modified",
        "live": "__REDACTED__",
        "expected": "__REDACTED__",
    }
    assert "values.auth.username" not in by_path


def test_diff_argo_source_handles_missing_inputs():
    """diff_argo_source should return an empty list when expected or live app is missing."""
    assert diff_argo_source(None, {"spec": {"source": {}}}) == []
    assert diff_argo_source({"chart": "foo"}, None) == []
    assert diff_argo_source({"chart": "foo"}, {"spec": {}}) == []
