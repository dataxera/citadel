# SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
# SPDX-License-Identifier: AGPLv3+

import asyncio
import json
import logging
import secrets
import time
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from kubernetes.stream import stream as k8s_stream

from citadel.tasks.poll_coordinator import _get_redis_client
from .model import K8sCluster

logger = logging.getLogger(__name__)

EXEC_TICKET_TTL_SECONDS = 30
_TICKET_PREFIX = "citadel:pod_exec_ticket:"
_ALLOWED_SHELLS = frozenset({"/bin/bash", "/bin/sh", "auto"})

# Process-local fallback store used only when Redis is unavailable.
_memory_tickets: dict[str, tuple[float, dict[str, Any]]] = {}


def normalize_exec_shell(shell: str | None) -> list[str]:
    """Return the Kubernetes exec command array for the requested shell choice."""
    choice = (shell or "auto").strip()
    if choice not in _ALLOWED_SHELLS:
        raise ValueError(f"Unsupported shell '{choice}'. Allowed: auto, /bin/bash, /bin/sh")
    if choice == "auto":
        return [
            "/bin/sh",
            "-c",
            "if command -v bash >/dev/null 2>&1; then exec bash; else exec sh; fi",
        ]
    return [choice]


async def authorize_pod_action(
    user: Any,
    session: Any,
    cluster: K8sCluster,
    namespace: str,
    action: str,
) -> None:
    """Central authorization hook for cluster-scoped pod actions.

    Route-level `require(...)` dependencies enforce `k8s_cluster` permissions today.
    Fine-grained project-scoped permission checks (resolving the owning Project by
    `(k8s_cluster_id=cluster.id, namespace=namespace)`) should be added here.
    """
    _ = (user, session, cluster, namespace, action)


def _prune_expired_memory_tickets(now: float) -> None:
    """Remove expired entries from the in-memory fallback ticket store."""
    expired = [k for k, (expires_at, _) in _memory_tickets.items() if expires_at <= now]
    for key in expired:
        _memory_tickets.pop(key, None)


async def create_exec_ticket(
    *,
    cluster_id: int,
    namespace: str,
    pod_name: str,
    container: str,
    shell: str | None = None,
    user_id: int | None = None,
    ttl_seconds: int = EXEC_TICKET_TTL_SECONDS,
) -> dict[str, Any]:
    """Issue a short-lived, single-use ticket for opening a pod exec WebSocket."""
    normalize_exec_shell(shell)
    ticket = secrets.token_urlsafe(32)
    payload = {
        "cluster_id": int(cluster_id),
        "namespace": namespace,
        "pod_name": pod_name,
        "container": container,
        "shell": (shell or "auto").strip(),
        "user_id": user_id,
    }
    raw = json.dumps(payload)

    redis_client = None
    try:
        redis_client = _get_redis_client()
        if redis_client is not None:
            await redis_client.setex(f"{_TICKET_PREFIX}{ticket}", ttl_seconds, raw)
            return {"ticket": ticket, "expires_in": ttl_seconds}
    except Exception as exc:
        logger.debug("Redis unavailable for exec ticket storage, using memory: %s", exc)
    finally:
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                pass

    now = time.monotonic()
    _prune_expired_memory_tickets(now)
    _memory_tickets[ticket] = (now + ttl_seconds, payload)
    return {"ticket": ticket, "expires_in": ttl_seconds}


async def consume_exec_ticket(
    ticket: str,
    *,
    cluster_id: int,
    namespace: str,
    pod_name: str,
) -> dict[str, Any] | None:
    """Validate and atomically consume a single-use exec ticket matching the target pod."""
    if not ticket:
        return None

    payload: dict[str, Any] | None = None
    redis_client = None
    try:
        redis_client = _get_redis_client()
        if redis_client is not None:
            key = f"{_TICKET_PREFIX}{ticket}"
            raw = await redis_client.getdel(key)
            if raw:
                payload = json.loads(raw)
    except Exception as exc:
        logger.debug("Redis unavailable for exec ticket lookup, checking memory: %s", exc)
    finally:
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                pass

    if payload is None:
        now = time.monotonic()
        _prune_expired_memory_tickets(now)
        entry = _memory_tickets.pop(ticket, None)
        if entry and entry[0] > now:
            payload = entry[1]

    if not payload:
        return None

    if (
        int(payload.get("cluster_id", -1)) != int(cluster_id)
        or payload.get("namespace") != namespace
        or payload.get("pod_name") != pod_name
    ):
        return None

    return payload


