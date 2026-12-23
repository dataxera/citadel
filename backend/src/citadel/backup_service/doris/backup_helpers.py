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
from .runner_scripts import build_all_runner_scripts, build_snapshot_runner_script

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


def ddl_backup_prefix(base_prefix: str, cluster_name: str, backup_id: str) -> str:
    """Return the S3 key prefix storing a Doris DDL & Metadata backup bundle."""
    safe_cluster = re.sub(r"[^a-zA-Z0-9_-]", "", (cluster_name or "").strip())
    if not safe_cluster:
        raise ValueError("cluster_name must not be empty")
    safe_id = validate_backup_id(backup_id)
    clean_base = (base_prefix or "").strip("/")
    if clean_base:
        return f"{clean_base}/_citadel_doris_ddl_backups/{safe_cluster}/{safe_id}/"
    return f"_citadel_doris_ddl_backups/{safe_cluster}/{safe_id}/"


def export_backup_prefix(base_prefix: str, cluster_name: str, backup_id: str) -> str:
    """Return the S3 key prefix storing a Doris Parquet Data Export."""
    safe_cluster = re.sub(r"[^a-zA-Z0-9_-]", "", (cluster_name or "").strip())
    if not safe_cluster:
        raise ValueError("cluster_name must not be empty")
    safe_id = validate_backup_id(backup_id)
    clean_base = (base_prefix or "").strip("/")
    if clean_base:
        return f"{clean_base}/_citadel_doris_exports/{safe_cluster}/{safe_id}/"
    return f"_citadel_doris_exports/{safe_cluster}/{safe_id}/"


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


def _format_table_scope_clause(
    scope_mode: str,
    table_entries: list[dict[str, Any]] | None = None,
    *,
    allow_alias: bool = False,
) -> str:
    """Build an ON (...) or EXCLUDE (...) clause for Doris BACKUP/RESTORE SNAPSHOT."""
    if not table_entries:
        return ""
    mode = (scope_mode or "include").strip().lower()
    if mode not in ("include", "exclude"):
        raise ValueError(
            f"Invalid scope_mode '{scope_mode}': must be 'include' or 'exclude'"
        )
    items: list[str] = []
    for entry in table_entries:
        safe_tbl = validate_identifier(str(entry.get("table") or ""), "table name")
        part_sql = ""
        parts = entry.get("partitions") or []
        if parts:
            safe_parts = [
                f"`{validate_identifier(str(p), 'partition name')}`"
                for p in parts
                if str(p).strip()
            ]
            if safe_parts:
                part_sql = f" PARTITION ({', '.join(safe_parts)})"
        alias_sql = ""
        if allow_alias and entry.get("alias"):
            safe_alias = validate_identifier(str(entry["alias"]), "table alias")
            alias_sql = f" AS `{safe_alias}`"
        items.append(f"`{safe_tbl}`{part_sql}{alias_sql}")
    if not items:
        return ""
    keyword = "EXCLUDE" if mode == "exclude" else "ON"
    return f"{keyword} ({', '.join(items)})"


def build_backup_snapshot_sql(
    db_name: str,
    snapshot_name: str,
    repo_name: str,
    *,
    timeout: int = 3600,
    scope_mode: str = "include",
    table_entries: list[dict[str, Any]] | None = None,
) -> str:
    """Build a validated Doris BACKUP SNAPSHOT SQL statement with optional ON/EXCLUDE scope."""
    safe_db = validate_identifier(db_name, "database name")
    safe_snap = validate_snapshot_name(snapshot_name)
    safe_repo = validate_identifier(repo_name, "repository name")
    if timeout < 60 or timeout > 86400:
        raise ValueError("timeout must be between 60 and 86400 seconds")
    clause = _format_table_scope_clause(scope_mode, table_entries, allow_alias=False)
    scope_sql = f" {clause}" if clause else ""
    # Omit PROPERTIES to avoid Doris 4.1.5 Nereids BackupCommand.analyzeProperties()
    # calling ImmutableMap.remove() on the properties map (defaults: type=full, timeout=86400).
    return f"BACKUP SNAPSHOT `{safe_db}`.`{safe_snap}` TO `{safe_repo}`{scope_sql};"


