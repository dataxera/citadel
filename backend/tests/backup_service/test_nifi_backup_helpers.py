# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import base64
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import MagicMock, patch

import pytest

from citadel.backup_service.nifi.backup_helpers import (
    archive_key,
    delete_s3_nifi_backup_and_manifest,
    exec_read_nifi_files_in_pod,
    find_all_nifi_pods,
    find_ready_nifi_pod,
    flow_backup_prefix,
    list_all_repo_nifi_manifests,
    manifest_key,
    manifest_prefix,
    prune_expired_scheduled_backups,
    validate_backup_id,
)
from citadel.backup_service.nifi.model import (
    retention_to_timedelta,
    validate_retention_policy,
)


def test_validate_retention_policy_and_timedelta():
    """Valid duration strings parse into timedeltas; invalid strings raise ValueError."""
    assert validate_retention_policy("24h") == "24h"
    assert validate_retention_policy(" 7D ") == "7d"
    assert validate_retention_policy("30d") == "30d"
    assert validate_retention_policy("4w") == "4w"
    assert validate_retention_policy(None, allow_none=True) is None
    assert retention_to_timedelta("24h") == timedelta(hours=24)
    assert retention_to_timedelta("7d") == timedelta(days=7)
    assert retention_to_timedelta("4w") == timedelta(weeks=4)

    for bad in ("0d", "-1d", "30m", "abc", "", "10y"):
        with pytest.raises(ValueError):
            validate_retention_policy(bad)


def test_validate_backup_id_and_s3_keys():
    """Backup ID validator rejects traversal/special chars and builds canonical S3 keys."""
    assert validate_backup_id("manual-20261229-120000") == "manual-20261229-120000"
    assert manifest_prefix("backups", "nifi-prod") == "backups/nifi-manifests/nifi-prod/"
    assert manifest_key("backups/", "nifi-prod", "bkp-1") == "backups/nifi-manifests/nifi-prod/bkp-1.json"
    assert flow_backup_prefix("backups", "nifi-prod", "bkp-1") == "backups/nifi-flows/nifi-prod/bkp-1/"
    assert archive_key("backups", "nifi-prod", "bkp-1") == "backups/nifi-flows/nifi-prod/bkp-1/nifi-backup.tar.gz"

    for bad in ("", "../bad", "a/b", "-starts-with-dash", "has spaces"):
        with pytest.raises(ValueError):
            validate_backup_id(bad)


def test_list_and_delete_s3_nifi_manifests():
    """S3 manifest listing parses JSON payloads and deletion removes archive objects and manifest."""
    sample = {"backup_id": "bkp-1", "cluster_name": "nifi-prod", "status": "completed"}

    class _FakeBody:
        def __init__(self, data: bytes):
            self._data = data

        def read(self) -> bytes:
            return self._data

    s3 = MagicMock()
    paginator = MagicMock()
    paginator.paginate.return_value = [
        {"Contents": [{"Key": "backups/nifi-manifests/nifi-prod/bkp-1.json"}]}
    ]
    s3.get_paginator.return_value = paginator
    s3.get_object.return_value = {"Body": _FakeBody(json.dumps(sample).encode("utf-8"))}

    items = list_all_repo_nifi_manifests(s3, "my-bucket", "backups")
    assert len(items) == 1
    assert items[0]["backup_id"] == "bkp-1"

    with patch(
        "citadel.backup_service.nifi.backup_helpers.delete_s3_prefix_safely",
        return_value=1,
    ) as mock_del_prefix:
        res = delete_s3_nifi_backup_and_manifest(
            s3, "my-bucket", "backups", "nifi-prod", "bkp-1"
        )
    assert res == {"deleted_flow_objects": 1, "deleted_manifests": 1}
    mock_del_prefix.assert_called_once()
    s3.delete_object.assert_called_once_with(
        Bucket="my-bucket", Key="backups/nifi-manifests/nifi-prod/bkp-1.json"
    )


