# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Helpers for coupled Apache Doris native SQL BACKUP/RESTORE and S3 manifests."""

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError
from kubernetes import client
from kubernetes.stream import stream as k8s_stream

from citadel.crypto import decrypt_password

logger = logging.getLogger(__name__)

SYSTEM_DATABASES: frozenset[str] = frozenset(
    {"information_schema", "__internal_schema", "mysql"}
)
VALID_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
VALID_SNAPSHOT_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")
VALID_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}$")
VALID_BACKUP_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
VALID_JOB_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")

_EXEC_SQL_RUNNER = """import json, os, subprocess, sys
raw = sys.stdin.readline()
if not raw:
    print(json.dumps({"rc": 2, "stdout": "", "stderr": "empty stdin payload"}))
    sys.exit(0)
payload = json.loads(raw)
sql = payload["sql"]
timeout = int(payload.get("timeout", 120))
env = dict(os.environ)
env["MYSQL_PWD"] = payload.get("password", "")
proc = subprocess.run(
    ["mysql", "--batch", "--raw", "-h", "127.0.0.1", "-P", "9030", "-u", "root"],
    input=sql,
    env=env,
    capture_output=True,
    text=True,
    timeout=timeout,
)
print(json.dumps({"rc": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}))
"""


def repository_name_for(cluster_name: str) -> str:
    """Return the deterministic Doris SQL repository name for a cluster."""
    sanitized = re.sub(r"[^a-zA-Z0-9_]", "_", (cluster_name or "").strip())
    return f"citadel_bkp_{sanitized}"[:64]


def validate_identifier(value: str, kind: str = "identifier") -> str:
    """Validate a Doris SQL identifier against a strict allow-list."""
    cleaned = (value or "").strip()
    if not VALID_IDENTIFIER_RE.match(cleaned):
        raise ValueError(
            f"Invalid Doris {kind} '{cleaned}': must start with a letter or underscore and contain only letters, digits, or underscores (max 64 chars)"
        )
    return cleaned


def validate_snapshot_name(value: str) -> str:
    """Validate a Doris snapshot label against a strict allow-list."""
    cleaned = (value or "").strip()
    if not VALID_SNAPSHOT_RE.match(cleaned):
        raise ValueError(
            f"Invalid Doris snapshot name '{cleaned}': must start with a letter and contain only letters, digits, or underscores (max 64 chars)"
        )
    return cleaned


def validate_backup_timestamp(value: str) -> str:
    """Validate a Doris backup timestamp string (YYYY-MM-DD-HH-MM-SS)."""
    cleaned = (value or "").strip()
    if not VALID_TIMESTAMP_RE.match(cleaned):
        raise ValueError(
            f"Invalid Doris backup timestamp '{cleaned}': expected YYYY-MM-DD-HH-MM-SS"
        )
    return cleaned


def validate_backup_id(value: str) -> str:
    """Validate a Citadel backup ID against path traversal and unsafe characters."""
    cleaned = (value or "").strip()
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Invalid backup ID '{cleaned}': path traversal is not allowed")
    if not VALID_BACKUP_ID_RE.match(cleaned):
        raise ValueError(
            f"Invalid backup ID '{cleaned}': must match ^[a-zA-Z0-9][a-zA-Z0-9_-]{{0,63}}$"
        )
    return cleaned


def validate_job_name(value: str) -> str:
    """Validate a Kubernetes backup Job name against path traversal and unsafe characters."""
    cleaned = (value or "").strip()
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Invalid job name '{cleaned}': path traversal is not allowed")
    if not VALID_JOB_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid job name '{cleaned}': must be a valid Kubernetes DNS label (max 63 chars)"
        )
    return cleaned


def sanitize_log_text(text: str, secrets: list[str] | None = None) -> str:
    """Redact potential credential values and S3 property secrets from backup logs."""
    cleaned = text or ""
    cleaned = re.sub(r'(s3\.secret_key"\s*=\s*")[^"]*(")', r"\1***\2", cleaned)
    cleaned = re.sub(r'(s3\.access_key"\s*=\s*")[^"]*(")', r"\1***\2", cleaned)
    cleaned = re.sub(r'(MYSQL_PWD\s*=\s*)[^\s"\']+', r"\1***", cleaned)
    for secret in secrets or []:
        if secret and len(secret) >= 3:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def parse_s3_uri(uri: str) -> tuple[str, str]:
    """Parse an s3://bucket/prefix URI into (bucket, normalized_prefix)."""
    cleaned = (uri or "").strip()
    if not cleaned.startswith("s3://"):
        raise ValueError("S3 URI must start with s3://")
    remainder = cleaned[5:]
    parts = remainder.split("/", 1)
    bucket = parts[0].strip()
    if not bucket:
        raise ValueError("S3 URI must include a bucket name")
    prefix = parts[1].strip("/") if len(parts) > 1 else ""
    if ".." in prefix.split("/"):
        raise ValueError("S3 URI prefix must not contain '..' path segments")
    return bucket, prefix


