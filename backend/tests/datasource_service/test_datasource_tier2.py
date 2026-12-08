# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

"""Tier 2 real-protocol and live citadel-probe integration tests for DatabaseSource."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import threading
import time
from typing import Iterator

import bson
from fastapi.testclient import TestClient
import httpx
import pytest


def _free_port() -> int:
    """Return an available ephemeral localhost TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _TrinoMockHandler(BaseHTTPRequestHandler):
    """Minimal Trino /v1/statement HTTP handler for Tier 2 DBAPI/probe tests."""

    def do_POST(self) -> None:
        if self.path != "/v1/statement":
            self.send_response(404)
            self.end_headers()
            return

        content_len = int(self.headers.get("Content-Length", "0"))
        _ = self.rfile.read(content_len)

        user = self.headers.get("X-Trino-User", "")
        if user == "baduser":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b"Unauthorized")
            return

        payload = json.dumps(
            {
                "id": "20261208_000001_00001_tier2",
                "infoUri": "http://localhost/ui/query.html?1",
                "columns": [{"name": "_col0", "type": "integer", "typeSignature": {"rawType": "integer", "arguments": []}}],
                "data": [[1]],
                "stats": {"state": "FINISHED"},
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args) -> None:
        return


@pytest.fixture()
def trino_http_server() -> Iterator[int]:
    """Start an in-process Trino HTTP server on an ephemeral localhost port."""
    server = HTTPServer(("127.0.0.1", 0), _TrinoMockHandler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def oracle_tns_server() -> Iterator[int]:
    """Start an in-process Oracle TNS listener returning ACCEPT on CONNECT."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = int(srv.getsockname()[1])
    stop_event = threading.Event()

    def _serve() -> None:
        srv.settimeout(0.2)
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                conn.recv(1024)
                conn.sendall(bytes([0x00, 0x08, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00]))

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        stop_event.set()
        srv.close()


def _mysql_pkt(seq: int, payload: bytes) -> bytes:
    """Wrap a payload in a 4-byte MySQL packet header."""
    return len(payload).to_bytes(3, "little") + bytes([seq & 0xFF]) + payload


def _mysql_lenenc_str(s: bytes) -> bytes:
    """Encode a length-encoded MySQL string."""
    return bytes([len(s)]) + s


def _start_mysql_server(version_str: bytes) -> tuple[socket.socket, threading.Event, threading.Thread, int]:
    """Start a minimal MySQL/MariaDB wire-protocol server supporting handshake and SELECT 1."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = int(srv.getsockname()[1])
    stop_event = threading.Event()

    def _recv_exact(conn: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise EOFError
            buf.extend(chunk)
        return bytes(buf)

    def _handle(conn: socket.socket) -> None:
        with conn:
            # HandshakeV10
            cap = 0x0008_A20D  # LONG_PASSWORD | LONG_FLAG | CONNECT_WITH_DB | PROTOCOL_41 | TRANSACTIONS | SECURE_CONNECTION | PLUGIN_AUTH
            cap_low = cap & 0xFFFF
            cap_high = (cap >> 16) & 0xFFFF
            handshake = (
                b"\x0a"
                + version_str
                + b"\x00"
                + struct.pack("<I", 1)
                + b"12345678\x00"
                + struct.pack("<H", cap_low)
                + b"\x21"
                + struct.pack("<H", 0x0002)
                + struct.pack("<H", cap_high)
                + b"\x15"
                + b"\x00" * 10
                + b"123456789012\x00"
                + b"mysql_native_password\x00"
            )
            conn.sendall(_mysql_pkt(0, handshake))
            try:
                hdr = _recv_exact(conn, 4)
            except EOFError:
                return
            plen = int.from_bytes(hdr[:3], "little")
            _ = _recv_exact(conn, plen)
            # Auth OK
            conn.sendall(_mysql_pkt(2, b"\x00\x00\x00\x02\x00\x00\x00"))

            while not stop_event.is_set():
                try:
                    hdr = _recv_exact(conn, 4)
                except (EOFError, OSError):
                    return
                plen = int.from_bytes(hdr[:3], "little")
                seq = hdr[3]
                payload = _recv_exact(conn, plen)
                cmd = payload[0]
                if cmd == 0x01:  # COM_QUIT
                    return
                if cmd == 0x03:  # COM_QUERY
                    query = payload[1:].decode("utf-8", errors="ignore").strip().upper()
                    if query.startswith("SELECT"):
                        is_version = "VERSION" in query
                        is_max_pkt = "MAX_ALLOWED_PACKET" in query
                        is_sysvar = "@@" in query
                        if is_version:
                            val = version_str
                        elif is_max_pkt:
                            val = b"16777216"
                        elif is_sysvar:
                            val = b"0"
                        else:
                            val = b"1"
                        col_type = 0xFD if (is_version or is_sysvar) else 0x03
                        s = seq + 1
                        conn.sendall(_mysql_pkt(s, b"\x01"))
                        col_def = (
                            _mysql_lenenc_str(b"def")
                            + _mysql_lenenc_str(b"")
                            + _mysql_lenenc_str(b"")
                            + _mysql_lenenc_str(b"")
                            + _mysql_lenenc_str(b"col")
                            + _mysql_lenenc_str(b"")
                            + b"\x0c"
                            + struct.pack("<HIBHB", 33, 255, col_type, 0, 0)
                            + b"\x00\x00"
                        )
                        conn.sendall(_mysql_pkt(s + 1, col_def))
                        conn.sendall(_mysql_pkt(s + 2, b"\xfe\x00\x00\x02\x00"))
                        conn.sendall(_mysql_pkt(s + 3, _mysql_lenenc_str(val)))
                        conn.sendall(_mysql_pkt(s + 4, b"\xfe\x00\x00\x02\x00"))
                        continue
                conn.sendall(_mysql_pkt(seq + 1, b"\x00\x00\x00\x02\x00\x00\x00"))

    def _serve() -> None:
        srv.settimeout(0.2)
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=_handle, args=(conn,), daemon=True).start()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    return srv, stop_event, thread, port


@pytest.fixture()
def mysql_wire_server() -> Iterator[int]:
    """Start an in-process MySQL wire-protocol server."""
    srv, stop_event, _, port = _start_mysql_server(b"8.0.36-MySQL")
    try:
        yield port
    finally:
        stop_event.set()
        srv.close()


@pytest.fixture()
def mariadb_wire_server() -> Iterator[int]:
    """Start an in-process MariaDB wire-protocol server."""
    srv, stop_event, _, port = _start_mysql_server(b"11.4.2-MariaDB")
    try:
        yield port
    finally:
        stop_event.set()
        srv.close()


@pytest.fixture()
def mongodb_wire_server() -> Iterator[int]:
    """Start an in-process MongoDB wire-protocol server handling hello/isMaster and ping."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = int(srv.getsockname()[1])
    stop_event = threading.Event()

    def _recv_exact(conn: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise EOFError
            buf.extend(chunk)
        return bytes(buf)

    def _handle(conn: socket.socket) -> None:
        with conn:
            while not stop_event.is_set():
                try:
                    hdr = _recv_exact(conn, 16)
                except (EOFError, OSError):
                    return
                msg_len, req_id, _resp_to, op_code = struct.unpack("<iiii", hdr)
                body = _recv_exact(conn, msg_len - 16)
                doc = bson.encode(
                    {
                        "isWritablePrimary": True,
                        "ismaster": True,
                        "maxBsonObjectSize": 16777216,
                        "maxMessageSizeBytes": 48000000,
                        "maxWriteBatchSize": 100000,
                        "minWireVersion": 0,
                        "maxWireVersion": 21,
                        "ok": 1.0,
                    }
                )
                if op_code == 2004:  # OP_QUERY -> OP_REPLY (1)
                    reply_body = struct.pack("<iqii", 0, 0, 0, 1) + doc
                    reply_hdr = struct.pack("<iiii", 16 + len(reply_body), req_id + 1, req_id, 1)
                    conn.sendall(reply_hdr + reply_body)
                elif op_code == 2013:  # OP_MSG
                    _ = body  # respond with OP_MSG section 0
                    reply_body = struct.pack("<IB", 0, 0) + doc
                    reply_hdr = struct.pack("<iiii", 16 + len(reply_body), req_id + 1, req_id, 2013)
                    conn.sendall(reply_hdr + reply_body)

    def _serve() -> None:
        srv.settimeout(0.2)
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=_handle, args=(conn,), daemon=True).start()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        stop_event.set()
        srv.close()


@pytest.fixture()
def mssql_tds_server() -> Iterator[int]:
    """Start an in-process MSSQL TDS 7.x server handling PRELOGIN, LOGIN7, and SELECT 1."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = int(srv.getsockname()[1])
    stop_event = threading.Event()

    def _recv_exact(conn: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise EOFError
            buf.extend(chunk)
        return bytes(buf)

    def _tds_pkt(pkt_type: int, payload: bytes) -> bytes:
        total = 8 + len(payload)
        return struct.pack(">BBHHBB", pkt_type, 0x01, total, 0, 1, 0) + payload

    def _handle(conn: socket.socket) -> None:
        with conn:
            while not stop_event.is_set():
                try:
                    hdr = _recv_exact(conn, 8)
                except (EOFError, OSError):
                    return
                pkt_type, _status, total_len, _spid, _pid, _win = struct.unpack(">BBHHBB", hdr)
                req_payload = _recv_exact(conn, total_len - 8)
                if pkt_type == 0x12:  # PRELOGIN
                    # VERSION (0x00) at offset 11 len 6, ENCRYPTION (0x01) at offset 17 len 1, TERMINATOR (0xFF)
                    prelogin_resp = (
                        struct.pack(">BHH", 0x00, 11, 6)
                        + struct.pack(">BHH", 0x01, 17, 1)
                        + b"\xff"
                        + bytes([16, 0, 0, 0, 0, 0])
                        + bytes([0x02])  # ENCRYPT_NOT_SUP
                    )
                    conn.sendall(_tds_pkt(0x04, prelogin_resp))
                elif pkt_type == 0x10:  # LOGIN7
                    db_b = "master".encode("utf-16-le")
                    env_db = (
                        b"\x01"
                        + bytes([len("master")])
                        + db_b
                        + b"\x00"
                    )
                    envchange_db = b"\xe3" + struct.pack("<H", len(env_db)) + env_db
                    pkt_sz_b = "4096".encode("utf-16-le")
                    env_sz = (
                        b"\x04"
                        + bytes([len("4096")])
                        + pkt_sz_b
                        + bytes([len("4096")])
                        + pkt_sz_b
                    )
                    envchange_sz = b"\xe3" + struct.pack("<H", len(env_sz)) + env_sz
                    prog = "Microsoft SQL Server".encode("utf-16-le")
                    tds_ver_be = req_payload[4:8][::-1]
                    loginack = (
                        b"\xad"
                        + struct.pack("<H", 1 + 4 + 1 + len(prog) + 4)
                        + b"\x01"
                        + tds_ver_be
                        + bytes([len("Microsoft SQL Server")])
                        + prog
                        + bytes([16, 0, 0, 0])
                    )
                    done = b"\xfd" + struct.pack("<HHQ", 0x0000, 0x0000, 0)
                    conn.sendall(_tds_pkt(0x04, envchange_db + loginack + envchange_sz + done))
                elif pkt_type == 0x01:  # SQL_BATCH
                    sql_text = req_payload[22:].decode("utf-16-le", errors="ignore").upper()
                    if "SELECT" in sql_text:
                        cn = "c".encode("utf-16-le")
                        if sql_text.strip() != "SELECT 1":
                            val_str = (
                                "Microsoft SQL Server 2022 - 16.0.1000.6"
                                if "VERSION" in sql_text
                                else "dbo"
                            )
                            val_b = val_str.encode("utf-16-le")
                            colmeta = (
                                b"\x81"
                                + struct.pack("<H", 1)
                                + struct.pack("<IHBH", 0, 0, 0xE7, 256)
                                + bytes([0x09, 0x04, 0xD0, 0x00, 0x34])
                                + bytes([1])
                                + cn
                            )
                            row = b"\xd1" + struct.pack("<H", len(val_b)) + val_b
                        else:
                            colmeta = (
                                b"\x81"
                                + struct.pack("<H", 1)  # count=1
                                + struct.pack("<IHB", 0, 0x0000, 0x38)  # INT4TYPE (0x38)
                                + bytes([1])
                                + cn
                            )
                            row = b"\xd1" + struct.pack("<i", 1)
                        done = b"\xfd" + struct.pack("<HHQ", 0x0010, 0x00C1, 1)
                        conn.sendall(_tds_pkt(0x04, colmeta + row + done))
                    else:
                        done = b"\xfd" + struct.pack("<HHQ", 0x0000, 0x00BE, 0)
                        conn.sendall(_tds_pkt(0x04, done))
                elif pkt_type == 0x06:  # ATTENTION
                    done = b"\xfd" + struct.pack("<HHQ", 0x0020, 0x0000, 0)
                    conn.sendall(_tds_pkt(0x04, done))

    def _serve() -> None:
        srv.settimeout(0.2)
        while not stop_event.is_set():
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=_handle, args=(conn,), daemon=True).start()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        stop_event.set()
        srv.close()


def _find_citadel_probe_binary() -> Path | None:
    repo_root = Path(__file__).resolve().parents[3]
    for profile in ("debug", "release"):
        candidate = repo_root / "images" / "citadel-probe" / "target" / profile / "citadel-probe"
        if candidate.is_file():
            return candidate
    return None


@pytest.fixture()
def live_citadel_probe() -> Iterator[tuple[str, str]]:
    """Start the compiled citadel-probe binary on localhost if available."""
    binary = _find_citadel_probe_binary()
    if binary is None:
        pytest.skip("citadel-probe binary not built; run cargo build in images/citadel-probe")

    port = _free_port()
    token = "tier2-probe-token"
    env = {
        **os.environ,
        "LISTEN_ADDR": f"127.0.0.1:{port}",
        "BEARER_TOKEN": token,
        "DEFAULT_TIMEOUT_SECS": "3",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    }
    proc = subprocess.Popen(
        [str(binary)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 10.0
        ready = False
        while time.monotonic() < deadline:
            try:
                resp = httpx.get(f"{base_url}/healthz", timeout=1.0, trust_env=False)
                if resp.status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        if not ready:
            pytest.fail("citadel-probe failed to become healthy in time")
        yield base_url, token
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_tier2_direct_probe_real_postgresql(client: TestClient, postgresql):
    """Tier 2: Direct probe connects to a real PostgreSQL instance and rejects bad credentials."""
    info = postgresql.info
    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={
            "engine": "postgresql",
            "host": info.host,
            "port": info.port,
            "database": info.dbname,
            "login": info.user,
            "password": info.password or "",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"

    # Negative: nonexistent database
    bad_resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={
            "engine": "postgresql",
            "host": info.host,
            "port": info.port,
            "database": "nonexistent_db_tier2",
            "login": info.user,
            "password": info.password or "",
        },
    )
    assert bad_resp.status_code == 422


def test_tier2_direct_probe_real_trino_http(client: TestClient, trino_http_server: int):
    """Tier 2: Direct probe connects to a real HTTP Trino /v1/statement server."""
    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={
            "engine": "trino",
            "host": "localhost",
            "port": trino_http_server,
            "database": "memory",
            "schema_name": "default",
            "login": "alice",
            "enable_ssl": False,
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"

    bad_resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={
            "engine": "trino",
            "host": "localhost",
            "port": trino_http_server,
            "login": "baduser",
            "enable_ssl": False,
        },
    )
    assert bad_resp.status_code == 422


def test_tier2_direct_probe_real_mysql_and_mariadb(
    client: TestClient, mysql_wire_server: int, mariadb_wire_server: int
):
    """Tier 2: Direct probe connects to MySQL and MariaDB wire servers and executes SELECT 1."""
    for engine, port in (("mysql", mysql_wire_server), ("mariadb", mariadb_wire_server)):
        resp = client.post(
            "/api/v1/database-sources/_test-connection",
            json={
                "engine": engine,
                "host": "127.0.0.1",
                "port": port,
                "database": "appdb",
                "login": "root",
                "password": "secret",
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "success"


def test_tier2_direct_probe_real_mongodb(client: TestClient, mongodb_wire_server: int):
    """Tier 2: Direct probe connects to MongoDB wire server and executes ping."""
    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={
            "engine": "mongodb",
            "host": "127.0.0.1",
            "port": mongodb_wire_server,
            "database": "admin",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"


def test_tier2_direct_probe_real_mssql(client: TestClient, mssql_tds_server: int):
    """Tier 2: Direct probe connects to MSSQL TDS server and executes SELECT 1."""
    resp = client.post(
        "/api/v1/database-sources/_test-connection",
        json={
            "engine": "mssql",
            "host": "127.0.0.1",
            "port": mssql_tds_server,
            "database": "master",
            "login": "sa",
            "password": "Password123!",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "success"


def test_tier2_in_cluster_probe_binary_real_protocols(
    live_citadel_probe: tuple[str, str],
    postgresql,
    mysql_wire_server: int,
    mariadb_wire_server: int,
    trino_http_server: int,
    mssql_tds_server: int,
    oracle_tns_server: int,
    mongodb_wire_server: int,
):
    """Tier 2: Live citadel-probe /api/v1/probe/db against all 7 database engines."""
    base_url, token = live_citadel_probe
    headers = {"X-Probe-Token": token}

    pg_info = postgresql.info
    engine_cases = [
        {
            "engine": "postgresql",
            "host": pg_info.host,
            "port": pg_info.port,
            "database": pg_info.dbname,
            "login": pg_info.user,
            "password": pg_info.password or "",
        },
        {
            "engine": "mysql",
            "host": "127.0.0.1",
            "port": mysql_wire_server,
            "database": "appdb",
            "login": "root",
            "password": "secret",
        },
        {
            "engine": "mariadb",
            "host": "127.0.0.1",
            "port": mariadb_wire_server,
            "database": "appdb",
            "login": "root",
            "password": "secret",
        },
        {
            "engine": "trino",
            "host": "localhost",
            "port": trino_http_server,
            "database": "memory",
            "schema_name": "default",
            "login": "alice",
        },
        {
            "engine": "mssql",
            "host": "127.0.0.1",
            "port": mssql_tds_server,
            "database": "master",
            "login": "sa",
            "password": "Password123!",
        },
        {
            "engine": "oracle",
            "host": "127.0.0.1",
            "port": oracle_tns_server,
            "database": "FREEPDB1",
        },
        {
            "engine": "mongodb",
            "host": "127.0.0.1",
            "port": mongodb_wire_server,
            "database": "admin",
        },
    ]

    for payload in engine_cases:
        resp = httpx.post(
            f"{base_url}/api/v1/probe/db",
            headers=headers,
            json=payload,
            timeout=10.0,
            trust_env=False,
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "success", f"{payload['engine']} failed: {resp.text}"

    # Unreachable check for all 7 engines against closed port
    closed_port = _free_port()
    for engine in ("postgresql", "mysql", "mariadb", "trino", "mssql", "oracle", "mongodb"):
        err_resp = httpx.post(
            f"{base_url}/api/v1/probe/db",
            headers=headers,
            json={
                "engine": engine,
                "host": "127.0.0.1",
                "port": closed_port,
                "timeout_secs": 1,
            },
            timeout=10.0,
            trust_env=False,
        )
        assert err_resp.status_code == 200
        assert err_resp.json()["status"] == "error", f"expected error for {engine}"
