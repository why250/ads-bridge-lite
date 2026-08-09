"""Strict bounded protocol for the disposable M1-00 Qt IPC spike."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Final
from uuid import UUID, uuid4


PROTOCOL: Final = "ads-bridge-m1-00/1"
MAX_REQUEST_BYTES: Final = 65_536
MAX_RESPONSE_BYTES: Final = 262_144
MIN_DEADLINE_MS: Final = 100
MAX_DEADLINE_MS: Final = 30_000
MAX_SLEEP_MS: Final = 250
OPERATIONS: Final = frozenset({"probe", "probe.raise", "probe.sleep"})


class ProtocolError(ValueError):
    """A bounded request or response violated the M1-00 protocol."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        request_id: str | None = None,
        operation: str | None = None,
    ) -> None:
        """Initialize a protocol error without retaining unsafe input."""

        super().__init__(message)
        self.code = code
        self.safe_message = message[:512]
        self.request_id = request_id
        self.operation = operation


@dataclass(frozen=True)
class ProbeRequest:
    """Validated request accepted by the M1-00 Qt endpoint."""

    request_id: str
    operation: str
    deadline_ms: int
    payload: dict[str, Any]


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("INVALID_REQUEST", "JSON object contains a duplicate key.")
        result[key] = value
    return result


def _canonical_request_id(value: Any) -> str:
    if not isinstance(value, str):
        raise ProtocolError("INVALID_REQUEST", "request_id must be a UUID string.")
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError) as exc:
        raise ProtocolError("INVALID_REQUEST", "request_id must be a UUID string.") from exc
    if str(parsed) != value:
        raise ProtocolError("INVALID_REQUEST", "request_id must use canonical lowercase UUID form.")
    return value


def decode_request(raw: bytes) -> ProbeRequest:
    """Decode and validate one JSON request frame without its newline delimiter."""

    if not isinstance(raw, bytes):
        raise TypeError("raw request frame must be bytes")
    if not raw:
        raise ProtocolError("INVALID_REQUEST", "request frame is empty.")
    if len(raw) > MAX_REQUEST_BYTES:
        raise ProtocolError("REQUEST_TOO_LARGE", "request exceeds the byte limit.")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ProtocolError("INVALID_REQUEST", "request is not strict UTF-8.") from exc
    try:
        value = json.loads(text, object_pairs_hook=_object_without_duplicates)
    except ProtocolError:
        raise
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ProtocolError("INVALID_REQUEST", "request is not valid JSON.") from exc
    if not isinstance(value, dict):
        raise ProtocolError("INVALID_REQUEST", "request must be a JSON object.")

    expected_fields = {"protocol", "request_id", "operation", "deadline_ms", "payload"}
    if set(value) != expected_fields:
        raise ProtocolError("INVALID_REQUEST", "request fields do not match the M1-00 schema.")

    request_id = _canonical_request_id(value["request_id"])
    operation = value["operation"]
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise ProtocolError(
            "OPERATION_UNAVAILABLE",
            "operation is not in the fixed M1-00 registry.",
            request_id=request_id,
        )
    if value["protocol"] != PROTOCOL:
        raise ProtocolError(
            "PROTOCOL_MISMATCH",
            "request protocol is unsupported.",
            request_id=request_id,
            operation=operation,
        )

    deadline_ms = value["deadline_ms"]
    if (
        not isinstance(deadline_ms, int)
        or isinstance(deadline_ms, bool)
        or not MIN_DEADLINE_MS <= deadline_ms <= MAX_DEADLINE_MS
    ):
        raise ProtocolError(
            "INVALID_REQUEST",
            "deadline_ms is outside the allowed range.",
            request_id=request_id,
            operation=operation,
        )

    payload = value["payload"]
    if not isinstance(payload, dict):
        raise ProtocolError(
            "INVALID_REQUEST",
            "payload must be a JSON object.",
            request_id=request_id,
            operation=operation,
        )
    if operation in {"probe", "probe.raise"} and payload:
        raise ProtocolError(
            "INVALID_REQUEST",
            "operation does not accept payload fields.",
            request_id=request_id,
            operation=operation,
        )
    if operation == "probe.sleep":
        sleep_ms = payload.get("sleep_ms")
        if set(payload) != {"sleep_ms"} or (
            not isinstance(sleep_ms, int)
            or isinstance(sleep_ms, bool)
            or not 1 <= sleep_ms <= MAX_SLEEP_MS
        ):
            raise ProtocolError(
                "INVALID_REQUEST",
                "probe.sleep requires sleep_ms within the fixed bound.",
                request_id=request_id,
                operation=operation,
            )

    return ProbeRequest(
        request_id=request_id,
        operation=operation,
        deadline_ms=deadline_ms,
        payload=payload,
    )


def encode_request(
    operation: str,
    *,
    deadline_ms: int,
    payload: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> tuple[ProbeRequest, bytes]:
    """Build one validated newline-delimited request frame."""

    value = {
        "protocol": PROTOCOL,
        "request_id": request_id or str(uuid4()),
        "operation": operation,
        "deadline_ms": deadline_ms,
        "payload": payload or {},
    }
    raw = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")
    request = decode_request(raw)
    return request, raw + b"\n"


def encode_response(value: dict[str, Any]) -> bytes:
    """Encode one bounded newline-delimited response frame."""

    raw = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProtocolError("RESPONSE_TOO_LARGE", "response exceeds the byte limit.")
    return raw + b"\n"


def error_response(
    *,
    request_id: str | None,
    operation: str | None,
    code: str,
    message: str,
    execution_state: str,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct a typed failure envelope with bounded public text."""

    response_meta = dict(meta or {})
    response_meta["execution_state"] = execution_state
    return {
        "protocol": PROTOCOL,
        "request_id": request_id,
        "operation": operation,
        "ok": False,
        "status": "timed_out" if code == "DEADLINE_EXCEEDED" else "failed",
        "data": None,
        "error": {"code": code, "message": message[:512]},
        "meta": response_meta,
    }


def success_response(
    request: ProbeRequest,
    *,
    data: dict[str, Any],
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Construct a typed successful response envelope."""

    response_meta = dict(meta)
    response_meta["execution_state"] = "completed"
    return {
        "protocol": PROTOCOL,
        "request_id": request.request_id,
        "operation": request.operation,
        "ok": True,
        "status": "succeeded",
        "data": data,
        "error": None,
        "meta": response_meta,
    }


__all__ = [
    "MAX_REQUEST_BYTES",
    "MAX_RESPONSE_BYTES",
    "MAX_SLEEP_MS",
    "MAX_DEADLINE_MS",
    "MIN_DEADLINE_MS",
    "OPERATIONS",
    "PROTOCOL",
    "ProbeRequest",
    "ProtocolError",
    "decode_request",
    "encode_request",
    "encode_response",
    "error_response",
    "success_response",
]
