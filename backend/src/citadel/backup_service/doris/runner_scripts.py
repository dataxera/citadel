# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Modular pure-stdlib Python runner scripts mounted into Doris backup Jobs/CronJobs."""


def build_common_script() -> str:
    """Return the shared pure-stdlib S3/SQL/logging helper module mounted in /scripts."""
    return r'''# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Shared pure-stdlib helpers for Apache Doris in-cluster backup runners."""

import datetime
import hashlib
import hmac
import json
import os
import re
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SYSTEM_DATABASES = {"information_schema", "__internal_schema", "mysql"}
VALID_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
VALID_SNAPSHOT_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")
VALID_BACKUP_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")
RETENTION_DURATION_RE = re.compile(r"^([1-9][0-9]*)([hdw])$")


def parse_retention_timedelta(policy: str) -> datetime.timedelta | None:
    """Parse a duration retention policy string (e.g. '24h', '7d', '30d', '4w') into a timedelta."""
    cleaned = str(policy or "").strip().lower()
    match = RETENTION_DURATION_RE.match(cleaned)
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2)
    if unit == "h":
        return datetime.timedelta(hours=amount)
    if unit == "d":
        return datetime.timedelta(days=amount)
    if unit == "w":
        return datetime.timedelta(weeks=amount)
    return None


def _parse_iso_dt(value: str) -> datetime.datetime | None:
    """Parse an ISO-8601 timestamp string into a timezone-aware UTC datetime."""
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except ValueError:
        return None

_MAX_LOG_CHARS = 200_000
_LOG_BUFFER: list[str] = []
_LOG_CHARS = 0
_SECRET_VALUES: list[str] = []


def reset_logs(secrets: list[str] | None = None) -> None:
    """Reset the in-memory log buffer and register secret values for redaction."""
    global _LOG_CHARS
    _LOG_BUFFER.clear()
    _LOG_CHARS = 0
    _SECRET_VALUES.clear()
    for secret in secrets or []:
        if secret and len(secret) >= 3:
            _SECRET_VALUES.append(secret)


def sanitize_text(text: str) -> str:
    """Redact credentials and S3 property secrets from log output."""
    cleaned = text or ""
    cleaned = re.sub(r'(s3\.secret_key"\s*=\s*")[^"]*(")', r"\1***\2", cleaned)
    cleaned = re.sub(r'(s3\.access_key"\s*=\s*")[^"]*(")', r"\1***\2", cleaned)
    cleaned = re.sub(r'(MYSQL_PWD\s*=\s*)[^\s"\']+', r"\1***", cleaned)
    for secret in _SECRET_VALUES:
        if secret and len(secret) >= 3:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def log(msg: str) -> None:
    """Emit a timestamped, redacted log line to stdout and buffer it for S3 manifest."""
    global _LOG_CHARS
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    line = f"[{now}] {sanitize_text(msg)}"
    print(line, flush=True)
    _LOG_BUFFER.append(line)
    _LOG_CHARS += len(line) + 1
    while _LOG_CHARS > _MAX_LOG_CHARS and len(_LOG_BUFFER) > 1:
        dropped = _LOG_BUFFER.pop(0)
        _LOG_CHARS -= len(dropped) + 1


def get_logs() -> str:
    """Return buffered log output joined by newlines."""
    return "\n".join(_LOG_BUFFER)


def escape_sql(val: str) -> str:
    """Escape a value for safe interpolation inside a Doris double-quoted SQL literal."""
    if "\x00" in val or "\n" in val or "\r" in val:
        raise ValueError("Invalid control character in SQL string literal")
    return val.replace("\\", "\\\\").replace('"', '\\"').replace("'", "\\'")


def run_sql(fe_host: str, fe_port: str, password: str, sql: str, timeout: int = 120) -> str:
    """Execute SQL via mysql CLI passing password strictly through MYSQL_PWD env."""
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
        err = sanitize_text((proc.stderr or "").strip())
        out = sanitize_text((proc.stdout or "").strip())
        log(f"mysql exited with rc={proc.returncode}")
        if err:
            log(f"mysql stderr: {err}")
        if out:
            log(f"mysql stdout: {out}")
        detail = err or out or "unknown error"
        raise RuntimeError(f"mysql failed (rc={proc.returncode}): {detail[:4000]}")
    return proc.stdout


def parse_tsv(output: str) -> list[dict[str, str]]:
    """Parse mysql --batch --raw tab-separated output with headers into dicts."""
    lines = [line for line in (output or "").splitlines() if line != ""]
    if not lines:
        return []
    headers = lines[0].split("\t")
    rows = []
    for line in lines[1:]:
        vals = line.split("\t")
        rows.append({headers[i]: (vals[i] if i < len(vals) else "") for i in range(len(headers))})
    return rows


def load_table_scope(env_var: str = "TABLE_SCOPE_JSON") -> dict:
    """Parse optional TABLE_SCOPE_JSON environment variable."""
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _sign(key: bytes, msg: str) -> bytes:
    """Compute HMAC-SHA256 digest."""
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    """Derive AWS SigV4 signing key."""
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

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        """Upload raw bytes to S3."""
        self._request("PUT", key, body=data, content_type=content_type)

    def get_bytes(self, key: str) -> bytes:
        """Download raw bytes from S3 (empty bytes if not found)."""
        return self._request("GET", key)

    def put_json(self, key: str, data: dict) -> None:
        """Serialize and upload a JSON object to S3."""
        raw = json.dumps(data, indent=2).encode("utf-8")
        self.put_bytes(key, raw, content_type="application/json")

    def get_json(self, key: str) -> dict | None:
        """Download and parse a JSON object from S3."""
        raw = self.get_bytes(key)
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    def delete_object(self, key: str) -> None:
        """Delete a single object from S3."""
        self._request("DELETE", key)

    def list_keys(self, prefix: str) -> list[str]:
        """List all object keys matching prefix."""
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


def prune_prefix_manifests(
    s3: SigV4S3Client,
    cluster_root: str,
    retention_policy: str,
    manifest_suffix: str = "/manifest.json",
) -> None:
    """Prune expired backup directories under cluster_root older than retention_policy."""
    delta = parse_retention_timedelta(retention_policy)
    if delta is None:
        return
    cutoff = datetime.datetime.now(datetime.timezone.utc) - delta
    keys = [k for k in s3.list_keys(cluster_root) if k.endswith(manifest_suffix)]
    for mk in keys:
        data = s3.get_json(mk)
        if not isinstance(data, dict):
            continue
        ts = _parse_iso_dt(str(data.get("completed_at") or data.get("created_at") or ""))
        if ts is None or ts >= cutoff:
            continue
        if not mk.startswith(cluster_root) or not mk.endswith(manifest_suffix):
            continue
        dir_prefix = mk[: -len("manifest.json")]
        log(f"Pruning expired backup prefix '{dir_prefix}'...")
        for obj_key in s3.list_keys(dir_prefix):
            if obj_key.startswith(dir_prefix):
                s3.delete_object(obj_key)
'''


