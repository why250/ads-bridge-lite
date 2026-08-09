"""Transport-neutral execution results and strict response envelopes."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final
from uuid import UUID

from ads_bridge._json import JSONModelError, JSONValue, copy_json_object
from ads_bridge.errors import BridgeError
from ads_bridge.protocol import MAX_RESPONSE_BYTES, PROTOCOL, RequestEnvelope

MAX_WARNINGS: Final = 16
MAX_WARNING_CODEPOINTS: Final = 1_024
_RESULT_FIELDS: Final = frozenset(
    {"protocol", "request_id", "operation", "ok", "status", "data", "error", "warnings", "meta"}
)
_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")


class ResultValidationError(ValueError):
    """A result or response envelope violated its model invariants."""


class ExecutionStatus(StrEnum):
    """Terminal status visible to callers."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"


class ExecutionState(StrEnum):
    """Best-known execution state when a terminal result is emitted."""

    NOT_STARTED = "not_started"
    COMPLETED = "completed"
    COMPLETION_UNKNOWN = "completion_unknown"


def _is_canonical_request_id(value: str) -> bool:
    try:
        parsed = UUID(value)
    except (AttributeError, ValueError):
        return False
    return len(value) == 36 and str(parsed) == value


def _is_operation_name(value: str) -> bool:
    return len(value) <= 128 and _OPERATION_NAME_PATTERN.fullmatch(value) is not None


def _normalize_warnings(warnings: Iterable[str]) -> tuple[str, ...]:
    normalized = tuple(warnings)
    if len(normalized) > MAX_WARNINGS:
        raise ResultValidationError(f"result cannot contain more than {MAX_WARNINGS} warnings")
    if any(not isinstance(item, str) or len(item) > MAX_WARNING_CODEPOINTS for item in normalized):
        raise ResultValidationError("result warning is not a bounded string")
    return normalized