def manifest_prefix(base_prefix: str, cluster_name: str) -> str:
    """Return the S3 key prefix storing Citadel backup manifest JSON files for a cluster."""
    safe_cluster = re.sub(r"[^a-zA-Z0-9_-]", "", (cluster_name or "").strip())
    if not safe_cluster:
        raise ValueError("cluster_name must not be empty")
    clean_base = (base_prefix or "").strip("/")
    if clean_base:
        return f"{clean_base}/_citadel_doris_backups/{safe_cluster}/"
    return f"_citadel_doris_backups/{safe_cluster}/"


def snapshot_s3_prefix(base_prefix: str, repo_name: str, snapshot_name: str) -> str:
    """Return the S3 key prefix created by Doris for a specific repository snapshot."""
    safe_repo = validate_identifier(repo_name, "repository name")
    safe_snap = validate_snapshot_name(snapshot_name)
    clean_base = (base_prefix or "").strip("/")
    if clean_base:
        return f"{clean_base}/__palo_repository_{safe_repo}/__ss_{safe_snap}/"
    return f"__palo_repository_{safe_repo}/__ss_{safe_snap}/"


def should_use_path_style(endpoint_url: str | None) -> bool:
    """Return True when S3 path-style addressing should be used for custom endpoints."""
    if not endpoint_url or not endpoint_url.strip():
        return False
    parsed = urlparse(endpoint_url.strip())
    host = (parsed.hostname or "").lower()
    if not host:
        return True
    return "amazonaws.com" not in host


def escape_sql_string(value: str) -> str:
    """Escape a value for safe interpolation inside a Doris double-quoted SQL literal."""
    if "\x00" in value or "\n" in value or "\r" in value:
        raise ValueError("SQL string literal must not contain NUL or newline characters")
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("'", "\\'")


def build_create_repository_sql(
    repo_name: str,
    location: str,
    endpoint: str,
    region: str,
    access_key: str,
    secret_key: str,
    *,
    read_only: bool = False,
    use_path_style: bool = True,
) -> str:
    """Build a validated Doris CREATE [READ ONLY] REPOSITORY WITH S3 statement."""
    safe_repo = validate_identifier(repo_name, "repository name")
    parse_s3_uri(location)
    ro_clause = "READ ONLY " if read_only else ""
    path_style_str = "true" if use_path_style else "false"
    return (
        f"CREATE {ro_clause}REPOSITORY `{safe_repo}` "
        f"WITH S3 ON LOCATION \"{escape_sql_string(location.rstrip('/'))}\" "
        "PROPERTIES ("
        f"\"s3.endpoint\" = \"{escape_sql_string(endpoint)}\", "
        f"\"s3.region\" = \"{escape_sql_string(region)}\", "
        f"\"s3.access_key\" = \"{escape_sql_string(access_key)}\", "
        f"\"s3.secret_key\" = \"{escape_sql_string(secret_key)}\", "
        f"\"use_path_style\" = \"{path_style_str}\""
        ");"
    )


def build_drop_repository_sql(repo_name: str) -> str:
    """Build a validated Doris DROP REPOSITORY statement."""
    safe_repo = validate_identifier(repo_name, "repository name")
    return f"DROP REPOSITORY `{safe_repo}`;"


def build_backup_snapshot_sql(
    db_name: str,
    snapshot_name: str,
    repo_name: str,
    *,
    timeout: int = 3600,
) -> str:
    """Build a validated Doris BACKUP SNAPSHOT SQL statement."""
    safe_db = validate_identifier(db_name, "database name")
    safe_snap = validate_snapshot_name(snapshot_name)
    safe_repo = validate_identifier(repo_name, "repository name")
    if timeout < 60 or timeout > 86400:
        raise ValueError("timeout must be between 60 and 86400 seconds")
    # Omit PROPERTIES to avoid Doris 4.1.5 Nereids BackupCommand.analyzeProperties()
    # calling ImmutableMap.remove() on the properties map (defaults: type=full, timeout=86400).
    return f"BACKUP SNAPSHOT `{safe_db}`.`{safe_snap}` TO `{safe_repo}`;"


def build_restore_snapshot_sql(
    db_name: str,
    snapshot_name: str,
    repo_name: str,
    backup_timestamp: str,
    *,
    replication_num: int | None = None,
    reserve_replica: bool = False,
    tables: list[str] | None = None,
) -> str:
    """Build a validated Doris RESTORE SNAPSHOT SQL statement."""
    safe_db = validate_identifier(db_name, "database name")
    safe_snap = validate_snapshot_name(snapshot_name)
    safe_repo = validate_identifier(repo_name, "repository name")
    safe_ts = validate_backup_timestamp(backup_timestamp)

    on_clause = ""
    if tables:
        safe_tables = [f"`{validate_identifier(t, 'table name')}`" for t in tables]
        on_clause = f"ON ({', '.join(safe_tables)}) "

    props = [f"\"backup_timestamp\" = \"{safe_ts}\""]
    if reserve_replica:
        props.append('"reserve_replica" = "true"')
    elif replication_num is not None:
        rep = int(replication_num)
        if rep < 1:
            raise ValueError("replication_num must be at least 1")
        props.append(f"\"replication_num\" = \"{rep}\"")

    return (
        f"RESTORE SNAPSHOT `{safe_db}`.`{safe_snap}` "
        f"FROM `{safe_repo}` "
        f"{on_clause}"
        f"PROPERTIES ({', '.join(props)});"
    )


