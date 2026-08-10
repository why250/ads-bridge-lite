"""Offline fake-server tests for protocol, dispatch, timeout, and request replay."""

from __future__ import annotations

import json
import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge._request_cache import RequestCache  # noqa: E402
from ads_bridge.dispatcher import MainThreadDispatcher, OperationHandler  # noqa: E402
from ads_bridge.errors import BridgeError  # noqa: E402
from ads_bridge.protocol import ProtocolError, RequestEnvelope, decode_request, encode_request  # noqa: E402
from ads_bridge.results import ExecutionResult, ExecutionState, encode_result  # noqa: E402


class _Clock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


class _FakeServer:
    """Synchronous framing adapter using the production dispatcher and request cache."""

    def __init__(
        self,
        handlers: Mapping[str, OperationHandler],
        *,
        clock: _Clock | None = None,
        cache_capacity: int = 128,
    ) -> None:
        self.clock = _Clock() if clock is None else clock
        self.dispatcher = MainThreadDispatcher(handlers, monotonic=self.clock)
        self.cache = RequestCache(cache_capacity)

    @staticmethod
    def _protocol_failure(error: ProtocolError) -> ExecutionResult:
        return ExecutionResult.failure(
            request_id=error.request_id,
            operation=error.operation,
            error=BridgeError.from_code(error.code, error.safe_message),
            execution_state=ExecutionState.NOT_STARTED,
            metadata={"replayed": False},
        )

    @staticmethod
    def _round_trip(result: ExecutionResult) -> ExecutionResult:
        value: Any = json.loads(encode_result(result).decode("utf-8"))
        if not isinstance(value, dict):
            raise TypeError("fake response did not decode to an object")
        return ExecutionResult.from_dict(value)

    def exchange(self, frame: bytes, *, received_at: float | None = None) -> ExecutionResult:
        """Decode one request frame and round-trip one production result frame."""

        if not frame.endswith(b"\n") or frame.count(b"\n") != 1:
            return self._round_trip(
                self._protocol_failure(ProtocolError("INVALID_REQUEST", "Exactly one request frame is required."))
            )
        try:
            request = decode_request(frame[:-1])
        except ProtocolError as exc:
            return self._round_trip(self._protocol_failure(exc))
        immediate = self.cache.begin(request)
        if immediate is not None:
            return self._round_trip(immediate)
        result = self.dispatcher.dispatch(
            request,
            received_at=self.clock.value if received_at is None else received_at,
        )
        return self._round_trip(self.cache.complete(request, result))

    def reserve(self, frame: bytes) -> RequestEnvelope:
        """Leave one valid request queued so duplicate in-progress behavior is observable."""

        request = decode_request(frame[:-1])
        immediate = self.cache.begin(request)
        if immediate is not None:
            raise RuntimeError("fake reserve expected a new request identity")
        return request

    def complete_reserved(self, request: RequestEnvelope) -> ExecutionResult:
        """Dispatch and complete a request previously accepted by reserve()."""

        result = self.dispatcher.dispatch(request, received_at=self.clock.value)
        return self._round_trip(self.cache.complete(request, result))


