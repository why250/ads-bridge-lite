"""Unit tests for the formal GUI-thread dispatcher state machine."""

from __future__ import annotations

import sys
import threading
import unittest
from collections.abc import Mapping
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.dispatcher import MainThreadDispatcher  # noqa: E402
from ads_bridge.errors import BridgeError, ErrorCategory  # noqa: E402
from ads_bridge.protocol import RequestEnvelope, encode_request  # noqa: E402
from ads_bridge.results import ExecutionResult, ExecutionState, ExecutionStatus  # noqa: E402


class _Clock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


class MainThreadDispatcherTests(unittest.TestCase):
    """Verify thread identity, serial execution, deadlines, and exception boundaries."""

    def _request(self, operation: str = "health", *, deadline_ms: int | None = None) -> RequestEnvelope:
        request, _ = encode_request(operation, deadline_ms=deadline_ms)
        return request

    def _error(self, result: ExecutionResult) -> BridgeError:
        self.assertIsNotNone(result.error)
        assert result.error is not None
        return result.error

    def _data(self, result: ExecutionResult) -> Mapping[str, JSONValue]:
        self.assertIsNotNone(result.data)
        assert result.data is not None
        return result.data

    def test_success_runs_fixed_handler_on_captured_thread(self) -> None:
        clock = _Clock(1.0)
        dispatcher = MainThreadDispatcher(
            {"health": lambda request: {"operation": request.operation, "thread_id": threading.get_ident()}},
            monotonic=clock,
        )

        result = dispatcher.dispatch(self._request(), received_at=0.999)
        self.assertTrue(result.ok)
        self.assertEqual(self._data(result)["operation"], "health")
        self.assertEqual(self._data(result)["thread_id"], dispatcher.gui_thread_id)
        self.assertEqual(dispatcher.probe()["request_count"], 1)

    def test_non_gui_thread_fails_before_handler(self) -> None:
        calls = 0

        def handler(request: RequestEnvelope) -> dict[str, JSONValue]:
            nonlocal calls
            calls += 1
            return {"operation": request.operation}

        dispatcher = MainThreadDispatcher({"health": handler})
        results: list[ExecutionResult] = []
        worker = threading.Thread(
            target=lambda: results.append(dispatcher.dispatch(self._request(), received_at=0.0)),
        )
        worker.start()
        worker.join()

        result = results[0]
        self.assertIs(result.status, ExecutionStatus.FAILED)
        self.assertIs(result.execution_state, ExecutionState.NOT_STARTED)
        self.assertEqual(self._error(result).code, "GUI_CAPABILITY_UNAVAILABLE")
        self.assertEqual(calls, 0)

    def test_queue_and_running_deadlines_have_distinct_execution_states(self) -> None:
        clock = _Clock(1.0)

        def slow_handler(request: RequestEnvelope) -> dict[str, JSONValue]:
            clock.value = 1.2
            return {"operation": request.operation}

        dispatcher = MainThreadDispatcher({"health": slow_handler}, monotonic=clock)
        queued = dispatcher.dispatch(self._request(deadline_ms=100), received_at=0.8)
        self.assertIs(queued.status, ExecutionStatus.TIMED_OUT)
        self.assertIs(queued.execution_state, ExecutionState.NOT_STARTED)
        self.assertTrue(self._error(queued).retryable)

        clock.value = 1.0
        running = dispatcher.dispatch(self._request(deadline_ms=100), received_at=1.0)
        self.assertIs(running.status, ExecutionStatus.TIMED_OUT)
        self.assertIs(running.execution_state, ExecutionState.COMPLETION_UNKNOWN)
        self.assertFalse(self._error(running).retryable)

    def test_handler_exception_and_typed_domain_failure_are_marshaled(self) -> None:
        def raising_handler(request: RequestEnvelope) -> dict[str, JSONValue]:
            raise RuntimeError("sensitive exception text must not cross the boundary")

        dispatcher = MainThreadDispatcher({"health": raising_handler}, monotonic=_Clock())
        raised = dispatcher.dispatch(self._request(), received_at=0.0)
        raised_error = self._error(raised)
        self.assertEqual(raised_error.code, "ADS_API_ERROR")
        self.assertNotIn("sensitive", raised_error.message)
        self.assertEqual(raised_error.details, {"exception_type": "RuntimeError"})

        domain_error = BridgeError.from_code("NO_ACTIVE_WORKSPACE", "No active workspace.")
        dispatcher = MainThreadDispatcher({"health": lambda request: domain_error}, monotonic=_Clock())
        domain = dispatcher.dispatch(self._request(), received_at=0.0)
        self.assertIs(self._error(domain).category, ErrorCategory.HOST_STATE)
        self.assertIs(domain.execution_state, ExecutionState.COMPLETED)

    def test_missing_unregistered_and_reentrant_handlers_fail_closed(self) -> None:
        dispatcher = MainThreadDispatcher({}, monotonic=_Clock())
        missing = dispatcher.dispatch(self._request(), received_at=0.0)
        self.assertEqual(self._error(missing).code, "DISPATCHER_UNAVAILABLE")

        with self.assertRaisesRegex(ValueError, "outside the fixed registry"):
            MainThreadDispatcher({"raw.python": lambda request: {}})

        nested_results: list[ExecutionResult] = []

        def reentrant_handler(request: RequestEnvelope) -> dict[str, JSONValue]:
            nested_results.append(dispatcher_with_handler.dispatch(request, received_at=0.0))
            return {"outer": True}

        dispatcher_with_handler = MainThreadDispatcher({"health": reentrant_handler}, monotonic=_Clock())
        outer = dispatcher_with_handler.dispatch(self._request(), received_at=0.0)
        self.assertTrue(outer.ok)
        nested = nested_results[0]
        self.assertEqual(self._error(nested).code, "REQUEST_IN_PROGRESS")
        self.assertEqual(dispatcher_with_handler.probe()["max_active_handlers"], 1)

    def test_runtime_handler_swap_is_gui_thread_quiescent_and_updates_identity(self) -> None:
        dispatcher: MainThreadDispatcher

        def activate(_request: RequestEnvelope) -> dict[str, JSONValue]:
            dispatcher.replace_handlers(
                {"health": lambda request: {"release": "b", "operation": request.operation}},
                runtime_identity={"release_sha256": "b" * 64, "generation": 2},
                from_current_handler=True,
            )
            return {"changed": True}

        dispatcher = MainThreadDispatcher(
            {"runtime.activate": activate},
            monotonic=_Clock(),
            runtime_identity={"release_sha256": "a" * 64, "generation": 1},
        )
        activation_request, _ = encode_request(
            "runtime.activate",
            payload={"release_sha256": "b" * 64, "expected_current_release": "a" * 64},
        )
        activated = dispatcher.dispatch(activation_request, received_at=0.0)
        self.assertTrue(activated.ok)
        self.assertEqual(activated.metadata["runtime"], {"release_sha256": "b" * 64, "generation": 2})
        health = dispatcher.dispatch(self._request(), received_at=0.0)
        self.assertEqual(self._data(health)["release"], "b")
        self.assertEqual(dispatcher.probe()["runtime"], {"release_sha256": "b" * 64, "generation": 2})

        with self.assertRaisesRegex(ValueError, "outside the fixed registry"):
            dispatcher.replace_handlers(
                {"raw.python": lambda request: {}},
                runtime_identity=None,
            )


if __name__ == "__main__":
    unittest.main()
