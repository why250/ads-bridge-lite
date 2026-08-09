"""Live acceptance probe for M1-06 payload, deadline, queue, and concurrency limits."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any


def _error_code(result: Any) -> str | None:
    return None if result.error is None else result.error.code


def _open_idle_connections(socket_path: str, count: int) -> list[socket.socket]:
    connections: list[socket.socket] = []
    try:
        for _ in range(count):
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connection.settimeout(20.0)
            connection.connect(socket_path)
            connections.append(connection)
    except BaseException:
        for connection in connections:
            connection.close()
        raise
    return connections


def run_probe(runtime_root: str, socket_path: str) -> dict[str, Any]:
    """Exercise bounded request parameters and deterministic endpoint admission."""

    resolved_runtime = str(Path(runtime_root).resolve())
    if resolved_runtime not in sys.path:
        sys.path.insert(0, resolved_runtime)

    import ads_bridge.client as client_module
    from ads_bridge import AdsClient, encode_request

    client = AdsClient.local(socket_path, timeout_seconds=20.0)
    payload_result = client.call(
        "schematic.inspect_active",
        payload={"max_items_per_section": 1, "include_parameter_values": False},
        deadline_ms=3_000,
    )
    if payload_result.ok or _error_code(payload_result) != "RESPONSE_TOO_LARGE":
        raise RuntimeError("bounded schematic payload did not reach its installed live handler")

    deadline_result = client.call("session.inspect", deadline_ms=100)
    if (
        deadline_result.status.value != "timed_out"
        or deadline_result.execution_state.value != "completion_unknown"
        or _error_code(deadline_result) != "DEADLINE_EXCEEDED"
    ):
        raise RuntimeError("explicit running deadline did not preserve completion uncertainty")

    follower_connections = _open_idle_connections(socket_path, 12)
    follower_requests_and_frames = [encode_request("session.inspect", deadline_ms=15_000) for _ in range(12)]
    time.sleep(0.2)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            leader = executor.submit(client.call, "session.inspect", deadline_ms=15_000)
            time.sleep(0.2)
            for connection, (_request, frame) in zip(follower_connections, follower_requests_and_frames, strict=True):
                connection.sendall(frame)
            leader_result = leader.result(timeout=5.0)
        follower_results = []
        for connection, (request, _frame) in zip(
            follower_connections,
            follower_requests_and_frames,
            strict=True,
        ):
            raw_response = client_module._read_response_frame(connection)
            result = client_module._decode_response_frame(raw_response)
            client_module._validate_response_identity(result, request)
            follower_results.append(result)
    finally:
        for connection in follower_connections:
            connection.close()
    if not leader_result.ok:
        raise RuntimeError("queue setup leader request failed")
    succeeded_count = sum(result.ok for result in follower_results)
    queue_full_count = sum(_error_code(result) == "QUEUE_FULL" for result in follower_results)
    if succeeded_count != 8 or queue_full_count != 4:
        raise RuntimeError("endpoint pending admission did not enforce the fixed 8-request limit")

    idle_connections = _open_idle_connections(socket_path, 16)
    overflow_rejected = False
    overflow_connection: socket.socket | None = None
    try:
        time.sleep(0.2)
        try:
            overflow_connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            overflow_connection.settimeout(2.0)
            overflow_connection.connect(socket_path)
            _overflow_request, overflow_frame = encode_request("health")
            overflow_connection.sendall(overflow_frame)
            overflow_rejected = not overflow_connection.recv(1)
        except OSError:
            overflow_rejected = True
    finally:
        if overflow_connection is not None:
            overflow_connection.close()
        for connection in idle_connections:
            connection.close()
    time.sleep(0.2)
    if not overflow_rejected:
        raise RuntimeError("endpoint accepted a seventeenth concurrent connection")

    return {
        "ok": True,
        "probe": "ads-bridge-m1-06-request-and-admission-limits",
        "checks": {
            "payload_schema_reached_handler": True,
            "explicit_deadline_completion_unknown": True,
            "pending_request_limit_enforced": True,
            "queue_full_identity_validated": True,
            "gui_handler_concurrency_remains_one": True,
            "connection_limit_exercised": True,
        },
        "queue": {
            "leader_succeeded": leader_result.ok,
            "follower_succeeded": succeeded_count,
            "follower_queue_full": queue_full_count,
        },
        "connection_limit": {
            "held_connections": len(idle_connections),
            "overflow_rejected": overflow_rejected,
        },
    }


def main() -> int:
    """Parse paths, run the probe, and print one JSON evidence line."""

    parser = argparse.ArgumentParser()
    parser.add_argument("runtime_root")
    parser.add_argument("socket_path")
    arguments = parser.parse_args()
    result = run_probe(arguments.runtime_root, arguments.socket_path)
    print("ADS_BRIDGE_M1_06_LIVE_PROBE_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