@dataclass(frozen=True)
class ExecutionResult:
    """Validated success, failure, or timeout independent of its transport."""

    request_id: str | None
    operation: str | None
    status: ExecutionStatus
    execution_state: ExecutionState
    data: Mapping[str, JSONValue] | None = None
    error: BridgeError | None = None
    warnings: tuple[str, ...] = ()
    metadata: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Enforce identity, terminal-state, and JSON safety invariants."""

        if self.request_id is not None and (
            not isinstance(self.request_id, str) or not _is_canonical_request_id(self.request_id)
        ):
            raise ResultValidationError("result request_id must be a canonical lowercase UUID or None")
        if self.operation is not None and (
            not isinstance(self.operation, str) or not _is_operation_name(self.operation)
        ):
            raise ResultValidationError("result operation must be a bounded lowercase dotted name or None")
        if not isinstance(self.status, ExecutionStatus):
            raise TypeError("result status must be an ExecutionStatus")
        if not isinstance(self.execution_state, ExecutionState):
            raise TypeError("result execution_state must be an ExecutionState")

        if self.status is ExecutionStatus.SUCCEEDED:
            if self.execution_state is not ExecutionState.COMPLETED:
                raise ResultValidationError("successful result must have completed execution")
            if self.data is None or self.error is not None:
                raise ResultValidationError("successful result requires data and forbids error")
        else:
            if self.data is not None or self.error is None:
                raise ResultValidationError("failed or timed-out result requires error and forbids data")
        if self.status is ExecutionStatus.TIMED_OUT:
            if self.error is None or self.error.code != "DEADLINE_EXCEEDED":
                raise ResultValidationError("timed-out result requires DEADLINE_EXCEEDED")
            if self.execution_state not in {ExecutionState.NOT_STARTED, ExecutionState.COMPLETION_UNKNOWN}:
                raise ResultValidationError("timed-out result has an invalid execution state")
        if self.status is ExecutionStatus.FAILED and self.error is not None and self.error.code == "DEADLINE_EXCEEDED":
            raise ResultValidationError("DEADLINE_EXCEEDED must use timed_out status")

        if self.data is not None:
            try:
                data = copy_json_object(self.data, path="result.data")
            except JSONModelError as exc:
                raise ResultValidationError(str(exc)) from exc
            object.__setattr__(self, "data", data)
        try:
            metadata = copy_json_object(self.metadata, path="result.metadata")
        except JSONModelError as exc:
            raise ResultValidationError(str(exc)) from exc
        if "execution_state" in metadata:
            raise ResultValidationError("result metadata cannot replace execution_state")
        object.__setattr__(self, "metadata", metadata)
        object.__setattr__(self, "warnings", _normalize_warnings(self.warnings))

    @property
    def ok(self) -> bool:
        """Return whether the operation succeeded."""

        return self.status is ExecutionStatus.SUCCEEDED

    @classmethod
    def success(
        cls,
        request: RequestEnvelope,
        *,
        data: Mapping[str, JSONValue],
        warnings: Iterable[str] = (),
        metadata: Mapping[str, JSONValue] | None = None,
    ) -> ExecutionResult:
        """Build a successful result using identity from a validated request."""

        return cls(
            request_id=request.request_id,
            operation=request.operation,
            status=ExecutionStatus.SUCCEEDED,
            execution_state=ExecutionState.COMPLETED,
            data=data,
            warnings=tuple(warnings),
            metadata={} if metadata is None else metadata,
        )

    @classmethod
    def failure(
        cls,
        *,
        request_id: str | None,
        operation: str | None,
        error: BridgeError,
        execution_state: ExecutionState,
        warnings: Iterable[str] = (),
        metadata: Mapping[str, JSONValue] | None = None,
    ) -> ExecutionResult:
        """Build a failure or timeout while preserving the best-known identity."""

        status = ExecutionStatus.TIMED_OUT if error.code == "DEADLINE_EXCEEDED" else ExecutionStatus.FAILED
        return cls(
            request_id=request_id,
            operation=operation,
            status=status,
            execution_state=execution_state,
            error=error,
            warnings=tuple(warnings),
            metadata={} if metadata is None else metadata,
        )

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ExecutionResult:
        """Parse an exact versioned result envelope from a trusted framing layer."""

        if set(value) != _RESULT_FIELDS:
            raise ResultValidationError("result fields do not match the protocol schema")
        if value["protocol"] != PROTOCOL:
            raise ResultValidationError("result protocol is unsupported")
        if type(value["ok"]) is not bool:
            raise ResultValidationError("result ok field must be a boolean")
        status_value = value["status"]
        if not isinstance(status_value, str):
            raise ResultValidationError("result status is invalid")
        try:
            status = ExecutionStatus(status_value)
        except (TypeError, ValueError) as exc:
            raise ResultValidationError("result status is invalid") from exc
        request_id = value["request_id"]
        operation = value["operation"]
        if request_id is not None and not isinstance(request_id, str):
            raise ResultValidationError("result request_id has an invalid type")
        if operation is not None and not isinstance(operation, str):
            raise ResultValidationError("result operation has an invalid type")
        warnings = value["warnings"]
        meta = value["meta"]
        if not isinstance(warnings, list) or not isinstance(meta, Mapping):
            raise ResultValidationError("result warnings or meta has an invalid type")
        meta_copy = dict(meta)
        try:
            execution_state = ExecutionState(meta_copy.pop("execution_state"))
        except (KeyError, TypeError, ValueError) as exc:
            raise ResultValidationError("result execution_state is invalid") from exc

        data_value = value["data"]
        error_value = value["error"]
        data: Mapping[str, JSONValue] | None
        error: BridgeError | None
        if data_value is None:
            data = None
        elif isinstance(data_value, Mapping):
            try:
                data = copy_json_object(data_value, path="result.data")
            except JSONModelError as exc:
                raise ResultValidationError(str(exc)) from exc
        else:
            raise ResultValidationError("result data must be an object or null")
        if error_value is None:
            error = None
        elif isinstance(error_value, Mapping):
            error = BridgeError.from_dict(error_value)
        else:
            raise ResultValidationError("result error must be an object or null")

        result = cls(
            request_id=request_id,
            operation=operation,
            status=status,
            execution_state=execution_state,
            data=data,
            error=error,
            warnings=tuple(warnings),
            metadata=meta_copy,
        )
        if value["ok"] is not result.ok:
            raise ResultValidationError("result ok and status fields are inconsistent")
        return result

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh versioned response envelope."""

        metadata = copy_json_object(self.metadata, path="result.metadata")
        metadata["execution_state"] = self.execution_state.value
        return {
            "protocol": PROTOCOL,
            "request_id": self.request_id,
            "operation": self.operation,
            "ok": self.ok,
            "status": self.status.value,
            "data": None if self.data is None else copy_json_object(self.data, path="result.data"),
            "error": None if self.error is None else self.error.to_dict(),
            "warnings": list(self.warnings),
            "meta": metadata,
        }


def encode_result(result: ExecutionResult) -> bytes:
    """Encode one bounded newline-delimited result frame."""

    if not isinstance(result, ExecutionResult):
        raise TypeError("result must be an ExecutionResult")
    raw = json.dumps(
        result.to_dict(),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ResultValidationError("result exceeds the response byte limit")
    return raw + b"\n"


__all__ = [
    "MAX_WARNINGS",
    "MAX_WARNING_CODEPOINTS",
    "ExecutionResult",
    "ExecutionState",
    "ExecutionStatus",
    "ResultValidationError",
    "encode_result",
]
