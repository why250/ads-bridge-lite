"""Live acceptance probe for the formal M1-04 Unix-socket endpoint.

This is deliberately an acceptance-only raw protocol peer, not the public
client planned for M1-05.
"""

from __future__ import annotations

import argparse
import json
import socket
from collections.abc import Mapping
from typing import Any, Final
from uuid import uuid4

PROTOCOL: Final = "ads-bridge/1"
MAX_RESPONSE_BYTES: Final = 524_288
RESULT_FIELDS: Final = {
    "protocol",
    "request_id",
    "operation",
    "ok",
    "status",
    "data",
    "error",
    "warnings",
    "meta",
}


def _read_frame(connection: socket.socket) -> bytes:
    buffer = bytearray()
    while True:
        chunk = connection.recv(65_536)
        if not chunk:
            raise RuntimeError("endpoint closed before returning a complete response frame")
        buffer.extend(chunk)
        if len(buffer) > MAX_RESPONSE_BYTES + 1:
            raise RuntimeError("endpoint response exceeded the formal response limit")
        newline_index = buffer.find(b"\n")
        if newline_index >= 0:
            if buffer[newline_index + 1 :]:
                raise RuntimeError("endpoint returned more than one response frame")
            return bytes(buffer[:newline_index])


def _exchange(socket_path: str, request: Mapping[str, object]) -> dict[str, Any]:
    frame = json.dumps(request, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(5.0)
        connection.connect(socket_path)
        connection.sendall(frame)
        raw_response = _read_frame(connection)
    response = json.loads(raw_response.decode("utf-8"))
    if not isinstance(response, dict) or set(response) != RESULT_FIELDS:
        raise RuntimeError("endpoint response does not use the exact formal result envelope")
    if response["protocol"] != PROTOCOL:
        raise RuntimeError("endpoint response protocol is not ads-bridge/1")
    if response["request_id"] != request["request_id"] or response["operation"] != request["operation"]:
        raise RuntimeError("endpoint response did not preserve request identity")
    return response


def _request(
    operation: str,
    *,
    deadline_ms: int,
    payload: Mapping[str, object] | None = None,
    risk: str = "read",
) -> dict[str, object]:
    return {
        "protocol": PROTOCOL,
        "request_id": str(uuid4()),
        "operation": operation,
        "risk": risk,
        "deadline_ms": deadline_ms,
        "target": {},
        "payload": dict(payload or {}),
    }


def _error_code(response: Mapping[str, Any]) -> str:
    error = response["error"]
    if not isinstance(error, dict) or not isinstance(error.get("code"), str):
        raise RuntimeError("expected a structured endpoint error")
    return error["code"]


def run_probe(socket_path: str) -> dict[str, Any]:
    """Run deterministic success and failure probes against one live endpoint."""

    first_health = _exchange(socket_path, _request("health", deadline_ms=3_000))
    if first_health["status"] != "succeeded" or not first_health["ok"]:
        raise RuntimeError("health handler did not succeed")
    health_data = first_health["data"]
    health_meta = first_health["meta"]
    if not isinstance(health_data, dict) or not isinstance(health_meta, dict):
        raise RuntimeError("health result data or metadata is malformed")
    handler_thread_id = health_data.get("handler_thread_id")
    if handler_thread_id != health_meta.get("gui_thread_id") or handler_thread_id != health_meta.get("slot_thread_id"):
        raise RuntimeError("handler, dispatcher, and queued slot did not share the GUI thread")

    exception_result = _exchange(socket_path, _request("capabilities", deadline_ms=3_000))
    if exception_result["status"] != "failed" or _error_code(exception_result) != "ADS_API_ERROR":
        raise RuntimeError("handler exception was not marshalled as ADS_API_ERROR")
    exception_error = exception_result["error"]
    if not isinstance(exception_error, dict) or exception_error.get("details") != {"exception_type": "ValueError"}:
        raise RuntimeError("handler exception details crossed the boundary incorrectly")

    timeout_result = _exchange(socket_path, _request("session.inspect", deadline_ms=100))
    timeout_meta = timeout_result["meta"]
    if (
        timeout_result["status"] != "timed_out"
        or _error_code(timeout_result) != "DEADLINE_EXCEEDED"
        or not isinstance(timeout_meta, dict)
        or timeout_meta.get("execution_state") != "completion_unknown"
    ):
        raise RuntimeError("running deadline did not preserve completion uncertainty")

    oversized_result = _exchange(
        socket_path,
        _request(
            "schematic.inspect_active",
            deadline_ms=3_000,
            payload={"max_items_per_section": 1, "include_parameter_values": False},
        ),
    )
    if oversized_result["status"] != "failed" or _error_code(oversized_result) != "RESPONSE_TOO_LARGE":
        raise RuntimeError("oversized structured result did not use the bounded fallback")

    risk_mismatch = _exchange(socket_path, _request("health", deadline_ms=3_000, risk="write"))
    mismatch_meta = risk_mismatch["meta"]
    if (
        risk_mismatch["status"] != "failed"
        or _error_code(risk_mismatch) != "RISK_MISMATCH"
        or not isinstance(mismatch_meta, dict)
        or mismatch_meta.get("execution_state") != "not_started"
    ):
        raise RuntimeError("post-identity protocol error was not returned safely")

    recovered_health = _exchange(socket_path, _request("health", deadline_ms=3_000))
    recovered_data = recovered_health["data"]
    if recovered_health["status"] != "succeeded" or not isinstance(recovered_data, dict):
        raise RuntimeError("endpoint did not recover after typed failures")
    if recovered_data.get("sequence") != 2 or recovered_data.get("handler_thread_id") != handler_thread_id:
        raise RuntimeError("recovered handler sequence or GUI identity is inconsistent")

    return {
        "ok": True,
        "probe": "ads-bridge-m1-04-live-endpoint",
        "checks": {
            "gui_thread_identity": True,
            "handler_exception_marshaled": True,
            "running_timeout_completion_unknown": True,
            "oversized_response_bounded": True,
            "protocol_identity_preserved": True,
            "recovery_succeeded": True,
        },
        "handler_thread_id": handler_thread_id,
        "first_sequence": health_data.get("sequence"),
        "recovered_sequence": recovered_data.get("sequence"),
    }


def main() -> int:
    """Parse the endpoint path, run the probe, and print one JSON evidence line."""

    parser = argparse.ArgumentParser()
    parser.add_argument("socket_path")
    arguments = parser.parse_args()
    result = run_probe(arguments.socket_path)
    print("ADS_BRIDGE_M1_04_LIVE_PROBE_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
