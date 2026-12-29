# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Helpers for Apache NiFi file-based flow backups, S3 manifests, and pod exec copy."""

import base64
from datetime import datetime, timezone
import io
import json
import logging
import re
import tarfile
from typing import Any

from kubernetes import client
from kubernetes.stream import stream

from citadel.backup_service.doris.backup_helpers import (
    build_s3_client,
    delete_s3_prefix_safely,
    get_s3_json_by_key,
    sanitize_log_text,
    should_use_path_style,
)
from citadel.backup_service.nifi.model import retention_to_timedelta

logger = logging.getLogger(__name__)

BACKUP_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
NIFI_DATA_DIR = "/opt/nifi/nifi-current/data"
NIFI_PROPS_PATH = "/opt/nifi/nifi-current/conf/nifi.properties"
SENSITIVE_PROPS_ARCHIVE_MEMBER = "sensitive_props_key"

__all__ = [
    "NIFI_DATA_DIR",
    "NIFI_PROPS_PATH",
    "SENSITIVE_PROPS_ARCHIVE_MEMBER",
    "archive_key",
    "build_s3_client",
    "delete_s3_nifi_backup_and_manifest",
    "delete_s3_prefix_safely",
    "exec_read_nifi_files_in_pod",
    "exec_restore_nifi_files_in_pod",
    "extract_sensitive_props_key_from_archive",
    "find_all_nifi_pods",
    "find_ready_nifi_pod",
    "flow_backup_prefix",
    "get_s3_json_by_key",
    "list_all_repo_nifi_manifests",
    "manifest_key",
    "manifest_prefix",
    "prune_expired_scheduled_backups",
    "sanitize_log_text",
    "should_use_path_style",
    "validate_backup_id",
]


def validate_backup_id(value: str) -> str:
    """Validate that a backup identifier is safe for S3 keys and display."""
    cleaned = (value or "").strip()
    if not BACKUP_ID_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(
            f"Invalid backup_id '{value}': must match ^[a-zA-Z0-9][a-zA-Z0-9_-]{{0,63}}$"
        )
    return cleaned


def manifest_prefix(base_prefix: str, cluster_name: str | None = None) -> str:
    """Build the S3 key prefix containing NiFi backup manifest JSON files."""
    clean_base = (base_prefix or "").strip("/")
    root = f"{clean_base}/nifi-manifests" if clean_base else "nifi-manifests"
    if cluster_name:
        return f"{root}/{cluster_name.strip('/')}/"
    return f"{root}/"


def manifest_key(base_prefix: str, cluster_name: str, backup_id: str) -> str:
    """Build the exact S3 object key for a NiFi backup manifest JSON."""
    safe_id = validate_backup_id(backup_id)
    return f"{manifest_prefix(base_prefix, cluster_name)}{safe_id}.json"


def flow_backup_prefix(base_prefix: str, cluster_name: str, backup_id: str) -> str:
    """Build the S3 key prefix storing backup archive payloads for a backup."""
    safe_id = validate_backup_id(backup_id)
    clean_base = (base_prefix or "").strip("/")
    root = f"{clean_base}/nifi-flows" if clean_base else "nifi-flows"
    return f"{root}/{cluster_name.strip('/')}/{safe_id}/"


def archive_key(base_prefix: str, cluster_name: str, backup_id: str) -> str:
    """Build the exact S3 object key for a NiFi backup tar.gz archive."""
    return f"{flow_backup_prefix(base_prefix, cluster_name, backup_id)}nifi-backup.tar.gz"


def list_all_repo_nifi_manifests(
    s3_client: Any, bucket: str, base_prefix: str
) -> list[dict[str, Any]]:
    """List and parse all NiFi backup manifests stored under a repository prefix."""
    prefix = manifest_prefix(base_prefix)
    paginator = s3_client.get_paginator("list_objects_v2")
    manifests: list[dict[str, Any]] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents") or []:
            key = obj.get("Key") or ""
            if not key.endswith(".json"):
                continue
            payload = get_s3_json_by_key(s3_client, bucket, key)
            if isinstance(payload, dict):
                payload.setdefault("_manifest_key", key)
                manifests.append(payload)
    return manifests


def delete_s3_nifi_backup_and_manifest(
    s3_client: Any,
    bucket: str,
    base_prefix: str,
    cluster_name: str,
    backup_id: str,
) -> dict[str, int]:
    """Delete both the backup archive objects and the manifest JSON from S3."""
    f_prefix = flow_backup_prefix(base_prefix, cluster_name, backup_id)
    m_key = manifest_key(base_prefix, cluster_name, backup_id)
    deleted_flows = delete_s3_prefix_safely(s3_client, bucket, f_prefix)
    deleted_manifest = 0
    try:
        s3_client.delete_object(Bucket=bucket, Key=m_key)
        deleted_manifest = 1
    except Exception as exc:
        logger.warning("Failed to delete NiFi manifest %s: %s", m_key, exc)
    return {
        "deleted_flow_objects": deleted_flows,
        "deleted_manifests": deleted_manifest,
    }