def parse_tsv_rows(output: str) -> list[dict[str, str]]:
    """Parse mysql --batch --raw tab-separated output with a header row into dicts."""
    lines = [line for line in (output or "").splitlines() if line != ""]
    if not lines:
        return []
    headers = lines[0].split("\t")
    rows: list[dict[str, str]] = []
    for line in lines[1:]:
        values = line.split("\t")
        row = {
            headers[i]: (values[i] if i < len(values) else "")
            for i in range(len(headers))
        }
        rows.append(row)
    return rows


def find_ready_fe_pod(
    core_v1: client.CoreV1Api, namespace: str, cluster_name: str
) -> str:
    """Find a Ready FE pod name for the given coupled Doris cluster."""
    pods = core_v1.list_namespaced_pod(namespace=namespace)
    prefix = f"{cluster_name}-fe-"
    for pod in pods.items:
        name = pod.metadata.name if pod.metadata else ""
        if not name.startswith(prefix):
            continue
        phase = pod.status.phase if pod.status else ""
        statuses = (pod.status.container_statuses or []) if pod.status else []
        if phase == "Running" and statuses and all(c.ready for c in statuses):
            return name
    raise RuntimeError(
        f"No Ready FE pod found for Doris cluster '{cluster_name}' in namespace '{namespace}'"
    )


def _sanitize_sql_error(stderr: str) -> str:
    """Strip potential credential fragments from mysql stderr output."""
    text = (stderr or "").strip()
    text = re.sub(r'(s3\.secret_key"\s*=\s*")[^"]*(")', r"\1***\2", text)
    text = re.sub(r'(s3\.access_key"\s*=\s*")[^"]*(")', r"\1***\2", text)
    return text[:500]


def exec_doris_sql_in_fe_pod(
    core_v1: client.CoreV1Api,
    namespace: str,
    cluster_name: str,
    admin_password: str,
    sql: str,
    *,
    timeout: int = 120,
    pod_name: str | None = None,
) -> str:
    """Execute SQL inside a Ready Doris FE pod passing credentials strictly via stdin and MYSQL_PWD."""
    target_pod = pod_name or find_ready_fe_pod(core_v1, namespace, cluster_name)
    ws = k8s_stream(
        core_v1.connect_get_namespaced_pod_exec,
        target_pod,
        namespace,
        command=["python3", "-c", _EXEC_SQL_RUNNER],
        stdin=True,
        stdout=True,
        stderr=True,
        tty=False,
        _preload_content=False,
    )
    payload = json.dumps({"password": admin_password, "sql": sql, "timeout": timeout}) + "\n"
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    try:
        ws.write_stdin(payload)
        while ws.is_open():
            ws.update(timeout=timeout)
            if ws.peek_stdout():
                stdout_chunks.append(ws.read_stdout())
            if ws.peek_stderr():
                stderr_chunks.append(ws.read_stderr())
    finally:
        ws.close()

    raw_stdout = "".join(stdout_chunks).strip()
    raw_stderr = "".join(stderr_chunks).strip()
    if not raw_stdout:
        raise RuntimeError(
            f"Doris SQL execution returned empty output: {_sanitize_sql_error(raw_stderr)}"
        )

    last_line = raw_stdout.splitlines()[-1]
    try:
        result = json.loads(last_line)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Failed to parse Doris SQL runner output: {_sanitize_sql_error(raw_stderr or raw_stdout)}"
        ) from exc

    rc = int(result.get("rc", 1))
    if rc != 0:
        raise RuntimeError(
            f"Doris SQL execution failed (exit {rc}): {_sanitize_sql_error(result.get('stderr') or raw_stderr)}"
        )
    return str(result.get("stdout") or "")


