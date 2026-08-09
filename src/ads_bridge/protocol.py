"""Versioned, bounded request protocol shared by the bridge and ADS adapter."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, NoReturn
from uuid import UUID, uuid4

from ads_bridge._json import JSONModelError, JSONValue, copy_json_value
from ads_bridge.operations import (
    DEFAULT_OPERATION_REGISTRY,
    MAX_DEADLINE_MS,
    MIN_DEADLINE_MS,
    OperationRegistry,
    RiskLevel,
)
from ads_bridge.schema import ObjectSchema, SchemaValidationError, StringFormat, StringSchema

PROTOCOL: Final = "ads-bridge/1"
MAX_REQUEST_BYTES: Final = 65_536
MAX_RESPONSE_BYTES: Final = 524_288
MAX_JSON_NESTING: Final = 12
MAX_INPUT_STRING_CODEPOINTS: Final = 16_384
MAX_OPERATION_NAME_CODEPOINTS: Final = 128
_REQUEST_FIELDS: Final = frozenset({"protocol", "request_id", "operation", "risk", "deadline_ms", "target", "payload"})
_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")
_TARGET_SCHEMA: Final = ObjectSchema(
    properties={
        "server_instance_id": StringSchema(36, StringFormat.CANONICAL_UUID),
    },
    required=frozenset(),
)


class ProtocolError(ValueError):
    """A request violated the bounded protocol before dispatch."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        request_id: str | None = None,
        operation: str | None = None,
    ) -> None:
        """Initialize an error using only bounded public text and identity."""

        safe_message = message[:512]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.request_id = request_id
        self.operation = operation


@dataclass(frozen=True)
class RequestEnvelope:
    """A fully validated request safe to pass to policy and dispatch layers."""

    protocol: str
    request_id: str
    operation: str
    risk: RiskLevel
    deadline_ms: int
    target: dict[str, JSONValue]
    payload: dict[str, JSONValue]


class _StrictJsonError(ValueError):
    """Internal marker for duplicate keys or non-finite numbers."""


def new_request_id() -> str:
    """Return a canonical lowercase UUID suitable for request identity."""

    return str(uuid4())


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, child in pairs:
        if key in value:
            raise _StrictJsonError("duplicate JSON object key")
        value[key] = child
    return value


def _reject_non_finite_constant(value: str) -> None:
    raise _StrictJsonError(f"non-finite JSON constant: {value}")


def _parse_finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise _StrictJsonError("non-finite JSON number")
    return parsed


def _canonical_request_id(value: object) -> str | None:
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        parsed = UUID(value)
    except (AttributeError, ValueError):
        return None
    return value if str(parsed) == value else None


def _bounded_operation_name(value: object) -> str | None:
    if (
        not isinstance(value, str)
        or len(value) > MAX_OPERATION_NAME_CODEPOINTS
        or _OPERATION_NAME_PATTERN.fullmatch(value) is None
    ):
        return None
    return value


def _raise_schema_error(
    error: SchemaValidationError,
    *,
    request_id: str,
    operation: str,
) -> NoReturn:
    raise ProtocolError(
        "INVALID_REQUEST",
        str(error),
        request_id=request_id,
        operation=operation,
    ) from error


