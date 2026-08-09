"""Unit tests for fail-closed Addon capability and lifecycle ownership."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.addon as addon_module  # noqa: E402
from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.addon import AddonLifecycle, probe_qt_capability, validate_socket_path  # noqa: E402
from ads_bridge.dispatcher import MainThreadDispatcher  # noqa: E402
from ads_bridge.protocol import RequestEnvelope  # noqa: E402


class _FakeEndpoint:
    def __init__(self, socket_path: str, dispatcher: MainThreadDispatcher) -> None:
        self.socket_path = socket_path
        self.dispatcher = dispatcher
        self.running = True
        self.stop_count = 0

    def status(self) -> dict[str, JSONValue]:
        return {
            "running": self.running,
            "socket_path": self.socket_path,
            "available_operations": list(self.dispatcher.available_operations),
        }

    def stop(self) -> dict[str, JSONValue]:
        self.stop_count += 1
        self.running = False
        return {"running": False, "already_stopped": False, "socket_path": self.socket_path}


class AddonLifecycleTests(unittest.TestCase):
    """Verify exact duplicate start, replacement refusal, and clean restart."""

    @staticmethod
    def _handler(request: RequestEnvelope) -> dict[str, JSONValue]:
        return {"operation": request.operation}

    def test_capability_fails_closed_without_ads_qt_context(self) -> None:
        capability = probe_qt_capability()

        self.assertFalse(capability["available"])
        self.assertIsNone(capability["fallback"])
        self.assertIn(capability["reason"], {"pyside2_unavailable", "qt_application_unavailable"})

    def test_endpoint_admission_enforces_connection_and_pending_limits(self) -> None:
        admission = addon_module._EndpointAdmission(connection_limit=2, pending_request_limit=2)

        self.assertTrue(admission.connection_opened())
        self.assertTrue(admission.connection_opened())
        self.assertFalse(admission.connection_opened())
        self.assertTrue(admission.request_enqueued())
        self.assertTrue(admission.request_enqueued())
        self.assertFalse(admission.request_enqueued())
        self.assertEqual(
            admission.status(),
            {
                "connection_count": 2,
                "connection_limit": 2,
                "max_connection_count": 2,
                "rejected_connection_count": 1,
                "pending_request_count": 2,
                "pending_request_limit": 2,
                "max_pending_request_count": 2,
                "queue_full_count": 1,
            },
        )

        admission.request_dequeued()
        admission.connection_closed()
        self.assertEqual(admission.status()["pending_request_count"], 1)
        self.assertEqual(admission.status()["connection_count"], 1)

    def test_endpoint_admission_rejects_invalid_limits_and_counter_underflow(self) -> None:
        with self.assertRaisesRegex(ValueError, "connection limit"):
            addon_module._EndpointAdmission(connection_limit=0)
        with self.assertRaisesRegex(ValueError, "pending request limit"):
            addon_module._EndpointAdmission(pending_request_limit=0)

        admission = addon_module._EndpointAdmission()
        with self.assertRaisesRegex(RuntimeError, "connection.*underflow"):
            admission.connection_closed()
        with self.assertRaisesRegex(RuntimeError, "pending request.*underflow"):
            admission.request_dequeued()

    def test_relative_socket_path_is_rejected_before_host_checks(self) -> None:
        with self.assertRaisesRegex(ValueError, "absolute Unix path"):
            validate_socket_path("relative/endpoint.sock")

    def test_start_duplicate_stop_and_restart_are_deterministic(self) -> None:
        created: list[_FakeEndpoint] = []

        def factory(socket_path: str, dispatcher: MainThreadDispatcher) -> _FakeEndpoint:
            endpoint = _FakeEndpoint(socket_path, dispatcher)
            created.append(endpoint)
            return endpoint

        lifecycle = AddonLifecycle(factory)
        handlers = {"health": self._handler}
        first = lifecycle.start("/runtime/endpoint.sock", handlers)
        duplicate = lifecycle.start("/runtime/endpoint.sock", handlers)

        self.assertFalse(first["already_running"])
        self.assertTrue(duplicate["already_running"])
        self.assertEqual(len(created), 1)
        stopped = lifecycle.stop()
        self.assertFalse(stopped["running"])
        self.assertEqual(created[0].stop_count, 1)
        restarted = lifecycle.start("/runtime/endpoint.sock", handlers)
        self.assertFalse(restarted["already_running"])
        self.assertEqual(len(created), 2)

    def test_live_configuration_cannot_be_replaced(self) -> None:
        lifecycle = AddonLifecycle(_FakeEndpoint)
        first_handler = self._handler
        lifecycle.start("/runtime/endpoint.sock", {"health": first_handler})

        with self.assertRaisesRegex(RuntimeError, "already running"):
            lifecycle.start("/runtime/other.sock", {"health": first_handler})
        with self.assertRaisesRegex(RuntimeError, "already running"):
            lifecycle.start("/runtime/endpoint.sock", {"health": lambda request: {}})

    def test_stop_is_idempotent_and_factory_failure_does_not_publish_state(self) -> None:
        def failing_factory(socket_path: str, dispatcher: MainThreadDispatcher) -> _FakeEndpoint:
            raise RuntimeError("factory failed")

        lifecycle = AddonLifecycle(failing_factory)
        with self.assertRaisesRegex(RuntimeError, "factory failed"):
            lifecycle.start("/runtime/endpoint.sock", {"health": self._handler})
        self.assertFalse(lifecycle.status()["running"])
        self.assertTrue(lifecycle.stop()["already_stopped"])


if __name__ == "__main__":
    unittest.main()