class RequestCacheFakeServerTests(unittest.TestCase):
    """Exercise exact identity, exception, timeout, replay, conflict, and bounds."""

    @staticmethod
    def _error(result: ExecutionResult) -> BridgeError:
        if result.error is None:
            raise AssertionError("expected a bridge error")
        return result.error

    def test_post_identity_protocol_error_never_reaches_dispatcher(self) -> None:
        calls = 0

        def handler(request: RequestEnvelope) -> dict[str, JSONValue]:
            nonlocal calls
            calls += 1
            return {"operation": request.operation}

        request, frame = encode_request("health")
        value = json.loads(frame)
        value["risk"] = "modify"
        invalid_frame = json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8") + b"\n"

        result = _FakeServer({"health": handler}).exchange(invalid_frame)

        self.assertEqual(self._error(result).code, "RISK_MISMATCH")
        self.assertEqual(result.request_id, request.request_id)
        self.assertEqual(result.operation, request.operation)
        self.assertEqual(result.metadata["replayed"], False)
        self.assertEqual(calls, 0)

    def test_handler_success_and_exception_cross_the_fake_server_boundary(self) -> None:
        request, frame = encode_request("health")
        succeeded = _FakeServer({"health": lambda incoming: {"request_id": incoming.request_id}}).exchange(frame)
        self.assertTrue(succeeded.ok)
        self.assertEqual(succeeded.data, {"request_id": request.request_id})
        self.assertEqual(succeeded.metadata["replayed"], False)

        def raising_handler(_request: RequestEnvelope) -> dict[str, JSONValue]:
            raise RuntimeError("private host exception text")

        _request, exception_frame = encode_request("health")
        failed = _FakeServer({"health": raising_handler}).exchange(exception_frame)
        self.assertEqual(self._error(failed).code, "ADS_API_ERROR")
        self.assertNotIn("private", self._error(failed).message)
        self.assertEqual(self._error(failed).details, {"exception_type": "RuntimeError"})

    def test_queue_and_running_timeouts_preserve_distinct_execution_states(self) -> None:
        clock = _Clock(1.0)

        def slow_handler(request: RequestEnvelope) -> dict[str, JSONValue]:
            clock.value = 1.2
            return {"operation": request.operation}

        server = _FakeServer({"health": slow_handler}, clock=clock)
        _queued_request, queued_frame = encode_request("health", deadline_ms=100)
        queued = server.exchange(queued_frame, received_at=0.8)
        self.assertEqual(self._error(queued).code, "DEADLINE_EXCEEDED")
        self.assertIs(queued.execution_state, ExecutionState.NOT_STARTED)

        clock.value = 1.0
        _running_request, running_frame = encode_request("health", deadline_ms=100)
        running = server.exchange(running_frame, received_at=1.0)
        self.assertEqual(self._error(running).code, "DEADLINE_EXCEEDED")
        self.assertIs(running.execution_state, ExecutionState.COMPLETION_UNKNOWN)

    def test_in_progress_replay_and_conflict_execute_handler_only_once(self) -> None:
        calls = 0

        def handler(request: RequestEnvelope) -> dict[str, JSONValue]:
            nonlocal calls
            calls += 1
            return {"calls": calls, "operation": request.operation}

        request_id = "00000000-0000-0000-0000-000000000707"
        request, frame = encode_request("health", request_id=request_id)
        server = _FakeServer({"health": handler, "capabilities": handler})
        reserved = server.reserve(frame)

        in_progress = server.exchange(frame)
        self.assertEqual(self._error(in_progress).code, "REQUEST_IN_PROGRESS")
        self.assertEqual(calls, 0)

        primary = server.complete_reserved(reserved)
        self.assertTrue(primary.ok)
        self.assertEqual(primary.metadata["replayed"], False)
        self.assertEqual(calls, 1)

        replay = server.exchange(frame)
        self.assertTrue(replay.ok)
        self.assertEqual(replay.data, primary.data)
        self.assertEqual(replay.metadata["replayed"], True)
        self.assertEqual(calls, 1)

        _conflicting_request, conflicting_frame = encode_request("capabilities", request_id=request.request_id)
        conflict = server.exchange(conflicting_frame)
        self.assertEqual(self._error(conflict).code, "REQUEST_ID_CONFLICT")
        self.assertEqual(calls, 1)
        self.assertEqual(server.cache.status()["request_cache_replay_count"], 1)
        self.assertEqual(server.cache.status()["request_cache_in_progress_count"], 1)
        self.assertEqual(server.cache.status()["request_cache_conflict_count"], 1)

    def test_runtime_activation_replay_and_conflict_execute_transition_once(self) -> None:
        calls = 0

        def activate(request: RequestEnvelope) -> dict[str, JSONValue]:
            nonlocal calls
            calls += 1
            return {"calls": calls, "release_sha256": request.payload["release_sha256"]}

        request_id = "00000000-0000-4000-8000-000000000709"
        payload = {"release_sha256": "b" * 64, "expected_current_release": "a" * 64}
        request, frame = encode_request("runtime.activate", payload=payload, request_id=request_id)
        server = _FakeServer({"runtime.activate": activate})

        primary = server.exchange(frame)
        replay = server.exchange(frame)
        conflicting_payload = {"release_sha256": "c" * 64, "expected_current_release": "a" * 64}
        _conflicting_request, conflicting_frame = encode_request(
            "runtime.activate",
            payload=conflicting_payload,
            request_id=request.request_id,
        )
        conflict = server.exchange(conflicting_frame)

        self.assertTrue(primary.ok)
        self.assertEqual(primary.metadata["replayed"], False)
        self.assertEqual(replay.data, primary.data)
        self.assertEqual(replay.metadata["replayed"], True)
        self.assertEqual(self._error(conflict).code, "REQUEST_ID_CONFLICT")
        self.assertEqual(calls, 1)

    def test_cache_capacity_saturates_on_active_and_evicts_completed_entries(self) -> None:
        calls = 0

        def handler(_request: RequestEnvelope) -> dict[str, JSONValue]:
            nonlocal calls
            calls += 1
            return {"calls": calls}

        server = _FakeServer({"health": handler}, cache_capacity=1)
        _first, first_frame = encode_request("health")
        _second, second_frame = encode_request("health")
        reserved = server.reserve(first_frame)

        saturated = server.exchange(second_frame)
        self.assertEqual(self._error(saturated).code, "QUEUE_FULL")
        self.assertEqual(calls, 0)

        server.complete_reserved(reserved)
        second = server.exchange(second_frame)
        self.assertTrue(second.ok)
        self.assertEqual(calls, 2)
        status = server.cache.status()
        self.assertEqual(status["request_cache_saturation_count"], 1)
        self.assertEqual(status["request_cache_eviction_count"], 1)
        self.assertEqual(status["request_cache_entry_count"], 1)

    def test_oversized_final_response_is_cached_as_bounded_failure(self) -> None:
        calls = 0

        def oversized_handler(_request: RequestEnvelope) -> dict[str, JSONValue]:
            nonlocal calls
            calls += 1
            return {"chunks": ["x" * 16_384 for _ in range(33)]}

        request_id = "00000000-0000-0000-0000-000000000708"
        _request, frame = encode_request("health", request_id=request_id)
        server = _FakeServer({"health": oversized_handler})

        primary = server.exchange(frame)
        replay = server.exchange(frame)

        self.assertEqual(self._error(primary).code, "RESPONSE_TOO_LARGE")
        self.assertEqual(primary.metadata["replayed"], False)
        self.assertEqual(self._error(replay).code, "RESPONSE_TOO_LARGE")
        self.assertEqual(replay.metadata["replayed"], True)
        self.assertEqual(calls, 1)


if __name__ == "__main__":
    unittest.main()