def build_restore_snapshot_sql(
    db_name: str,
    snapshot_name: str,
    repo_name: str,
    backup_timestamp: str,
    *,
    replication_num: int | None = None,
    reserve_replica: bool = False,
    tables: list[str] | None = None,
    scope_mode: str = "include",
    table_entries: list[dict[str, Any]] | None = None,
) -> str:
    """Build a validated Doris RESTORE SNAPSHOT SQL statement with optional ON/EXCLUDE, partitions, and AS alias."""
    safe_db = validate_identifier(db_name, "database name")
    safe_snap = validate_snapshot_name(snapshot_name)
    safe_repo = validate_identifier(repo_name, "repository name")
    safe_ts = validate_backup_timestamp(backup_timestamp)

    normalized_entries: list[dict[str, Any]] = []
    if table_entries:
        normalized_entries = list(table_entries)
    elif tables:
        normalized_entries = [{"table": t} for t in tables]

    clause = _format_table_scope_clause(
        scope_mode, normalized_entries, allow_alias=True
    )
    on_clause = f"{clause} " if clause else ""

    props = [f'"backup_timestamp" = "{safe_ts}"']
    if reserve_replica:
        props.append('"reserve_replica" = "true"')
    elif replication_num is not None:
        rep = int(replication_num)
        if rep < 1:
            raise ValueError("replication_num must be at least 1")
        props.append(f'"replication_num" = "{rep}"')

    return (
        f"RESTORE SNAPSHOT `{safe_db}`.`{safe_snap}` "
        f"FROM `{safe_repo}` "
        f"{on_clause}"
        f"PROPERTIES ({', '.join(props)});"
    )


def build_export_table_sql(
    *,
    db_name: str,
    table_name: str,
    destination_uri: str,
    endpoint: str,
    region: str,
    access_key: str,
    secret_key: str,
    partitions: list[str] | None = None,
    label: str | None = None,
    parallelism: int = 1,
    file_format: str = "parquet",
    use_path_style: bool = True,
) -> str:
    """Build a validated Doris EXPORT TABLE ... TO S3 statement (Parquet only)."""
    safe_db = validate_identifier(db_name, "database name")
    safe_tbl = validate_identifier(table_name, "table name")
    parse_s3_uri(destination_uri)
    fmt = (file_format or "parquet").strip().lower()
    if fmt != "parquet":
        raise ValueError("Only 'parquet' export format is currently supported")
    par = int(parallelism)
    if par < 1 or par > 32:
        raise ValueError("parallelism must be between 1 and 32")

    part_sql = ""
    if partitions:
        safe_parts = [
            f"`{validate_identifier(str(p), 'partition name')}`"
            for p in partitions
            if str(p).strip()
        ]
        if safe_parts:
            part_sql = f" PARTITION ({', '.join(safe_parts)})"

    props = [f'"format" = "{fmt}"', f'"parallelism" = "{par}"']
    if label:
        safe_label = validate_identifier(label, "export label")
        props.insert(0, f'"label" = "{safe_label}"')

    path_style_str = "true" if use_path_style else "false"
    return (
        f"EXPORT TABLE `{safe_db}`.`{safe_tbl}`{part_sql} "
        f'TO "{escape_sql_string(destination_uri)}" '
        f"PROPERTIES ({', '.join(props)}) "
        "WITH S3 ("
        f'"s3.endpoint" = "{escape_sql_string(endpoint)}", '
        f'"s3.region" = "{escape_sql_string(region)}", '
        f'"s3.access_key" = "{escape_sql_string(access_key)}", '
        f'"s3.secret_key" = "{escape_sql_string(secret_key)}", '
        f'"use_path_style" = "{path_style_str}"'
        ");"
    )