def build_snapshot_runner_script() -> str:
    """Return the native SQL snapshot backup runner supporting database, table, and partition scope."""
    return r'''#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""In-cluster backup runner for coupled Apache Doris native SQL BACKUP SNAPSHOT."""

import datetime
import os
import re
import sys
import time
import traceback

from doris_backup_common import (
    SYSTEM_DATABASES,
    VALID_BACKUP_ID_RE,
    VALID_IDENTIFIER_RE,
    VALID_SNAPSHOT_RE,
    SigV4S3Client,
    _parse_iso_dt,
    escape_sql,
    get_logs,
    load_table_scope,
    log,
    parse_retention_timedelta,
    parse_tsv,
    reset_logs,
    run_sql,
    sanitize_text,
)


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
    out = run_sql(fe_host, fe_port, admin_password, "SHOW REPOSITORIES;")
    rows = parse_tsv(out)
    existing = next((r for r in rows if r.get("RepoName") == repo_name), None)
    clean_location = location.rstrip("/")
    if existing:
        if (existing.get("Location") or "").rstrip("/") == clean_location and (
            (existing.get("IsReadOnly") or "").lower() != "true"
        ):
            log(f"Repository '{repo_name}' already points to '{clean_location}'.")
            return
        log(f"Recreating repository '{repo_name}' to match '{clean_location}'.")
        run_sql(fe_host, fe_port, admin_password, f"DROP REPOSITORY `{repo_name}`;")
    path_style = "true" if use_path_style else "false"
    sql = (
        f"CREATE REPOSITORY `{repo_name}` WITH S3 "
        f'ON LOCATION "{escape_sql(clean_location)}" '
        "PROPERTIES ("
        f'"s3.endpoint" = "{escape_sql(endpoint)}", '
        f'"s3.region" = "{escape_sql(region)}", '
        f'"s3.access_key" = "{escape_sql(access_key)}", '
        f'"s3.secret_key" = "{escape_sql(secret_key)}", '
        f'"use_path_style" = "{path_style}"'
        ");"
    )
    run_sql(fe_host, fe_port, admin_password, sql)
    log(f"Repository '{repo_name}' created at '{clean_location}'.")


def _prune_old_backups(
    s3: SigV4S3Client,
    base_prefix: str,
    cluster_name: str,
    repo_name: str,
    retention_policy: str,
) -> None:
    delta = parse_retention_timedelta(retention_policy)
    if delta is None:
        return
    cutoff = datetime.datetime.now(datetime.timezone.utc) - delta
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
    expired = []
    for mk in manifest_keys:
        data = s3.get_json(mk)
        if not isinstance(data, dict):
            continue
        ts = _parse_iso_dt(str(data.get("completed_at") or data.get("created_at") or ""))
        if ts is None or ts >= cutoff:
            continue
        data["_manifest_key"] = mk
        expired.append(data)
    for old in expired:
        old_id = str(old.get("backup_id") or "")
        log(f"Pruning expired backup '{old_id}'...")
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


def _format_scope_clause(mode: str, entries: list[dict]) -> str:
    if mode not in ("include", "exclude"):
        return ""
    parts = []
    for item in entries:
        tbl = (item.get("table") or "").strip()
        if not tbl or not VALID_IDENTIFIER_RE.match(tbl):
            continue
        p_list = [p for p in (item.get("partitions") or []) if VALID_IDENTIFIER_RE.match(p)]
        if p_list:
            part_sql = ", ".join(f"`{p}`" for p in p_list)
            parts.append(f"`{tbl}` PARTITION ({part_sql})")
        else:
            parts.append(f"`{tbl}`")
    if not parts:
        return ""
    keyword = "EXCLUDE" if mode == "exclude" else "ON"
    return f" {keyword} ({', '.join(parts)})"


def main() -> int:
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
    retention_policy = os.environ.get("RETENTION_POLICY", "30d").strip() or "30d"
    trigger_type = os.environ.get("TRIGGER_TYPE", "scheduled").strip() or "scheduled"
    requested_dbs_raw = os.environ.get("BACKUP_DATABASES", "").strip()
    requested_backup_id = os.environ.get("BACKUP_ID", "").strip()
    poll_timeout = int(os.environ.get("BACKUP_TIMEOUT_SECONDS", "3600") or "3600")
    table_scope = load_table_scope("TABLE_SCOPE_JSON")
    scope_mode = str(table_scope.get("mode") or "all").strip().lower()
    scope_entries = table_scope.get("entries") or []

    reset_logs([admin_password, s3_access_key, s3_secret_key])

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

    log(f"Starting Doris snapshot backup '{backup_id}' for cluster '{cluster_name}' (trigger={trigger_type}, scope={scope_mode})")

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

        all_dbs_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, "SHOW DATABASES;"))
        all_dbs = []
        for row in all_dbs_rows:
            db = (next(iter(row.values()), "") or "").strip()
            if db and db.lower() not in SYSTEM_DATABASES and VALID_IDENTIFIER_RE.match(db):
                all_dbs.append(db)

        scope_by_db: dict[str, list[dict]] = {}
        for item in scope_entries:
            d = str(item.get("database") or "").strip()
            if d:
                scope_by_db.setdefault(d, []).append(item)

        if scope_mode == "include" and scope_by_db:
            target_dbs = [d for d in all_dbs if d in scope_by_db]
        elif requested_dbs_raw:
            allow = {d.strip() for d in requested_dbs_raw.split(",") if d.strip()}
            target_dbs = [d for d in all_dbs if d in allow]
        else:
            target_dbs = all_dbs

        log(f"Target databases ({len(target_dbs)}): {', '.join(target_dbs) or '(none)'}")

        for idx, db_name in enumerate(target_dbs, start=1):
            db_scope_entries = scope_by_db.get(db_name, [])
            clause = _format_scope_clause(scope_mode, db_scope_entries) if db_scope_entries else ""
            if scope_mode == "exclude" and db_scope_entries and not clause:
                # Entry without table name excludes the entire database
                log(f"Excluding database '{db_name}' per table_scope.")
                continue

            tables_out = run_sql(fe_host, fe_port, admin_password, f"SHOW TABLES FROM `{db_name}`;")
            table_rows = parse_tsv(tables_out)
            if not table_rows:
                log(f"Skipping empty database '{db_name}'.")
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
            # Omit PROPERTIES to avoid Doris 4.1.5 Nereids BackupCommand.analyzeProperties() bug.
            backup_sql = f"BACKUP SNAPSHOT `{db_name}`.`{snap_name}` TO `{repo_name}`{clause};"
            log(f"Starting snapshot '{snap_name}' for database '{db_name}'...")
            try:
                run_sql(fe_host, fe_port, admin_password, backup_sql, timeout=120)
                deadline = time.monotonic() + poll_timeout
                final_state = ""
                final_msg = ""
                while True:
                    status_out = run_sql(
                        fe_host,
                        fe_port,
                        admin_password,
                        f"SHOW BACKUP FROM `{db_name}`;",
                        timeout=60,
                    )
                    status_rows = parse_tsv(status_out)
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

                snap_out = run_sql(
                    fe_host,
                    fe_port,
                    admin_password,
                    f'SHOW SNAPSHOT ON `{repo_name}` WHERE SNAPSHOT = "{escape_sql(snap_name)}";',
                    timeout=60,
                )
                snap_rows = parse_tsv(snap_out)
                snap_row = next(
                    (r for r in snap_rows if r.get("Snapshot") == snap_name),
                    snap_rows[0] if snap_rows else {},
                )
                bkp_ts = (snap_row.get("Timestamp") or "").strip()
                log(f"Finished snapshot '{snap_name}' (timestamp={bkp_ts}).")
                db_results.append(
                    {
                        "database": db_name,
                        "status": "finished",
                        "table_count": len(table_rows),
                        "snapshot_name": snap_name,
                        "backup_timestamp": bkp_ts,
                        "scope_mode": scope_mode if clause else "all",
                        "tables": db_scope_entries if clause else [],
                        "error": None,
                    }
                )
            except Exception as exc:
                any_failed = True
                sanitized_err = sanitize_text(str(exc))
                log(f"Backup failed for database '{db_name}': {sanitized_err}")
                log(traceback.format_exc())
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
        top_level_error = sanitize_text(str(exc))[:4000]
        log(f"Fatal error during Doris backup: {top_level_error}")
        log(traceback.format_exc())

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
        "table_scope": table_scope,
        "databases": db_results,
        "logs": get_logs(),
    }
    try:
        s3.put_json(m_key, manifest)
        log(f"Uploaded manifest '{m_key}' (status={overall_status}).")
    except Exception as exc:
        log(f"Failed to upload manifest '{m_key}': {exc}")

    if overall_status == "completed" and retention_policy:
        _prune_old_backups(s3, s3_prefix, cluster_name, repo_name, retention_policy)

    return 1 if any_failed else 0


if __name__ == "__main__":
    sys.exit(main())
'''