def prune_expired_scheduled_backups(
    s3_client: Any,
    bucket: str,
    base_prefix: str,
    cluster_name: str,
    retention_policy: str,
    exclude_backup_id: str | None = None,
) -> list[str]:
    """Delete scheduled NiFi backups older than retention_policy from S3."""
    delta = retention_to_timedelta(retention_policy)
    cutoff = datetime.now(tz=timezone.utc) - delta
    pruned: list[str] = []
    for m in list_all_repo_nifi_manifests(s3_client, bucket, base_prefix):
        if m.get("cluster_name") != cluster_name:
            continue
        if m.get("trigger_type") != "scheduled":
            continue
        old_id = str(m.get("backup_id") or "").strip()
        if not old_id or old_id == exclude_backup_id:
            continue
        ts_str = m.get("completed_at") or m.get("started_at")
        if not ts_str:
            continue
        try:
            old_dt = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
            if old_dt.tzinfo is None:
                old_dt = old_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if old_dt < cutoff:
            delete_s3_nifi_backup_and_manifest(
                s3_client, bucket, base_prefix, cluster_name, old_id
            )
            pruned.append(old_id)
    return pruned


def find_ready_nifi_pod(
    core_v1: client.CoreV1Api, namespace: str, cluster_name: str
) -> str:
    """Locate a ready NiFi pod belonging to the specified NiFiCluster CR."""
    pods = core_v1.list_namespaced_pod(
        namespace=namespace, label_selector=f"nifi_cr={cluster_name}"
    )
    fallback: str | None = None
    for pod in pods.items or []:
        name = pod.metadata.name if pod.metadata else None
        if not name:
            continue
        if pod.status and pod.status.phase == "Running":
            if any(c.ready for c in (pod.status.container_statuses or [])):
                return name
            if fallback is None:
                fallback = name
    if fallback:
        return fallback
    raise RuntimeError(
        f"No running NiFi pod found for cluster '{cluster_name}' in namespace '{namespace}'"
    )


def find_all_nifi_pods(
    core_v1: client.CoreV1Api, namespace: str, cluster_name: str
) -> list[str]:
    """Return names of all running NiFi pods belonging to the specified NiFiCluster CR."""
    pods = core_v1.list_namespaced_pod(
        namespace=namespace, label_selector=f"nifi_cr={cluster_name}"
    )
    names: list[str] = []
    for pod in pods.items or []:
        name = pod.metadata.name if pod.metadata else None
        if name and pod.status and pod.status.phase == "Running":
            names.append(name)
    if not names:
        raise RuntimeError(
            f"No running NiFi pods found for cluster '{cluster_name}' in namespace '{namespace}'"
        )
    return names


_READ_FILES_SCRIPT = r"""
import base64, io, os, sys, tarfile

data_dir = os.environ["NIFI_DATA_DIR"]
props_path = os.environ.get("NIFI_PROPS_PATH", "/opt/nifi/nifi-current/conf/nifi.properties")
include_state = os.environ.get("INCLUDE_STATE", "false").lower() == "true"

flow_path = os.path.join(data_dir, "flow.json.gz")
if not os.path.exists(flow_path):
    print(f"__CITADEL_ERROR__:flow.json.gz not found at {flow_path}")
    sys.exit(1)

buf = io.BytesIO()
files = []
with tarfile.open(fileobj=buf, mode="w:gz") as tf:
    tf.add(flow_path, arcname="flow.json.gz")
    files.append("flow.json.gz")
    if os.path.exists(props_path):
        with open(props_path, "r", encoding="utf-8", errors="ignore") as pf:
            for line in pf:
                stripped = line.strip()
                if stripped.startswith("nifi.sensitive.props.key="):
                    key_val = stripped.split("=", 1)[1]
                    if key_val:
                        key_bytes = key_val.encode("utf-8")
                        info = tarfile.TarInfo(name="sensitive_props_key")
                        info.size = len(key_bytes)
                        info.mode = 0o600
                        tf.addfile(info, io.BytesIO(key_bytes))
                        files.append("sensitive_props_key")
                    break
    state_dir = os.path.join(data_dir, "state")
    if include_state and os.path.isdir(state_dir):
        tf.add(state_dir, arcname="state")
        files.append("state/")

raw = buf.getvalue()
print("__CITADEL_FILES__:" + ",".join(files))
print("__CITADEL_B64_BEGIN__")
print(base64.b64encode(raw).decode("ascii"))
print("__CITADEL_B64_END__")
"""