def decode_request(
    raw: bytes,
    *,
    registry: OperationRegistry = DEFAULT_OPERATION_REGISTRY,
) -> RequestEnvelope:
    """Decode and validate one strict JSON request without its frame delimiter."""

    if not isinstance(raw, bytes):
        raise TypeError("raw request must be bytes")
    if not raw:
        raise ProtocolError("INVALID_JSON", "request body is empty.")
    if len(raw) > MAX_REQUEST_BYTES:
        raise ProtocolError("REQUEST_TOO_LARGE", "request exceeds the byte limit.")
    try:
        text = raw.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_reject_non_finite_constant,
            parse_float=_parse_finite_float,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, _StrictJsonError, RecursionError, ValueError) as exc:
        raise ProtocolError("INVALID_JSON", "request body is not strict UTF-8 JSON.") from exc

    if not isinstance(value, dict):
        raise ProtocolError("INVALID_REQUEST", "request must be a JSON object.")

    request_id = _canonical_request_id(value.get("request_id"))
    operation = _bounded_operation_name(value.get("operation"))
    try:
        copied_value = copy_json_value(
            value,
            path="request",
            max_nesting=MAX_JSON_NESTING,
            max_string_codepoints=MAX_INPUT_STRING_CODEPOINTS,
        )
    except JSONModelError as exc:
        raise ProtocolError(
            "INVALID_REQUEST",
            str(exc),
            request_id=request_id,
            operation=operation,
        ) from exc
    if not isinstance(copied_value, dict):  # pragma: no cover - root was checked above
        raise RuntimeError("validated request object changed type")
    value = copied_value
    if set(value) != _REQUEST_FIELDS:
        raise ProtocolError(
            "INVALID_REQUEST",
            "request fields do not match the protocol schema.",
            request_id=request_id,
            operation=operation,
        )
    if request_id is None:
        raise ProtocolError(
            "INVALID_REQUEST",
            "request_id must be a canonical lowercase UUID.",
            operation=operation,
        )
    if operation is None:
        raise ProtocolError(
            "INVALID_REQUEST",
            "operation must use bounded lowercase dotted identifier form.",
            request_id=request_id,
        )
    if value["protocol"] != PROTOCOL:
        raise ProtocolError(
            "UNSUPPORTED_PROTOCOL",
            "request protocol is unsupported.",
            request_id=request_id,
            operation=operation,
        )

    operation_spec = registry.get(operation)
    if operation_spec is None:
        raise ProtocolError(
            "OPERATION_NOT_ALLOWED",
            "operation is not in the fixed registry.",
            request_id=request_id,
            operation=operation,
        )
    if value["risk"] != operation_spec.risk.value:
        raise ProtocolError(
            "RISK_MISMATCH",
            "risk does not match the operation registry.",
            request_id=request_id,
            operation=operation,
        )

    deadline_ms = value["deadline_ms"]
    if type(deadline_ms) is not int or not MIN_DEADLINE_MS <= deadline_ms <= MAX_DEADLINE_MS:
        raise ProtocolError(
            "DEADLINE_OUT_OF_RANGE",
            f"deadline_ms must be an integer in {MIN_DEADLINE_MS}..{MAX_DEADLINE_MS}.",
            request_id=request_id,
            operation=operation,
        )

    target = value["target"]
    try:
        _TARGET_SCHEMA.validate(target, path="target")
    except SchemaValidationError as exc:
        _raise_schema_error(exc, request_id=request_id, operation=operation)
    payload = value["payload"]
    try:
        operation_spec.payload_schema.validate(payload, path="payload")
    except SchemaValidationError as exc:
        _raise_schema_error(exc, request_id=request_id, operation=operation)
    if not isinstance(target, dict) or not isinstance(payload, dict):  # pragma: no cover - schemas guarantee objects
        raise RuntimeError("validated target or payload changed type")

    return RequestEnvelope(
        protocol=PROTOCOL,
        request_id=request_id,
        operation=operation,
        risk=operation_spec.risk,
        deadline_ms=deadline_ms,
        target=target,
        payload=payload,
    )


def encode_request(
    operation: str,
    *,
    payload: Mapping[str, JSONValue] | None = None,
    target: Mapping[str, JSONValue] | None = None,
    deadline_ms: int | None = None,
    request_id: str | None = None,
    registry: OperationRegistry = DEFAULT_OPERATION_REGISTRY,
) -> tuple[RequestEnvelope, bytes]:
    """Build and validate one newline-delimited request frame."""

    actual_request_id = request_id or new_request_id()
    bounded_operation = _bounded_operation_name(operation)
    operation_spec = registry.get(operation) if bounded_operation is not None else None
    if operation_spec is None:
        raise ProtocolError(
            "OPERATION_NOT_ALLOWED",
            "operation is not in the fixed registry.",
            request_id=_canonical_request_id(actual_request_id),
            operation=bounded_operation,
        )
    if payload is not None and not isinstance(payload, Mapping):
        raise TypeError("payload must be a mapping or None")
    if target is not None and not isinstance(target, Mapping):
        raise TypeError("target must be a mapping or None")

    value = {
        "protocol": PROTOCOL,
        "request_id": actual_request_id,
        "operation": operation,
        "risk": operation_spec.risk.value,
        "deadline_ms": operation_spec.default_deadline_ms if deadline_ms is None else deadline_ms,
        "target": dict(target or {}),
        "payload": dict(payload or {}),
    }
    try:
        raw = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(
            "INVALID_REQUEST",
            "request contains values outside strict JSON.",
            request_id=_canonical_request_id(actual_request_id),
            operation=operation,
        ) from exc
    request = decode_request(raw, registry=registry)
    return request, raw + b"\n"


__all__ = [
    "JSONValue",
    "MAX_INPUT_STRING_CODEPOINTS",
    "MAX_JSON_NESTING",
    "MAX_OPERATION_NAME_CODEPOINTS",
    "MAX_REQUEST_BYTES",
    "MAX_RESPONSE_BYTES",
    "PROTOCOL",
    "ProtocolError",
    "RequestEnvelope",
    "decode_request",
    "encode_request",
    "new_request_id",
]