def test_prune_expired_scheduled_backups():
    """Retention pruning removes only expired scheduled backups and skips manual/fresh ones."""
    now = datetime.now(tz=timezone.utc)
    manifests = [
        {
            "backup_id": "sched-old",
            "cluster_name": "nifi-prod",
            "trigger_type": "scheduled",
            "completed_at": (now - timedelta(days=10)).isoformat(),
        },
        {
            "backup_id": "manual-old",
            "cluster_name": "nifi-prod",
            "trigger_type": "manual",
            "completed_at": (now - timedelta(days=10)).isoformat(),
        },
        {
            "backup_id": "sched-fresh",
            "cluster_name": "nifi-prod",
            "trigger_type": "scheduled",
            "completed_at": (now - timedelta(days=1)).isoformat(),
        },
    ]
    with patch(
        "citadel.backup_service.nifi.backup_helpers.list_all_repo_nifi_manifests",
        return_value=manifests,
    ), patch(
        "citadel.backup_service.nifi.backup_helpers.delete_s3_nifi_backup_and_manifest"
    ) as mock_del:
        pruned = prune_expired_scheduled_backups(
            MagicMock(), "b", "p", "nifi-prod", "7d"
        )
    assert pruned == ["sched-old"]
    mock_del.assert_called_once()


def test_find_pods_and_exec_read_files():
    """Pod lookup prefers ready pods; exec_read_nifi_files_in_pod decodes tar.gz bytes."""
    pod_not_ready = MagicMock()
    pod_not_ready.metadata.name = "nifi-0"
    pod_not_ready.status.phase = "Running"
    pod_not_ready.status.container_statuses = [MagicMock(ready=False)]

    pod_ready = MagicMock()
    pod_ready.metadata.name = "nifi-1"
    pod_ready.status.phase = "Running"
    pod_ready.status.container_statuses = [MagicMock(ready=True)]

    core_v1 = MagicMock()
    core_v1.list_namespaced_pod.return_value = MagicMock(items=[pod_not_ready, pod_ready])
    assert find_ready_nifi_pod(core_v1, "ns1", "nifi-prod") == "nifi-1"
    assert find_all_nifi_pods(core_v1, "ns1", "nifi-prod") == ["nifi-0", "nifi-1"]

    fake_archive = b"fake-tar-gz-content"
    b64_text = base64.b64encode(fake_archive).decode("ascii")
    mock_out = (
        "__CITADEL_FILES__:flow.json.gz,state/\n"
        "__CITADEL_B64_BEGIN__\n"
        f"{b64_text[:10]}\n{b64_text[10:]}\n"
        "__CITADEL_B64_END__\n"
    )
    with patch(
        "citadel.backup_service.nifi.backup_helpers.stream",
        return_value=mock_out,
    ):
        data, files = exec_read_nifi_files_in_pod(
            MagicMock(), "ns1", "nifi-1", include_state=True
        )
    assert data == fake_archive
    assert files == ["flow.json.gz", "state/"]

    with patch(
        "citadel.backup_service.nifi.backup_helpers.stream",
        return_value="__CITADEL_ERROR__:flow.json.gz not found\n",
    ):
        with pytest.raises(RuntimeError, match="flow.json.gz not found"):
            exec_read_nifi_files_in_pod(MagicMock(), "ns1", "nifi-1")


def test_extract_sensitive_props_key_from_archive():
    """extract_sensitive_props_key_from_archive returns the key when present and None otherwise."""
    import io
    import tarfile
    from citadel.backup_service.nifi.backup_helpers import (
        extract_sensitive_props_key_from_archive,
    )

    buf_with = io.BytesIO()
    with tarfile.open(fileobj=buf_with, mode="w:gz") as tf:
        data = b"my-internal-sensitive-key-12345"
        info = tarfile.TarInfo(name="sensitive_props_key")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    assert extract_sensitive_props_key_from_archive(buf_with.getvalue()) == "my-internal-sensitive-key-12345"

    buf_without = io.BytesIO()
    with tarfile.open(fileobj=buf_without, mode="w:gz") as tf:
        data = b"flow"
        info = tarfile.TarInfo(name="flow.json.gz")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    assert extract_sensitive_props_key_from_archive(buf_without.getvalue()) is None