def build_s3_tvf_insert_sql(
    *,
    target_db: str,
    target_table: str,
    s3_uri: str,
    endpoint: str,
    region: str,
    access_key: str,
    secret_key: str,
    file_format: str = "parquet",
    use_path_style: bool = True,
) -> str:
    """Build a validated Doris INSERT INTO ... SELECT * FROM S3(...) statement."""
    safe_db = validate_identifier(target_db, "target database")
    safe_tbl = validate_identifier(target_table, "target table")
    parse_s3_uri(s3_uri)
    fmt = (file_format or "parquet").strip().lower()
    if fmt != "parquet":
        raise ValueError("Only 'parquet' format is currently supported")
    path_style_str = "true" if use_path_style else "false"
    return (
        f"INSERT INTO `{safe_db}`.`{safe_tbl}` "
        "SELECT * FROM S3("
        f'"uri" = "{escape_sql_string(s3_uri)}", '
        f'"s3.endpoint" = "{escape_sql_string(endpoint)}", '
        f'"s3.region" = "{escape_sql_string(region)}", '
        f'"s3.access_key" = "{escape_sql_string(access_key)}", '
        f'"s3.secret_key" = "{escape_sql_string(secret_key)}", '
        f'"use_path_style" = "{path_style_str}", '
        f'"format" = "{fmt}"'
        ");"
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


def _list_repo_typed_manifests(
    s3_client: Any,
    bucket: str,
    base_prefix: str,
    subdir: str,
) -> list[dict[str, Any]]:
    """List and parse manifest.json files across all clusters under a typed S3 subdirectory."""
    clean_base = (base_prefix or "").strip("/")
    prefix = f"{clean_base}/{subdir}/" if clean_base else f"{subdir}/"
    paginator = s3_client.get_paginator("list_objects_v2")
    manifests: list[dict[str, Any]] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []) or []:
            key = obj.get("Key", "")
            if not key.endswith("/manifest.json"):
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
                logger.warning("Failed to read Doris manifest '%s': %s", key, exc)
    manifests.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return manifests


def list_all_repo_ddl_manifests(
    s3_client: Any, bucket: str, base_prefix: str
) -> list[dict[str, Any]]:
    """List all Doris DDL & Metadata backup manifests across all clusters in a repository."""
    return _list_repo_typed_manifests(
        s3_client, bucket, base_prefix, "_citadel_doris_ddl_backups"
    )


def list_all_repo_export_manifests(
    s3_client: Any, bucket: str, base_prefix: str
) -> list[dict[str, Any]]:
    """List all Doris Parquet Export manifests across all clusters in a repository."""
    return _list_repo_typed_manifests(
        s3_client, bucket, base_prefix, "_citadel_doris_exports"
    )


def get_s3_json_by_key(s3_client: Any, bucket: str, key: str) -> dict[str, Any] | None:
    """Fetch and parse a JSON object from S3, returning None on 404."""
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        data = json.loads(resp["Body"].read().decode("utf-8"))
        return data if isinstance(data, dict) else None
    except ClientError as exc:
        code = str((exc.response or {}).get("Error", {}).get("Code", ""))
        if code in ("NoSuchKey", "404", "NotFound"):
            return None
        raise


def get_s3_text_by_key(s3_client: Any, bucket: str, key: str) -> str | None:
    """Fetch a UTF-8 text object from S3, returning None on 404."""
    try:
        resp = s3_client.get_object(Bucket=bucket, Key=key)
        return resp["Body"].read().decode("utf-8")
    except ClientError as exc:
        code = str((exc.response or {}).get("Error", {}).get("Code", ""))
        if code in ("NoSuchKey", "404", "NotFound"):
            return None
        raise


def delete_s3_prefix_safely(
    s3_client: Any,
    bucket: str,
    target_prefix: str,
    allowed_root: str,
) -> int:
    """Delete all S3 objects under target_prefix only after verifying it sits within allowed_root."""
    norm_target = (target_prefix or "").lstrip("/")
    norm_root = (allowed_root or "").lstrip("/")
    if not norm_root or not norm_target.startswith(norm_root) or ".." in norm_target.split("/"):
        raise ValueError(
            f"Refusing to delete S3 prefix outside allowed root: {target_prefix}"
        )
    deleted_count = 0
    paginator = s3_client.get_paginator("list_objects_v2")
    batch: list[dict[str, str]] = []
    for page in paginator.paginate(Bucket=bucket, Prefix=norm_target):
        for obj in page.get("Contents", []) or []:
            key = obj.get("Key", "")
            if not key.startswith(norm_target):
                continue
            batch.append({"Key": key})
            if len(batch) >= 1000:
                s3_client.delete_objects(Bucket=bucket, Delete={"Objects": batch})
                deleted_count += len(batch)
                batch = []
    if batch:
        s3_client.delete_objects(Bucket=bucket, Delete={"Objects": batch})
        deleted_count += len(batch)
    return deleted_count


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
    """Return the modular native SQL snapshot backup runner script."""
    return build_snapshot_runner_script()


def build_doris_runner_scripts() -> dict[str, str]:
    """Return all modular Python runner scripts mounted into backup ConfigMaps."""
    return build_all_runner_scripts()
