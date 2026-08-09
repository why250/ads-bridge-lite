"""Bounded request-ID admission and final-response replay cache."""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass
from typing import Final

from ads_bridge._json import JSONValue
from ads_bridge.errors import BridgeError
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.results import ExecutionResult, ExecutionState, ResultValidationError, encode_result

MAX_REQUEST_CACHE_ENTRIES: Final = 128
_MAX_CONFIGURED_CACHE_ENTRIES: Final = 4_096


@dataclass(frozen=True)
class _RequestCacheEntry:
    fingerprint: bytes
    replay_result: ExecutionResult | None = None


def _request_fingerprint(request: RequestEnvelope) -> bytes:
    value: dict[str, JSONValue] = {
        "protocol": request.protocol,
        "operation": request.operation,
        "risk": request.risk.value,
        "deadline_ms": request.deadline_ms,
        "target": request.target,
        "payload": request.payload,
    }
    canonical = json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).digest()


def _copy_with_replayed(result: ExecutionResult, *, replayed: bool) -> ExecutionResult:
    metadata = dict(result.metadata)
    metadata["replayed"] = replayed
    return ExecutionResult(
        request_id=result.request_id,
        operation=result.operation,
        status=result.status,
        execution_state=result.execution_state,
        data=result.data,
        error=result.error,
        warnings=result.warnings,
        metadata=metadata,
    )


def _failure(request: RequestEnvelope, code: str, message: str) -> ExecutionResult:
    return ExecutionResult.failure(
        request_id=request.request_id,
        operation=request.operation,
        error=BridgeError.from_code(code, message),
        execution_state=ExecutionState.NOT_STARTED,
        metadata={"replayed": False},
    )


def _bounded_replay_pair(request: RequestEnvelope, result: ExecutionResult) -> tuple[ExecutionResult, ExecutionResult]:
    primary = _copy_with_replayed(result, replayed=False)
    replay = _copy_with_replayed(result, replayed=True)
    try:
        encode_result(primary)
        encode_result(replay)
    except ResultValidationError:
        fallback = ExecutionResult.failure(
            request_id=request.request_id,
            operation=request.operation,
            error=BridgeError.from_code(
                "RESPONSE_TOO_LARGE",
                "Structured operation result exceeds the response byte limit.",
            ),
            execution_state=ExecutionState.COMPLETED,
        )
        primary = _copy_with_replayed(fallback, replayed=False)
        replay = _copy_with_replayed(fallback, replayed=True)
    return primary, replay


class RequestCache:
    """Admit each request ID once and retain a bounded final replay result."""

    def __init__(self, capacity: int = MAX_REQUEST_CACHE_ENTRIES) -> None:
        """Create an empty cache with deterministic completed-entry eviction."""

        if type(capacity) is not int or not 1 <= capacity <= _MAX_CONFIGURED_CACHE_ENTRIES:
            raise ValueError("request cache capacity must be a bounded positive integer")
        self._capacity = capacity
        self._entries: OrderedDict[str, _RequestCacheEntry] = OrderedDict()
        self._max_entry_count = 0
        self._replay_count = 0
        self._in_progress_count = 0
        self._conflict_count = 0
        self._saturation_count = 0
        self._eviction_count = 0

    def begin(self, request: RequestEnvelope) -> ExecutionResult | None:
        """Reserve a new request or return an immediate replay/conflict result."""

        if not isinstance(request, RequestEnvelope):
            raise TypeError("request cache input must be a RequestEnvelope")
        fingerprint = _request_fingerprint(request)
        existing = self._entries.get(request.request_id)
        if existing is not None:
            if existing.fingerprint != fingerprint:
                self._conflict_count += 1
                return _failure(
                    request,
                    "REQUEST_ID_CONFLICT",
                    "Request ID is already associated with a different normalized request.",
                )
            if existing.replay_result is None:
                self._in_progress_count += 1
                return _failure(
                    request,
                    "REQUEST_IN_PROGRESS",
                    "The same normalized request is already queued or running.",
                )
            self._replay_count += 1
            self._entries.move_to_end(request.request_id)
            return _copy_with_replayed(existing.replay_result, replayed=True)

        if len(self._entries) >= self._capacity and not self._evict_oldest_completed():
            self._saturation_count += 1
            return _failure(
                request,
                "QUEUE_FULL",
                "Request replay cache capacity is exhausted by active requests.",
            )
        self._entries[request.request_id] = _RequestCacheEntry(fingerprint=fingerprint)
        self._max_entry_count = max(self._max_entry_count, len(self._entries))
        return None

    def complete(self, request: RequestEnvelope, result: ExecutionResult) -> ExecutionResult:
        """Store one bounded final replay result and return its primary response."""

        if not isinstance(request, RequestEnvelope):
            raise TypeError("completed request must be a RequestEnvelope")
        if not isinstance(result, ExecutionResult):
            raise TypeError("completed result must be an ExecutionResult")
        if result.request_id != request.request_id or result.operation != request.operation:
            raise ValueError("completed result identity does not match its request")
        existing = self._entries.get(request.request_id)
        if existing is None or existing.replay_result is not None:
            raise RuntimeError("request cache completion does not match one active reservation")
        primary, replay = _bounded_replay_pair(request, result)
        self._entries[request.request_id] = _RequestCacheEntry(
            fingerprint=existing.fingerprint,
            replay_result=replay,
        )
        self._entries.move_to_end(request.request_id)
        return primary

    def abandon(self, request: RequestEnvelope) -> bool:
        """Remove one not-started reservation after downstream admission refuses it."""

        if not isinstance(request, RequestEnvelope):
            raise TypeError("abandoned request must be a RequestEnvelope")
        existing = self._entries.get(request.request_id)
        if existing is None or existing.replay_result is not None:
            return False
        if existing.fingerprint != _request_fingerprint(request):
            raise RuntimeError("request cache abandon fingerprint mismatch")
        del self._entries[request.request_id]
        return True

    def clear(self) -> None:
        """Forget all instance-local request identities during endpoint shutdown."""

        self._entries.clear()

    def status(self) -> dict[str, JSONValue]:
        """Return bounded non-secret cache counts for endpoint status."""

        completed = sum(entry.replay_result is not None for entry in self._entries.values())
        return {
            "request_cache_entry_count": len(self._entries),
            "request_cache_capacity": self._capacity,
            "request_cache_max_entry_count": self._max_entry_count,
            "request_cache_active_count": len(self._entries) - completed,
            "request_cache_completed_count": completed,
            "request_cache_replay_count": self._replay_count,
            "request_cache_in_progress_count": self._in_progress_count,
            "request_cache_conflict_count": self._conflict_count,
            "request_cache_saturation_count": self._saturation_count,
            "request_cache_eviction_count": self._eviction_count,
        }

    def _evict_oldest_completed(self) -> bool:
        completed_request_id: str | None = None
        for request_id, entry in self._entries.items():
            if entry.replay_result is not None:
                completed_request_id = request_id
                break
        if completed_request_id is None:
            return False
        del self._entries[completed_request_id]
        self._eviction_count += 1
        return True


__all__ = ["MAX_REQUEST_CACHE_ENTRIES", "RequestCache"]