def build_s3_client(s3_storage: Any) -> Any:
    """Create a configured boto3 S3 client from a Citadel S3Storage model."""
    secret_key = s3_storage.secret_key or ""
    if secret_key:
        try:
            secret_key = decrypt_password(secret_key)
        except Exception:
            secret_key = s3_storage.secret_key or ""
    endpoint_url = (s3_storage.endpoint_url or "").strip() or None
    use_path_style = should_use_path_style(endpoint_url)
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        region_name=s3_storage.region or "us-east-1",
        aws_access_key_id=s3_storage.access_key,
        aws_secret_access_key=secret_key,
        verify=bool(s3_storage.verify_ssl),
        config=BotoConfig(
            s3={"addressing_style": "path" if use_path_style else "auto"},
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def list_s3_manifests(
    s3_client: Any,
    bucket: str,
    base_prefix: str,
    cluster_name: str,
) -> list[dict[str, Any]]:
    """List and parse all Citadel Doris backup manifest JSONs in S3, newest first."""
    prefix = manifest_prefix(base_prefix, cluster_name)
    paginator = s3_client.get_paginator("list_objects_v2")
    manifests: list[dict[str, Any]] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []) or []:
            key = obj.get("Key", "")
            if not key.endswith(".json"):
                continue
            try:
                resp = s3_client.get_object(Bucket=bucket, Key=key)
                body = resp["Body"].read().decode("utf-8")
                data = json.loads(body)
                if isinstance(data, dict):
                    data.setdefault("manifest_key", key)
                    manifests.append(data)
            except Exception as exc:
                logger.warning("Failed to read Doris backup manifest '%s': %s", key, exc)
    manifests.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return manifests


def list_all_repo_s3_manifests(
    s3_client: Any,
    bucket: str,
    base_prefix: str,
) -> list[dict[str, Any]]:
    """List and parse all Citadel Doris backup manifests across all clusters in a repository."""
    clean_base = (base_prefix or "").strip("/")
    prefix = (
        f"{clean_base}/_citadel_doris_backups/"
        if clean_base
        else "_citadel_doris_backups/"
    )
    paginator = s3_client.get_paginator("list_objects_v2")
    manifests: list[dict[str, Any]] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []) or []:
            key = obj.get("Key", "")
            if not key.endswith(".json"):
                continue
            try:
                resp = s3_client.get_object(Bucket=bucket, Key=key)
                body = resp["Body"].read().decode("utf-8")
                data = json.loads(body)
                if isinstance(data, dict):
                    data.setdefault("manifest_key", key)
                    if not data.get("cluster_name"):
                        rel = key.removeprefix(prefix)
                        if "/" in rel:
                            data["cluster_name"] = rel.split("/", 1)[0]
                    manifests.append(data)
            except Exception as exc:
                logger.warning("Failed to read Doris backup manifest '%s': %s", key, exc)
    manifests.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return manifests


def get_s3_manifest(
    s3_client: Any,
    bucket: str,
    base_prefix: str,
    cluster_name: str,
    backup_id: str,
) -> dict[str, Any] | None:
    """Fetch a single Doris backup manifest JSON from S3 by validated backup_id."""
    safe_id = validate_backup_id(backup_id)
    key = f"{manifest_prefix(base_prefix, cluster_name)}{safe_id}.json"
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        data = json.loads(resp["Body"].read().decode("utf-8"))
        if isinstance(data, dict):
            data.setdefault("manifest_key", key)
            return data
        return None
    except ClientError as exc:
        code = str((exc.response or {}).get("Error", {}).get("Code", ""))
        if code in ("NoSuchKey", "404", "NotFound"):
            return None
        raise


def delete_s3_backup_and_manifest(
    s3_client: Any,
    bucket: str,
    base_prefix: str,
    cluster_name: str,
    manifest: dict[str, Any],
) -> int:
    """Delete all S3 snapshot objects referenced by manifest and remove the manifest file."""
    backup_id = validate_backup_id(str(manifest.get("backup_id") or ""))
    repo_name = validate_identifier(
        str(manifest.get("repo_name") or repository_name_for(cluster_name)),
        "repository name",
    )
    clean_base = (base_prefix or "").strip("/")
    expected_repo_root = (
        f"{clean_base}/__palo_repository_{repo_name}/"
        if clean_base
        else f"__palo_repository_{repo_name}/"
    )
    expected_manifest_key = f"{manifest_prefix(base_prefix, cluster_name)}{backup_id}.json"

    deleted_count = 0
    paginator = s3_client.get_paginator("list_objects_v2")
    for db_entry in manifest.get("databases") or []:
        if not isinstance(db_entry, dict):
            continue
        snap_name = db_entry.get("snapshot_name")
        if not snap_name:
            continue
        snap_prefix = snapshot_s3_prefix(base_prefix, repo_name, str(snap_name))
        if not snap_prefix.startswith(expected_repo_root):
            raise ValueError(
                f"Refusing to delete snapshot prefix outside repository root: {snap_prefix}"
            )
        batch: list[dict[str, str]] = []
        for page in paginator.paginate(Bucket=bucket, Prefix=snap_prefix):
            for obj in page.get("Contents", []) or []:
                key = obj.get("Key", "")
                if not key.startswith(snap_prefix):
                    continue
                batch.append({"Key": key})
                if len(batch) >= 1000:
                    s3_client.delete_objects(Bucket=bucket, Delete={"Objects": batch})
                    deleted_count += len(batch)
                    batch = []
        if batch:
            s3_client.delete_objects(Bucket=bucket, Delete={"Objects": batch})
            deleted_count += len(batch)

    s3_client.delete_object(Bucket=bucket, Key=expected_manifest_key)
    deleted_count += 1
    return deleted_count