def build_ddl_runner_script() -> str:
    """Return the in-cluster DDL & Metadata backup runner script (including schema-only mode)."""
    return r'''#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""In-cluster DDL & Metadata backup runner for coupled Apache Doris."""

import datetime
import json
import os
import sys
import traceback

from doris_backup_common import (
    SYSTEM_DATABASES,
    VALID_BACKUP_ID_RE,
    VALID_IDENTIFIER_RE,
    SigV4S3Client,
    get_logs,
    log,
    parse_tsv,
    prune_prefix_manifests,
    reset_logs,
    run_sql,
    sanitize_text,
)


def _extract_ddl(rows: list[dict[str, str]], preferred_keys: tuple[str, ...]) -> str:
    if not rows:
        return ""
    row = rows[0]
    for key in preferred_keys:
        if key in row and row[key]:
            return row[key].strip()
    vals = list(row.values())
    if len(vals) >= 2 and vals[1]:
        return vals[1].strip()
    return vals[0].strip() if vals else ""


def main() -> int:
    cluster_name = os.environ["CLUSTER_NAME"].strip()
    fe_host = os.environ["FE_HOST"].strip()
    fe_port = os.environ.get("FE_PORT", "9030").strip()
    admin_password = os.environ["ADMIN_PASSWORD"]
    s3_bucket = os.environ["S3_BUCKET"].strip()
    s3_prefix = os.environ.get("S3_PREFIX", "").strip("/")
    s3_endpoint = os.environ["S3_ENDPOINT"].strip()
    s3_region = os.environ.get("S3_REGION", "us-east-1").strip()
    s3_access_key = os.environ["S3_ACCESS_KEY"]
    s3_secret_key = os.environ["S3_SECRET_KEY"]
    s3_verify_ssl = os.environ.get("S3_VERIFY_SSL", "true").lower() in ("true", "1", "yes")
    s3_use_path_style = os.environ.get("S3_USE_PATH_STYLE", "true").lower() in ("true", "1", "yes")
    retention_policy = os.environ.get("RETENTION_POLICY", "30d").strip() or "30d"
    trigger_type = os.environ.get("TRIGGER_TYPE", "scheduled").strip() or "scheduled"
    preset = os.environ.get("DDL_PRESET", "full_metadata").strip() or "full_metadata"
    requested_dbs_raw = os.environ.get("BACKUP_DATABASES", "").strip()
    requested_backup_id = os.environ.get("BACKUP_ID", "").strip()

    try:
        include_objects = json.loads(os.environ.get("DDL_OBJECTS_JSON", "{}") or "{}")
    except json.JSONDecodeError:
        include_objects = {}

    reset_logs([admin_password, s3_access_key, s3_secret_key])

    ts_label = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_id = requested_backup_id or f"ddl-{ts_label.replace('_', '-')}"
    if not VALID_BACKUP_ID_RE.match(backup_id):
        raise ValueError(f"Invalid BACKUP_ID '{backup_id}'")

    clean_base = s3_prefix.strip("/")
    cluster_root = (
        f"{clean_base}/_citadel_doris_ddl_backups/{cluster_name}/"
        if clean_base
        else f"_citadel_doris_ddl_backups/{cluster_name}/"
    )
    run_prefix = f"{cluster_root}{backup_id}/"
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
    statements: list[dict] = []
    counts = {
        "catalogs": 0,
        "databases": 0,
        "tables": 0,
        "views": 0,
        "materialized_views": 0,
        "roles": 0,
        "users": 0,
        "grants": 0,
    }
    captured_dbs: list[str] = []
    warnings: list[str] = []
    top_level_error = None
    overall_status = "completed"

    log(f"Starting Doris DDL/Metadata backup '{backup_id}' (preset={preset}, cluster={cluster_name})")

    try:
        # 1. External catalogs
        if include_objects.get("catalogs"):
            cat_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, "SHOW CATALOGS;"))
            for row in cat_rows:
                cat_name = (row.get("CatalogName") or next(iter(row.values()), "")).strip()
                if not cat_name or cat_name.lower() == "internal" or not VALID_IDENTIFIER_RE.match(cat_name):
                    continue
                try:
                    ddl = _extract_ddl(
                        parse_tsv(run_sql(fe_host, fe_port, admin_password, f"SHOW CREATE CATALOG `{cat_name}`;")),
                        ("Create Catalog", "CreateCatalog"),
                    )
                    if ddl:
                        statements.append({"kind": "catalog", "database": None, "name": cat_name, "sql": ddl})
                        counts["catalogs"] += 1
                except Exception as exc:
                    warnings.append(f"Skipped catalog '{cat_name}': {sanitize_text(str(exc))[:200]}")

        # 2. Databases
        all_dbs_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, "SHOW DATABASES;"))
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
        captured_dbs = list(target_dbs)

        for db_name in target_dbs:
            if include_objects.get("databases", True):
                try:
                    ddl = _extract_ddl(
                        parse_tsv(run_sql(fe_host, fe_port, admin_password, f"SHOW CREATE DATABASE `{db_name}`;")),
                        ("Create Database", "CreateDatabase"),
                    )
                    if ddl:
                        statements.append({"kind": "database", "database": db_name, "name": db_name, "sql": ddl})
                        counts["databases"] += 1
                except Exception as exc:
                    warnings.append(f"Skipped database DDL '{db_name}': {sanitize_text(str(exc))[:200]}")

            # 3. Tables, Views, Async Materialized Views
            try:
                tbl_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, f"SHOW FULL TABLES FROM `{db_name}`;"))
            except Exception as exc:
                warnings.append(f"Failed listing tables in '{db_name}': {sanitize_text(str(exc))[:200]}")
                continue

            for trow in tbl_rows:
                vals = list(trow.values())
                tname = (vals[0] if vals else "").strip()
                ttype = (trow.get("Table_type") or (vals[1] if len(vals) > 1 else "")).strip().upper()
                if not tname or not VALID_IDENTIFIER_RE.match(tname):
                    continue
                if ttype == "VIEW" and include_objects.get("views", True):
                    try:
                        ddl = _extract_ddl(
                            parse_tsv(run_sql(fe_host, fe_port, admin_password, f"SHOW CREATE VIEW `{db_name}`.`{tname}`;")),
                            ("Create View", "CreateView"),
                        )
                        if ddl:
                            statements.append({"kind": "view", "database": db_name, "name": tname, "sql": ddl})
                            counts["views"] += 1
                    except Exception as exc:
                        warnings.append(f"Skipped view '{db_name}.{tname}': {sanitize_text(str(exc))[:200]}")
                elif "MATERIALIZED" in ttype and include_objects.get("materialized_views", True):
                    try:
                        ddl = _extract_ddl(
                            parse_tsv(
                                run_sql(
                                    fe_host,
                                    fe_port,
                                    admin_password,
                                    f"SHOW CREATE MATERIALIZED VIEW `{db_name}`.`{tname}`;",
                                )
                            ),
                            ("Create Materialized View", "CreateMaterializedView"),
                        )
                        if ddl:
                            statements.append(
                                {"kind": "materialized_view", "database": db_name, "name": tname, "sql": ddl}
                            )
                            counts["materialized_views"] += 1
                    except Exception as exc:
                        warnings.append(f"Skipped MTMV '{db_name}.{tname}': {sanitize_text(str(exc))[:200]}")
                elif ttype in ("BASE TABLE", "") and include_objects.get("tables", True):
                    try:
                        ddl = _extract_ddl(
                            parse_tsv(run_sql(fe_host, fe_port, admin_password, f"SHOW CREATE TABLE `{db_name}`.`{tname}`;")),
                            ("Create Table", "CreateTable"),
                        )
                        if ddl:
                            statements.append({"kind": "table", "database": db_name, "name": tname, "sql": ddl})
                            counts["tables"] += 1
                    except Exception as exc:
                        warnings.append(f"Skipped table '{db_name}.{tname}': {sanitize_text(str(exc))[:200]}")

        # 4. Roles
        if include_objects.get("roles"):
            try:
                role_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, "SHOW ROLES;"))
                for rrow in role_rows:
                    rname = (rrow.get("Name") or next(iter(rrow.values()), "")).strip()
                    if not rname or rname in ("admin", "operator") or not VALID_IDENTIFIER_RE.match(rname):
                        continue
                    statements.append(
                        {"kind": "role", "database": None, "name": rname, "sql": f"CREATE ROLE IF NOT EXISTS `{rname}`;"}
                    )
                    counts["roles"] += 1
            except Exception as exc:
                warnings.append(f"Skipped roles capture: {sanitize_text(str(exc))[:200]}")

        # 5. Users & Grants (never fails backup on redacted password hashes)
        if include_objects.get("users") or include_objects.get("grants"):
            try:
                grant_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, "SHOW ALL GRANTS;"))
                for grow in grant_rows:
                    user_id = (grow.get("UserIdentity") or next(iter(grow.values()), "")).strip()
                    if not user_id or user_id.startswith("'root'") or user_id.startswith("'admin'"):
                        continue
                    if include_objects.get("users"):
                        statements.append(
                            {
                                "kind": "user",
                                "database": None,
                                "name": user_id,
                                "sql": f"CREATE USER IF NOT EXISTS {user_id};",
                                "warning": "Password not exported; reset password after restore.",
                            }
                        )
                        counts["users"] += 1
                    if include_objects.get("grants"):
                        for col_key in ("GlobalPrivs", "DatabasePrivs", "TablePrivs", "ResourcePrivs"):
                            val = (grow.get(col_key) or "").strip()
                            if val and val.upper() != "NULL":
                                statements.append(
                                    {
                                        "kind": "grant",
                                        "database": None,
                                        "name": f"{user_id}:{col_key}",
                                        "sql": f"-- Grant metadata ({col_key}) for {user_id}: {val}",
                                    }
                                )
                                counts["grants"] += 1
            except Exception as exc:
                warnings.append(f"Skipped users/grants capture: {sanitize_text(str(exc))[:200]}")

        sql_lines = [
            f"-- Citadel Doris DDL & Metadata Backup: {backup_id}",
            f"-- Cluster: {cluster_name} | Preset: {preset}",
            f"-- Created: {started_at}",
            "",
        ]
        for stmt in statements:
            sql_lines.append(f"-- [{stmt['kind']}] {stmt.get('database') or ''}.{stmt['name']}".replace("-- [catalog] .", "-- [catalog] "))
            if stmt.get("warning"):
                sql_lines.append(f"-- WARNING: {stmt['warning']}")
            sql_body = stmt["sql"].rstrip()
            if not sql_body.endswith(";") and not sql_body.startswith("--"):
                sql_body += ";"
            sql_lines.append(sql_body)
            sql_lines.append("")

        bundle = {
            "backup_id": backup_id,
            "cluster_name": cluster_name,
            "preset": preset,
            "databases": captured_dbs,
            "include_objects": include_objects,
            "object_counts": counts,
            "warnings": warnings,
            "statements": statements,
            "created_at": started_at,
        }
        s3.put_json(f"{run_prefix}bundle.json", bundle)
        s3.put_bytes(
            f"{run_prefix}schema.sql",
            "\n".join(sql_lines).encode("utf-8"),
            content_type="text/plain; charset=utf-8",
        )
        log(f"Uploaded DDL bundle and schema.sql to '{run_prefix}' (counts={counts}).")
    except Exception as exc:
        overall_status = "failed"
        top_level_error = sanitize_text(str(exc))[:4000]
        log(f"Fatal error during Doris DDL backup: {top_level_error}")
        log(traceback.format_exc())

    finished_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    manifest = {
        "backup_id": backup_id,
        "cluster_name": cluster_name,
        "preset": preset,
        "databases": captured_dbs,
        "include_objects": include_objects,
        "object_counts": counts,
        "warnings": warnings,
        "s3_prefix": run_prefix,
        "trigger_type": trigger_type,
        "status": overall_status,
        "created_at": started_at,
        "completed_at": finished_at,
        "error": top_level_error,
        "logs": get_logs(),
    }
    try:
        s3.put_json(f"{run_prefix}manifest.json", manifest)
        log(f"Uploaded DDL manifest '{run_prefix}manifest.json' (status={overall_status}).")
    except Exception as exc:
        log(f"Failed to upload DDL manifest: {exc}")

    if overall_status == "completed" and retention_policy:
        prune_prefix_manifests(s3, cluster_root, retention_policy)

    return 0 if overall_status == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
'''