async def bridge_pod_exec_websocket(
    websocket: WebSocket,
    core_v1: Any,
    *,
    namespace: str,
    pod_name: str,
    container: str,
    shell: str | None = None,
) -> None:
    """Bridge a FastAPI WebSocket to an interactive Kubernetes pod exec PTY stream."""
    command = normalize_exec_shell(shell)
    ws_client = await asyncio.to_thread(
        k8s_stream,
        core_v1.connect_get_namespaced_pod_exec,
        name=pod_name,
        namespace=namespace,
        container=container,
        command=command,
        stderr=True,
        stdin=True,
        stdout=True,
        tty=True,
        _preload_content=False,
    )

    stop_event = asyncio.Event()

    async def _pump_k8s_to_ws() -> None:
        """Forward stdout/stderr bytes from Kubernetes exec stream to the browser."""
        try:
            while not stop_event.is_set() and ws_client.is_open():
                await asyncio.to_thread(ws_client.update, timeout=0.2)
                chunks: list[str] = []
                if ws_client.peek_stdout():
                    chunks.append(ws_client.read_stdout())
                if ws_client.peek_stderr():
                    chunks.append(ws_client.read_stderr())
                if chunks:
                    await websocket.send_json({"type": "output", "data": "".join(chunks)})
                await asyncio.sleep(0.01)
            if not stop_event.is_set():
                await websocket.send_json({"type": "exit", "message": "Session closed"})
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.debug("Error pumping pod exec output for %s/%s: %s", namespace, pod_name, exc)
            try:
                await websocket.send_json({"type": "error", "message": str(exc)})
            except Exception:
                pass
        finally:
            stop_event.set()

    async def _pump_ws_to_k8s() -> None:
        """Forward stdin and terminal resize frames from the browser to Kubernetes."""
        try:
            while not stop_event.is_set():
                raw_msg = await websocket.receive_text()
                try:
                    msg = json.loads(raw_msg)
                except json.JSONDecodeError:
                    await asyncio.to_thread(ws_client.write_stdin, raw_msg)
                    continue

                msg_type = msg.get("type")
                if msg_type == "close":
                    stop_event.set()
                    break
                if msg_type == "input":
                    data = msg.get("data")
                    if isinstance(data, str) and data:
                        await asyncio.to_thread(ws_client.write_stdin, data)
                elif msg_type == "resize":
                    cols = msg.get("cols")
                    rows = msg.get("rows")
                    if isinstance(cols, int) and isinstance(rows, int) and cols > 0 and rows > 0:
                        resize_payload = json.dumps({"Width": cols, "Height": rows})
                        await asyncio.to_thread(ws_client.write_channel, 4, resize_payload)
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.debug("Error reading pod exec input for %s/%s: %s", namespace, pod_name, exc)
        finally:
            stop_event.set()

    sender = asyncio.create_task(_pump_k8s_to_ws())
    receiver = asyncio.create_task(_pump_ws_to_k8s())
    try:
        done, pending = await asyncio.wait(
            {sender, receiver}, return_when=asyncio.FIRST_COMPLETED
        )
        stop_event.set()
        for task in pending:
            task.cancel()
        await asyncio.gather(*done, *pending, return_exceptions=True)
    finally:
        stop_event.set()
        try:
            sock = getattr(ws_client, "sock", None)
            if sock is not None and hasattr(sock, "close"):
                sock.close()
        except Exception:
            pass
        try:
            ws_client.close()
        except Exception:
            pass