def build_doris_backup_script() -> str:
    """Return the self-contained Python 3 stdlib backup script mounted into backup Jobs/CronJobs."""
    return r'''#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""In-cluster backup runner for coupled Apache Doris using native SQL BACKUP SNAPSHOT."""

import datetime
import hashlib
import hmac
import json
import os
import re
import ssl
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SYSTEM_DATABASES = {"information_schema", "__internal_schema", "mysql"}
VALID_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
VALID_SNAPSHOT_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")
VALID_BACKUP_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")

_MAX_LOG_CHARS = 200_000
_LOG_BUFFER: list[str] = []
_LOG_CHARS = 0
_SECRET_VALUES: list[str] = []


def _sanitize_text(text: str) -> str:
    cleaned = text or ""
    cleaned = re.sub(r'(s3\.secret_key"\s*=\s*")[^"]*(")', r"\1***\2", cleaned)
    cleaned = re.sub(r'(s3\.access_key"\s*=\s*")[^"]*(")', r"\1***\2", cleaned)
    cleaned = re.sub(r'(MYSQL_PWD\s*=\s*)[^\s"\']+', r"\1***", cleaned)
    for secret in _SECRET_VALUES:
        if secret and len(secret) >= 3:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def _log(msg: str) -> None:
    global _LOG_CHARS
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    line = f"[{now}] {_sanitize_text(msg)}"
    print(line, flush=True)
    _LOG_BUFFER.append(line)
    _LOG_CHARS += len(line) + 1
    while _LOG_CHARS > _MAX_LOG_CHARS and len(_LOG_BUFFER) > 1:
        dropped = _LOG_BUFFER.pop(0)
        _LOG_CHARS -= len(dropped) + 1


def _get_logs() -> str:
    return "\n".join(_LOG_BUFFER)


def _escape_sql(val: str) -> str:
    if "\x00" in val or "\n" in val or "\r" in val:
        raise ValueError("Invalid control character in SQL string literal")
    return val.replace("\\", "\\\\").replace('"', '\\"').replace("'", "\\'")


def _run_sql(fe_host: str, fe_port: str, password: str, sql: str, timeout: int = 120) -> str:
    env = dict(os.environ)
    env["MYSQL_PWD"] = password
    proc = subprocess.run(
        ["mysql", "--batch", "--raw", "-h", fe_host, "-P", fe_port, "-u", "root"],
        input=sql,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        err = _sanitize_text((proc.stderr or "").strip())
        out = _sanitize_text((proc.stdout or "").strip())
        _log(f"mysql exited with rc={proc.returncode}")
        if err:
            _log(f"mysql stderr: {err}")
        if out:
            _log(f"mysql stdout: {out}")
        detail = err or out or "unknown error"
        raise RuntimeError(f"mysql failed (rc={proc.returncode}): {detail[:4000]}")
    return proc.stdout


def _parse_tsv(output: str) -> list[dict[str, str]]:
    lines = [line for line in (output or "").splitlines() if line != ""]
    if not lines:
        return []
    headers = lines[0].split("\t")
    rows = []
    for line in lines[1:]:
        vals = line.split("\t")
        rows.append({headers[i]: (vals[i] if i < len(vals) else "") for i in range(len(headers))})
    return rows


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _sign(("AWS4" + secret).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    return _sign(k_service, "aws4_request")


class SigV4S3Client:
    """Minimal pure-stdlib S3 client using AWS Signature Version 4."""

    def __init__(
        self,
        endpoint: str,
        region: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        verify_ssl: bool = True,
        use_path_style: bool = True,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.region = region or "us-east-1"
        self.access_key = access_key
        self.secret_key = secret_key
        self.bucket = bucket
        self.use_path_style = use_path_style
        self.ssl_ctx = None
        if not verify_ssl:
            self.ssl_ctx = ssl.create_default_context()
            self.ssl_ctx.check_hostname = False
            self.ssl_ctx.verify_mode = ssl.CERT_NONE

    def _build_url(self, key: str, query: dict[str, str] | None = None) -> tuple[str, str, str, str]:
        parsed = urllib.parse.urlparse(self.endpoint)
        scheme = parsed.scheme or "https"
        netloc = parsed.netloc
        base_path = parsed.path.rstrip("/")
        encoded_key = urllib.parse.quote(key.lstrip("/"), safe="/-_.~") if key else ""
        if self.use_path_style:
            host = netloc
            path = f"{base_path}/{self.bucket}" + (f"/{encoded_key}" if encoded_key else "")
        else:
            host = f"{self.bucket}.{netloc}"
            path = f"{base_path}" + (f"/{encoded_key}" if encoded_key else "/")
        qs = ""
        if query:
            qs = "&".join(
                f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}"
                for k, v in sorted(query.items())
            )
        url = f"{scheme}://{host}{path}" + (f"?{qs}" if qs else "")
        return url, host, path, qs

    def _request(
        self,
        method: str,
        key: str = "",
        *,
        query: dict[str, str] | None = None,
        body: bytes = b"",
        content_type: str | None = None,
    ) -> bytes:
        url, host, canonical_uri, canonical_qs = self._build_url(key, query)
        now = datetime.datetime.now(datetime.timezone.utc)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(body).hexdigest()

        headers = {
            "Host": host,
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        if content_type:
            headers["Content-Type"] = content_type

        sorted_keys = sorted(k.lower() for k in headers)
        canonical_headers = "".join(
            f"{k}:{next(v for hk, v in headers.items() if hk.lower() == k).strip()}\n"
            for k in sorted_keys
        )
        signed_headers = ";".join(sorted_keys)
        canonical_request = "\n".join(
            [method, canonical_uri, canonical_qs, canonical_headers, signed_headers, payload_hash]
        )
        credential_scope = f"{date_stamp}/{self.region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                credential_scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        sig_key = _signing_key(self.secret_key, date_stamp, self.region)
        signature = hmac.new(sig_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
        headers["Authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key}/{credential_scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        )

        req = urllib.request.Request(url, data=body if method in ("PUT", "POST") else None, method=method)
        for hk, hv in headers.items():
            req.add_header(hk, hv)
        try:
            with urllib.request.urlopen(req, context=self.ssl_ctx, timeout=60) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and method in ("GET", "DELETE"):
                return b""
            raise RuntimeError(f"S3 {method} {key} failed with HTTP {exc.code}") from exc

    def put_json(self, key: str, data: dict) -> None:
        raw = json.dumps(data, indent=2).encode("utf-8")
        self._request("PUT", key, body=raw, content_type="application/json")

    def get_json(self, key: str) -> dict | None:
        raw = self._request("GET", key)
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    def delete_object(self, key: str) -> None:
        self._request("DELETE", key)

    def list_keys(self, prefix: str) -> list[str]:
        keys: list[str] = []
        token: str | None = None
        while True:
            query = {"list-type": "2", "prefix": prefix}
            if token:
                query["continuation-token"] = token
            raw = self._request("GET", "", query=query)
            if not raw:
                break
            root = ET.fromstring(raw)
            ns = ""
            if root.tag.startswith("{"):
                ns = root.tag.split("}", 1)[0] + "}"
            for elem in root.findall(f".//{ns}Contents/{ns}Key"):
                if elem.text:
                    keys.append(elem.text)
            truncated = root.findtext(f".//{ns}IsTruncated")
            if truncated and truncated.lower() == "true":
                token = root.findtext(f".//{ns}NextContinuationToken")
                if not token:
                    break
            else:
                break
        return keys


def _ensure_repository(
    fe_host: str,
    fe_port: str,
    admin_password: str,
    repo_name: str,
    location: str,
    endpoint: str,
    region: str,
    access_key: str,
    secret_key: str,
    use_path_style: bool,
) -> None:
    if not VALID_IDENTIFIER_RE.match(repo_name):
        raise ValueError(f"Invalid repo name: {repo_name}")
    out = _run_sql(fe_host, fe_port, admin_password, "SHOW REPOSITORIES;")
    rows = _parse_tsv(out)
    existing = next((r for r in rows if r.get("RepoName") == repo_name), None)
    clean_location = location.rstrip("/")
    if existing:
        if (existing.get("Location") or "").rstrip("/") == clean_location and (
            (existing.get("IsReadOnly") or "").lower() != "true"
        ):
            _log(f"Repository '{repo_name}' already points to '{clean_location}'.")
            return
        _log(f"Recreating repository '{repo_name}' to match '{clean_location}'.")
        _run_sql(fe_host, fe_port, admin_password, f"DROP REPOSITORY `{repo_name}`;")
    path_style = "true" if use_path_style else "false"
    sql = (
        f"CREATE REPOSITORY `{repo_name}` WITH S3 "
        f'ON LOCATION "{_escape_sql(clean_location)}" '
        "PROPERTIES ("
        f'"s3.endpoint" = "{_escape_sql(endpoint)}", '
        f'"s3.region" = "{_escape_sql(region)}", '
        f'"s3.access_key" = "{_escape_sql(access_key)}", '
        f'"s3.secret_key" = "{_escape_sql(secret_key)}", '
        f'"use_path_style" = "{path_style}"'
        ");"
    )
    _run_sql(fe_host, fe_port, admin_password, sql)
    _log(f"Repository '{repo_name}' created at '{clean_location}'.")


def _prune_old_backups(
    s3: SigV4S3Client,
    base_prefix: str,
    cluster_name: str,
    repo_name: str,
    retention_count: int,
) -> None:
    if retention_count <= 0:
        return
    clean_base = base_prefix.strip("/")
    m_prefix = (
        f"{clean_base}/_citadel_doris_backups/{cluster_name}/"
        if clean_base
        else f"_citadel_doris_backups/{cluster_name}/"
    )
    repo_root = (
        f"{clean_base}/__palo_repository_{repo_name}/"
        if clean_base
        else f"__palo_repository_{repo_name}/"
    )
    manifest_keys = [k for k in s3.list_keys(m_prefix) if k.endswith(".json")]
    manifests = []
    for mk in manifest_keys:
        data = s3.get_json(mk)
        if isinstance(data, dict):
            data["_manifest_key"] = mk
            manifests.append(data)
    manifests.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    to_prune = manifests[retention_count:]
    if not to_prune:
        return
    for old in to_prune:
        old_id = str(old.get("backup_id") or "")
        _log(f"Pruning expired backup '{old_id}'...")
        for db_entry in old.get("databases") or []:
            if not isinstance(db_entry, dict):
                continue
            snap_name = str(db_entry.get("snapshot_name") or "")
            if not snap_name or not VALID_SNAPSHOT_RE.match(snap_name):
                continue
            snap_prefix = f"{repo_root}__ss_{snap_name}/"
            if not snap_prefix.startswith(repo_root):
                continue
            for obj_key in s3.list_keys(snap_prefix):
                if obj_key.startswith(snap_prefix):
                    s3.delete_object(obj_key)
        mk = str(old.get("_manifest_key") or "")
        if mk.startswith(m_prefix):
            s3.delete_object(mk)


def main() -> int:
    global _LOG_CHARS
    _LOG_BUFFER.clear()
    _LOG_CHARS = 0
    _SECRET_VALUES.clear()

    cluster_name = os.environ["CLUSTER_NAME"].strip()
    fe_host = os.environ["FE_HOST"].strip()
    fe_port = os.environ.get("FE_PORT", "9030").strip()
    admin_password = os.environ["ADMIN_PASSWORD"]
    repo_name = os.environ["REPO_NAME"].strip()
    s3_bucket = os.environ["S3_BUCKET"].strip()
    s3_prefix = os.environ.get("S3_PREFIX", "").strip("/")
    s3_endpoint = os.environ["S3_ENDPOINT"].strip()
    s3_region = os.environ.get("S3_REGION", "us-east-1").strip()
    s3_access_key = os.environ["S3_ACCESS_KEY"]
    s3_secret_key = os.environ["S3_SECRET_KEY"]
    s3_verify_ssl = os.environ.get("S3_VERIFY_SSL", "true").lower() in ("true", "1", "yes")
    s3_use_path_style = os.environ.get("S3_USE_PATH_STYLE", "true").lower() in ("true", "1", "yes")
    retention_count = int(os.environ.get("RETENTION_COUNT", "7") or "0")
    trigger_type = os.environ.get("TRIGGER_TYPE", "scheduled").strip() or "scheduled"
    requested_dbs_raw = os.environ.get("BACKUP_DATABASES", "").strip()
    requested_backup_id = os.environ.get("BACKUP_ID", "").strip()
    poll_timeout = int(os.environ.get("BACKUP_TIMEOUT_SECONDS", "3600") or "3600")

    for secret in (admin_password, s3_access_key, s3_secret_key):
        if secret:
            _SECRET_VALUES.append(secret)

    ts_label = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_id = requested_backup_id or f"bkp-{ts_label.replace('_', '-')}"
    if not VALID_BACKUP_ID_RE.match(backup_id):
        raise ValueError(f"Invalid BACKUP_ID '{backup_id}'")

    location = f"s3://{s3_bucket}/{s3_prefix}" if s3_prefix else f"s3://{s3_bucket}"
    clean_base = s3_prefix.strip("/")
    m_key = (
        f"{clean_base}/_citadel_doris_backups/{cluster_name}/{backup_id}.json"
        if clean_base
        else f"_citadel_doris_backups/{cluster_name}/{backup_id}.json"
    )
    s3 = SigV4S3Client(
        endpoint=s3_endpoint,
        region=s3_region,
        access_key=s3_access_key,
        secret_key=s3_secret_key,
        bucket=s3_bucket,
        verify_ssl=s3_verify_ssl,
        use_path_style=s3_use_path_style,
    )

    started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    db_results = []
    any_failed = False
    top_level_error = None

    _log(f"Starting Doris backup '{backup_id}' for cluster '{cluster_name}' (trigger={trigger_type}, target={location})")

    try:
        _ensure_repository(
            fe_host,
            fe_port,
            admin_password,
            repo_name,
            location,
            s3_endpoint,
            s3_region,
            s3_access_key,
            s3_secret_key,
            s3_use_path_style,
        )

        all_dbs_rows = _parse_tsv(_run_sql(fe_host, fe_port, admin_password, "SHOW DATABASES;"))
        all_dbs = []
        for row in all_dbs_rows:
            db = (next(iter(row.values()), "") or "").strip()
            if db and db.lower() not in SYSTEM_DATABASES and VALID_IDENTIFIER_RE.match(db):
                all_dbs.append(db)

        if requested_dbs_raw:
            allow = {d.strip() for d in requested_dbs_raw.split(",") if d.strip()}
            target_dbs = [d for d in all_dbs if d in allow]
        else:
            target_dbs = all_dbs

        _log(f"Target databases ({len(target_dbs)}): {', '.join(target_dbs) or '(none)'}")

        for idx, db_name in enumerate(target_dbs, start=1):
            tables_out = _run_sql(fe_host, fe_port, admin_password, f"SHOW TABLES FROM `{db_name}`;")
            table_rows = _parse_tsv(tables_out)
            if not table_rows:
                _log(f"Skipping empty database '{db_name}'.")
                db_results.append(
                    {
                        "database": db_name,
                        "status": "skipped_empty",
                        "table_count": 0,
                        "snapshot_name": None,
                        "backup_timestamp": None,
                        "error": None,
                    }
                )
                continue

            sanitized_db = re.sub(r"[^a-zA-Z0-9_]", "_", db_name)[:20]
            snap_name = f"citadel_{ts_label}_{idx}_{sanitized_db}"[:64]
            if not VALID_SNAPSHOT_RE.match(snap_name):
                snap_name = f"citadel_{ts_label}_{idx}"
            _log(f"Starting snapshot '{snap_name}' for database '{db_name}' ({len(table_rows)} tables)...")
            try:
                _run_sql(
                    fe_host,
                    fe_port,
                    admin_password,
                    f"BACKUP SNAPSHOT `{db_name}`.`{snap_name}` TO `{repo_name}`;",
                    timeout=120,
                )
                deadline = time.monotonic() + poll_timeout
                final_state = ""
                final_msg = ""
                while True:
                    status_out = _run_sql(
                        fe_host,
                        fe_port,
                        admin_password,
                        f"SHOW BACKUP FROM `{db_name}`;",
                        timeout=60,
                    )
                    status_rows = _parse_tsv(status_out)
                    job = next(
                        (r for r in status_rows if r.get("SnapshotName") == snap_name),
                        None,
                    )
                    if job:
                        state = (job.get("State") or "").upper()
                        final_state = state
                        final_msg = job.get("Msg") or job.get("TaskErrMsg") or ""
                        if state == "FINISHED":
                            break
                        if state == "CANCELLED":
                            raise RuntimeError(f"Backup cancelled: {final_msg}")
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for snapshot '{snap_name}' (last state: {final_state})")
                    time.sleep(5)

                snap_out = _run_sql(
                    fe_host,
                    fe_port,
                    admin_password,
                    f'SHOW SNAPSHOT ON `{repo_name}` WHERE SNAPSHOT = "{_escape_sql(snap_name)}";',
                    timeout=60,
                )
                snap_rows = _parse_tsv(snap_out)
                snap_row = next(
                    (r for r in snap_rows if r.get("Snapshot") == snap_name),
                    snap_rows[0] if snap_rows else {},
                )
                bkp_ts = (snap_row.get("Timestamp") or "").strip()
                _log(f"Finished snapshot '{snap_name}' (timestamp={bkp_ts}).")
                db_results.append(
                    {
                        "database": db_name,
                        "status": "finished",
                        "table_count": len(table_rows),
                        "snapshot_name": snap_name,
                        "backup_timestamp": bkp_ts,
                        "error": None,
                    }
                )
            except Exception as exc:
                any_failed = True
                sanitized_err = _sanitize_text(str(exc))
                _log(f"Backup failed for database '{db_name}': {sanitized_err}")
                _log(traceback.format_exc())
                db_results.append(
                    {
                        "database": db_name,
                        "status": "failed",
                        "table_count": len(table_rows),
                        "snapshot_name": snap_name,
                        "backup_timestamp": None,
                        "error": sanitized_err[:4000],
                    }
                )
    except Exception as exc:
        any_failed = True
        top_level_error = _sanitize_text(str(exc))[:4000]
        _log(f"Fatal error during Doris backup: {top_level_error}")
        _log(traceback.format_exc())

    finished_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    overall_status = "failed" if any_failed else "completed"
    manifest = {
        "backup_id": backup_id,
        "cluster_name": cluster_name,
        "repo_name": repo_name,
        "backup_destination": location,
        "trigger_type": trigger_type,
        "status": overall_status,
        "created_at": started_at,
        "completed_at": finished_at,
        "error": top_level_error,
        "databases": db_results,
        "logs": _get_logs(),
    }
    try:
        s3.put_json(m_key, manifest)
        _log(f"Uploaded manifest '{m_key}' (status={overall_status}).")
    except Exception as exc:
        _log(f"Failed to upload manifest '{m_key}': {exc}")

    if overall_status == "completed" and retention_count > 0:
        _prune_old_backups(s3, s3_prefix, cluster_name, repo_name, retention_count)

    return 1 if any_failed else 0


if __name__ == "__main__":
    sys.exit(main())
'''