def extract_sensitive_props_key_from_archive(archive_bytes: bytes) -> str | None:
    """Read nifi.sensitive.props.key from a backup tar.gz archive if present."""
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if member.name.lstrip("./") == SENSITIVE_PROPS_ARCHIVE_MEMBER:
                extracted = tf.extractfile(member)
                if extracted is None:
                    return None
                val = extracted.read().decode("utf-8").strip()
                return val or None
    return None


def exec_read_nifi_files_in_pod(
    k8s_client: client.ApiClient,
    namespace: str,
    pod_name: str,
    *,
    include_state: bool = False,
) -> tuple[bytes, list[str]]:
    """Archive flow.json.gz, nifi.sensitive.props.key, and optional state/ from a NiFi pod."""
    core_v1 = client.CoreV1Api(k8s_client)
    script_escaped = _READ_FILES_SCRIPT.replace("'", "'\"'\"'")
    shell_cmd = (
        f"NIFI_DATA_DIR='{NIFI_DATA_DIR}' "
        f"NIFI_PROPS_PATH='{NIFI_PROPS_PATH}' "
        f"INCLUDE_STATE='{'true' if include_state else 'false'}' "
        f"python3 -c '{script_escaped}'"
    )
    resp = stream(
        core_v1.connect_get_namespaced_pod_exec,
        pod_name,
        namespace,
        command=["/bin/sh", "-c", shell_cmd],
        stderr=True,
        stdin=False,
        stdout=True,
        tty=False,
    )
    raw = str(resp or "")
    if "__CITADEL_ERROR__:" in raw:
        err = raw.split("__CITADEL_ERROR__:", 1)[1].splitlines()[0].strip()
        raise RuntimeError(err)

    begin_marker = "__CITADEL_B64_BEGIN__"
    end_marker = "__CITADEL_B64_END__"
    if begin_marker in raw and end_marker in raw:
        files: list[str] = ["flow.json.gz"]
        if "__CITADEL_FILES__:" in raw:
            files_line = raw.split("__CITADEL_FILES__:", 1)[1].splitlines()[0].strip()
            if files_line:
                files = [f.strip() for f in files_line.split(",") if f.strip()]
        b64_chunk = raw.split(begin_marker, 1)[1].split(end_marker, 1)[0]
        b64_clean = "".join(b64_chunk.split())
        return base64.b64decode(b64_clean), files

    raise RuntimeError(
        f"Failed to read NiFi files from pod '{pod_name}': {raw.strip()[-500:]}"
    )


def exec_restore_nifi_files_in_pod(
    k8s_client: client.ApiClient,
    namespace: str,
    pod_name: str,
    archive_bytes: bytes,
    *,
    restore_state: bool = False,
) -> list[str]:
    """Stream a tar.gz backup archive into a NiFi pod and extract flow.json.gz (and optional state/)."""
    core_v1 = client.CoreV1Api(k8s_client)
    extract_script = (
        "import io, json, os, sys, tarfile\n"
        f"data_dir = {NIFI_DATA_DIR!r}\n"
        f"restore_state = {bool(restore_state)!r}\n"
        "raw = sys.stdin.buffer.read()\n"
        "restored = []\n"
        "with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tf:\n"
        "    for member in tf.getmembers():\n"
        "        name = member.name.lstrip('./')\n"
        "        if name == 'flow.json.gz' or (restore_state and (name == 'state' or name.startswith('state/'))):\n"
        "            if '..' in name.split('/') or name.startswith('/'):\n"
        "                raise ValueError(f'Unsafe archive path: {member.name}')\n"
        "            tf.extract(member, path=data_dir)\n"
        "            restored.append(name)\n"
        "print(json.dumps({'restored': restored}))\n"
    )
    ws = stream(
        core_v1.connect_get_namespaced_pod_exec,
        pod_name,
        namespace,
        command=["python3", "-c", extract_script],
        stderr=True,
        stdin=True,
        stdout=True,
        tty=False,
        _preload_content=False,
    )
    try:
        ws.write_stdin(archive_bytes)
        ws.update(timeout=5)
        output_parts: list[str] = []
        while ws.is_open():
            ws.update(timeout=1)
            if ws.peek_stdout():
                output_parts.append(ws.read_stdout())
            if ws.peek_stderr():
                output_parts.append(ws.read_stderr())
            if not ws.peek_stdout() and not ws.peek_stderr():
                break
        if ws.peek_stdout():
            output_parts.append(ws.read_stdout())
        if ws.peek_stderr():
            output_parts.append(ws.read_stderr())
        raw = "".join(output_parts).strip()
    finally:
        ws.close()

    for line in reversed(raw.splitlines()):
        line_s = line.strip()
        if line_s.startswith("{") and line_s.endswith("}"):
            try:
                payload = json.loads(line_s)
                return list(payload.get("restored") or [])
            except json.JSONDecodeError:
                continue
    raise RuntimeError(
        f"Failed to restore NiFi files into pod '{pod_name}': {raw[-500:]}"
    )