def build_export_runner_script() -> str:
    """Return the in-cluster Parquet Data Export runner script using Doris EXPORT TABLE."""
    return r'''#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""In-cluster Parquet Data Export runner for coupled Apache Doris."""

import datetime
import os
import re
import sys
import time
import traceback

from doris_backup_common import (
    SYSTEM_DATABASES,
    VALID_BACKUP_ID_RE,
    VALID_IDENTIFIER_RE,
    SigV4S3Client,
    _parse_iso_dt,
    escape_sql,
    get_logs,
    load_table_scope,
    log,
    parse_retention_timedelta,
    parse_tsv,
    prune_prefix_manifests,
    reset_logs,
    run_sql,
    sanitize_text,
)


def main() -> int:
    cluster_name = os.environ["CLUSTER_NAME"].strip()
    fe_host = os.environ["FE_HOST"].strip()
    fe_port = os.environ.get("FE_PORT", "9030").strip()
    admin_password = os.environ["ADMIN_PASSWORD"]
    s3_bucket = os.environ["S3_BUCKET"].strip()
    s3_prefix = os.environ.get("S3_PREFIX", "").strip("/")
    s3_endpoint = os.environ["S3_ENDPOINT"].strip()
    s3_region = os.environ.get("S3_REGION", "us-east-1").strip()
    s3_access_key = os.environ["S3_ACCESS_KEY"]
    s3_secret_key = os.environ["S3_SECRET_KEY"]
    s3_verify_ssl = os.environ.get("S3_VERIFY_SSL", "true").lower() in ("true", "1", "yes")
    s3_use_path_style = os.environ.get("S3_USE_PATH_STYLE", "true").lower() in ("true", "1", "yes")
    retention_policy = os.environ.get("RETENTION_POLICY", "30d").strip() or "30d"
    trigger_type = os.environ.get("TRIGGER_TYPE", "scheduled").strip() or "scheduled"
    parallelism = max(1, min(32, int(os.environ.get("EXPORT_PARALLELISM", "1") or "1")))
    requested_backup_id = os.environ.get("BACKUP_ID", "").strip()
    poll_timeout = int(os.environ.get("BACKUP_TIMEOUT_SECONDS", "3600") or "3600")
    table_scope = load_table_scope("TABLE_SCOPE_JSON")

    reset_logs([admin_password, s3_access_key, s3_secret_key])

    ts_label = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_id = requested_backup_id or f"exp-{ts_label.replace('_', '-')}"
    if not VALID_BACKUP_ID_RE.match(backup_id):
        raise ValueError(f"Invalid BACKUP_ID '{backup_id}'")

    clean_base = s3_prefix.strip("/")
    cluster_root = (
        f"{clean_base}/_citadel_doris_exports/{cluster_name}/"
        if clean_base
        else f"_citadel_doris_exports/{cluster_name}/"
    )
    run_prefix = f"{cluster_root}{backup_id}/"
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
    results: list[dict] = []
    any_failed = False
    top_level_error = None

    log(f"Starting Doris Parquet export '{backup_id}' for cluster '{cluster_name}' (parallelism={parallelism})")

    try:
        entries = table_scope.get("entries") or []
        targets: list[tuple[str, str, list[str]]] = []

        if entries and str(table_scope.get("mode") or "include").lower() == "include":
            for item in entries:
                db = str(item.get("database") or "").strip()
                tbl = str(item.get("table") or "").strip()
                parts = [p for p in (item.get("partitions") or []) if VALID_IDENTIFIER_RE.match(p)]
                if not db or db.lower() in SYSTEM_DATABASES or not VALID_IDENTIFIER_RE.match(db):
                    continue
                if tbl and VALID_IDENTIFIER_RE.match(tbl):
                    targets.append((db, tbl, parts))
                else:
                    tbl_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, f"SHOW FULL TABLES FROM `{db}`;"))
                    for trow in tbl_rows:
                        vals = list(trow.values())
                        tname = (vals[0] if vals else "").strip()
                        ttype = (trow.get("Table_type") or (vals[1] if len(vals) > 1 else "")).strip().upper()
                        if tname and ttype in ("BASE TABLE", "") and VALID_IDENTIFIER_RE.match(tname):
                            targets.append((db, tname, []))
        else:
            db_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, "SHOW DATABASES;"))
            for drow in db_rows:
                db = (next(iter(drow.values()), "") or "").strip()
                if not db or db.lower() in SYSTEM_DATABASES or not VALID_IDENTIFIER_RE.match(db):
                    continue
                tbl_rows = parse_tsv(run_sql(fe_host, fe_port, admin_password, f"SHOW FULL TABLES FROM `{db}`;"))
                for trow in tbl_rows:
                    vals = list(trow.values())
                    tname = (vals[0] if vals else "").strip()
                    ttype = (trow.get("Table_type") or (vals[1] if len(vals) > 1 else "")).strip().upper()
                    if tname and ttype in ("BASE TABLE", "") and VALID_IDENTIFIER_RE.match(tname):
                        targets.append((db, tname, []))

        log(f"Resolved {len(targets)} OLAP tables to export as Parquet.")
        path_style_str = "true" if s3_use_path_style else "false"

        for idx, (db_name, tbl_name, parts) in enumerate(targets, start=1):
            tbl_prefix = f"{run_prefix}{db_name}/{tbl_name}/"
            dest_uri = f"s3://{s3_bucket}/{tbl_prefix}"
            safe_label = re.sub(r"[^a-zA-Z0-9_]", "_", f"citadel_exp_{ts_label}_{idx}_{tbl_name}")[:64]
            part_clause = f" PARTITION ({', '.join(f'`{p}`' for p in parts)})" if parts else ""
            sql = (
                f"EXPORT TABLE `{db_name}`.`{tbl_name}`{part_clause} "
                f'TO "{escape_sql(dest_uri)}" '
                "PROPERTIES ("
                f'"label" = "{safe_label}", '
                '"format" = "parquet", '
                f'"parallelism" = "{parallelism}"'
                ") "
                "WITH S3 ("
                f'"s3.endpoint" = "{escape_sql(s3_endpoint)}", '
                f'"s3.region" = "{escape_sql(s3_region)}", '
                f'"s3.access_key" = "{escape_sql(s3_access_key)}", '
                f'"s3.secret_key" = "{escape_sql(s3_secret_key)}", '
                f'"use_path_style" = "{path_style_str}"'
                ");"
            )
            log(f"Exporting '{db_name}.{tbl_name}' to '{dest_uri}' (label={safe_label})...")
            try:
                run_sql(fe_host, fe_port, admin_password, sql, timeout=120)
                deadline = time.monotonic() + poll_timeout
                last_state = ""
                while True:
                    out = run_sql(
                        fe_host,
                        fe_port,
                        admin_password,
                        f'SHOW EXPORT FROM `{db_name}` WHERE LABEL = "{safe_label}";',
                        timeout=60,
                    )
                    rows = parse_tsv(out)
                    job = rows[0] if rows else None
                    if job:
                        st = (job.get("State") or "").upper()
                        last_state = st
                        if st == "FINISHED":
                            break
                        if st == "CANCELLED":
                            raise RuntimeError(f"Export cancelled: {job.get('ErrorMsg') or ''}")
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for export '{safe_label}' (last state: {last_state})")
                    time.sleep(5)

                exported_files = [k for k in s3.list_keys(tbl_prefix) if k.endswith(".parquet")]
                log(f"Finished exporting '{db_name}.{tbl_name}' ({len(exported_files)} parquet files).")
                results.append(
                    {
                        "database": db_name,
                        "table": tbl_name,
                        "partitions": parts,
                        "label": safe_label,
                        "s3_prefix": tbl_prefix,
                        "file_count": len(exported_files),
                        "status": "finished",
                        "error": None,
                    }
                )
            except Exception as exc:
                any_failed = True
                err = sanitize_text(str(exc))[:4000]
                log(f"Export failed for '{db_name}.{tbl_name}': {err}")
                log(traceback.format_exc())
                results.append(
                    {
                        "database": db_name,
                        "table": tbl_name,
                        "partitions": parts,
                        "label": safe_label,
                        "s3_prefix": tbl_prefix,
                        "file_count": 0,
                        "status": "failed",
                        "error": err,
                    }
                )
    except Exception as exc:
        any_failed = True
        top_level_error = sanitize_text(str(exc))[:4000]
        log(f"Fatal error during Doris Parquet export: {top_level_error}")
        log(traceback.format_exc())

    finished_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    overall_status = "failed" if any_failed else "completed"
    manifest = {
        "backup_id": backup_id,
        "cluster_name": cluster_name,
        "file_format": "parquet",
        "s3_prefix": run_prefix,
        "trigger_type": trigger_type,
        "status": overall_status,
        "created_at": started_at,
        "completed_at": finished_at,
        "error": top_level_error,
        "tables": results,
        "logs": get_logs(),
    }
    try:
        s3.put_json(f"{run_prefix}manifest.json", manifest)
        log(f"Uploaded export manifest '{run_prefix}manifest.json' (status={overall_status}).")
    except Exception as exc:
        log(f"Failed to upload export manifest: {exc}")

    if overall_status == "completed" and retention_policy:
        prune_prefix_manifests(s3, cluster_root, retention_policy)

    return 0 if overall_status == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
'''


def build_all_runner_scripts() -> dict[str, str]:
    """Return mapping of filename -> Python source for the shared Doris backup ConfigMap."""
    return {
        "doris_backup_common.py": build_common_script(),
        "doris_backup.py": build_snapshot_runner_script(),
        "doris_ddl_backup.py": build_ddl_runner_script(),
        "doris_export_backup.py": build_export_runner_script(),
    }
