"""Unit tests for fail-closed Addon capability and lifecycle ownership."""

from __future__ import annotations

import atexit
import errno
import os
import stat
import sys
import unittest
from collections.abc import Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.addon as addon_module  # noqa: E402
from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.addon import AddonLifecycle, probe_qt_capability, validate_socket_path  # noqa: E402
from ads_bridge.dispatcher import MainThreadDispatcher, OperationHandler  # noqa: E402
from ads_bridge.operations import RAW_DEMO_OPERATION_REGISTRY  # noqa: E402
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

    def replace_handlers(
        self,
        handlers: Mapping[str, OperationHandler],
        *,
        runtime_identity: Mapping[str, JSONValue] | None,
        from_current_handler: bool,
    ) -> None:
        self.dispatcher.replace_handlers(
            handlers,
            runtime_identity=runtime_identity,
            from_current_handler=from_current_handler,
        )


class _FakeBoundSignal:
    def __init__(self, callbacks: list[Callable[[], None]], events: list[Callable[[], None]]) -> None:
        self._callbacks = callbacks
        self._events = events

    def connect(self, callback: Callable[[], None], _connection_type: object) -> None:
        self._callbacks.append(callback)

    def emit(self) -> None:
        self._events.extend(self._callbacks)


class _FakeSignalDescriptor:
    def __init__(self, events: list[Callable[[], None]]) -> None:
        self._events = events
        self._name = ""

    def __set_name__(self, _owner: type[object], name: str) -> None:
        self._name = name

    def __get__(self, instance: Any, _owner: type[object]) -> _FakeBoundSignal:
        callbacks = instance.__dict__.setdefault(f"_{self._name}_callbacks", [])
        return _FakeBoundSignal(callbacks, self._events)


class _FakeQObject:
    def __init__(self) -> None:
        self.thread: object | None = None
        self.deleted = False

    def moveToThread(self, thread: object) -> None:
        self.thread = thread

    def deleteLater(self) -> None:
        self.deleted = True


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

    def test_gui_callback_is_queued_to_application_thread_and_can_be_cancelled(self) -> None:
        events: list[Callable[[], None]] = []
        application_thread = object()

        class _Application:
            @staticmethod
            def thread() -> object:
                return application_thread

        class _CoreApplication:
            @staticmethod
            def instance() -> _Application:
                return _Application()

        runtime = addon_module._QtRuntime(
            QCoreApplication=_CoreApplication,
            QObject=_FakeQObject,
            QThread=object,
            Qt=type("Qt", (), {"QueuedConnection": 1}),
            Signal=lambda: _FakeSignalDescriptor(events),
            Slot=lambda: lambda function: function,
            QLocalServer=object,
            QLocalSocket=object,
        )
        delivered: list[str] = []
        first = addon_module._QueuedGuiCallback(lambda: delivered.append("first"), runtime=runtime)

        self.assertEqual(delivered, [])
        callback = events.pop(0)
        self.assertTrue(callable(callback))
        callback()
        self.assertEqual(delivered, ["first"])
        self.assertFalse(first.cancel())

        second = addon_module._QueuedGuiCallback(lambda: delivered.append("second"), runtime=runtime)
        self.assertTrue(second.cancel())
        cancelled_callback = events.pop(0)
        self.assertTrue(callable(cancelled_callback))
        cancelled_callback()
        self.assertEqual(delivered, ["first"])

    def test_relative_socket_path_is_rejected_before_host_checks(self) -> None:
        with self.assertRaisesRegex(ValueError, "absolute Unix path"):
            validate_socket_path("relative/endpoint.sock")

    def test_stale_recovery_removes_only_the_validated_socket_identity(self) -> None:
        assert_lock_identity = mock.Mock()
        process_lock = cast(
            addon_module._EndpointProcessLock,
            SimpleNamespace(assert_path_identity=assert_lock_identity),
        )
        identity = addon_module._FileIdentity(11, 23)
        with (
            mock.patch.object(os.path, "lexists", return_value=True),
            mock.patch.object(addon_module, "_owned_socket_identity", return_value=identity),
            mock.patch.object(addon_module, "_probe_stale_socket") as probe,
            mock.patch.object(addon_module, "_remove_exact_owned_socket", return_value=True) as remover,
        ):
            recovered = addon_module._recover_stale_socket("/runtime/endpoint.sock", process_lock)

        self.assertTrue(recovered)
        self.assertEqual(assert_lock_identity.call_count, 2)
        probe.assert_called_once_with("/runtime/endpoint.sock")
        remover.assert_called_once_with("/runtime/endpoint.sock", identity)

    def test_live_listener_is_never_recovered(self) -> None:
        process_lock = cast(
            addon_module._EndpointProcessLock,
            SimpleNamespace(assert_path_identity=mock.Mock()),
        )
        identity = addon_module._FileIdentity(11, 23)
        with (
            mock.patch.object(os.path, "lexists", return_value=True),
            mock.patch.object(addon_module, "_owned_socket_identity", return_value=identity),
            mock.patch.object(
                addon_module,
                "_probe_stale_socket",
                side_effect=RuntimeError("live listener"),
            ),
            mock.patch.object(addon_module, "_remove_exact_owned_socket") as remover,
            self.assertRaisesRegex(RuntimeError, "live listener"),
        ):
            addon_module._recover_stale_socket("/runtime/endpoint.sock", process_lock)

        remover.assert_not_called()

    def test_exact_socket_removal_rejects_changed_or_unsafe_path(self) -> None:
        socket_path = "/runtime/endpoint.sock"
        parent_path = Path(socket_path).parent
        safe_socket = SimpleNamespace(
            st_mode=stat.S_IFSOCK | 0o600,
            st_uid=1000,
            st_nlink=1,
            st_dev=11,
            st_ino=23,
        )
        safe_parent = SimpleNamespace(st_dev=11)

        unsafe_values = (
            ("identity", safe_socket, addon_module._FileIdentity(11, 24)),
            ("type", SimpleNamespace(**{**vars(safe_socket), "st_mode": stat.S_IFREG | 0o600}), None),
            ("owner", SimpleNamespace(**{**vars(safe_socket), "st_uid": 2000}), None),
            ("link", SimpleNamespace(**{**vars(safe_socket), "st_nlink": 2}), None),
            ("mode", SimpleNamespace(**{**vars(safe_socket), "st_mode": stat.S_IFSOCK | 0o660}), None),
            ("device", SimpleNamespace(**{**vars(safe_socket), "st_dev": 12}), None),
        )
        for label, socket_metadata, expected_identity in unsafe_values:
            with self.subTest(label=label):
                identity = expected_identity or addon_module._FileIdentity(
                    socket_metadata.st_dev, socket_metadata.st_ino
                )

                def metadata(path: object, tested_socket: object = socket_metadata) -> object:
                    return safe_parent if path == parent_path else tested_socket

                with (
                    mock.patch.object(os.path, "lexists", return_value=True),
                    mock.patch.object(os, "getuid", return_value=1000, create=True),
                    mock.patch.object(os, "lstat", side_effect=metadata),
                    mock.patch.object(os, "unlink") as unlinker,
                    self.assertRaises(RuntimeError),
                ):
                    addon_module._remove_exact_owned_socket(socket_path, identity)
                unlinker.assert_not_called()

    def test_endpoint_lock_contention_fails_before_stale_recovery(self) -> None:
        directory = SimpleNamespace(
            st_mode=stat.S_IFDIR | 0o700,
            st_uid=1000,
            st_dev=11,
            st_ino=23,
        )
        fcntl_module = SimpleNamespace(
            LOCK_EX=1,
            LOCK_NB=2,
            LOCK_UN=4,
            flock=mock.Mock(side_effect=BlockingIOError(errno.EAGAIN, "held")),
        )
        with (
            mock.patch.object(addon_module, "import_module", return_value=fcntl_module),
            mock.patch.object(os, "getuid", return_value=1000, create=True),
            mock.patch.object(os, "O_NOFOLLOW", 8, create=True),
            mock.patch.object(os, "O_DIRECTORY", 16, create=True),
            mock.patch.object(os, "open", return_value=7),
            mock.patch.object(os, "fstat", return_value=directory),
            mock.patch.object(os, "lstat", return_value=directory),
            mock.patch.object(os, "close") as closer,
            self.assertRaisesRegex(RuntimeError, "another process holds"),
        ):
            addon_module._EndpointProcessLock.acquire("/runtime/endpoint.sock")

        closer.assert_called_once_with(7)

    def test_normal_stop_unregisters_exit_cleanup_and_releases_lock(self) -> None:
        endpoint: Any = object.__new__(addon_module._QtLocalEndpoint)
        endpoint._closed = False
        endpoint.socket_path = "/runtime/endpoint.sock"
        endpoint._connections = {}
        endpoint._server = SimpleNamespace(close=mock.Mock())
        endpoint._atexit_registered = True
        assert_lock_identity = mock.Mock()
        release_lock = mock.Mock()
        endpoint._process_lock = SimpleNamespace(
            assert_path_identity=assert_lock_identity,
            release=release_lock,
        )
        endpoint._socket_identity = addon_module._FileIdentity(11, 23)
        endpoint._request_cache = SimpleNamespace(clear=mock.Mock())
        endpoint._application = SimpleNamespace(aboutToQuit=SimpleNamespace(disconnect=mock.Mock()))
        endpoint._response_count = 3

        with (
            mock.patch.object(atexit, "unregister") as unregister,
            mock.patch.object(addon_module, "_remove_exact_owned_socket", return_value=True) as remover,
        ):
            result = endpoint.stop()

        self.assertFalse(result["running"])
        self.assertTrue(endpoint._closed)
        self.assertFalse(endpoint._atexit_registered)
        unregister.assert_called_once_with(endpoint._cleanup_on_process_exit)
        remover.assert_called_once_with(endpoint.socket_path, endpoint._socket_identity)
        assert_lock_identity.assert_called_once_with()
        release_lock.assert_called_once_with()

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

    def test_explicit_registry_is_installed_and_cannot_change_while_running(self) -> None:
        lifecycle = AddonLifecycle(_FakeEndpoint)
        handlers = {"script.execute": self._handler}

        result = lifecycle.start(
            "/runtime/endpoint.sock",
            handlers,
            registry=RAW_DEMO_OPERATION_REGISTRY,
        )

        self.assertEqual(result["available_operations"], ["script.execute"])
        with self.assertRaisesRegex(RuntimeError, "already running"):
            lifecycle.start("/runtime/endpoint.sock", handlers)

    def test_controlled_handler_replacement_preserves_the_endpoint(self) -> None:
        lifecycle = AddonLifecycle(_FakeEndpoint)
        lifecycle.start("/runtime/endpoint.sock", {"health": self._handler})

        def replacement(request: RequestEnvelope) -> dict[str, JSONValue]:
            return {"replacement": request.operation}

        lifecycle.replace_handlers(
            {"health": replacement},
            runtime_identity={"release_sha256": "b" * 64},
            from_current_handler=False,
        )

        self.assertEqual(lifecycle.status()["available_operations"], ["health"])
        with self.assertRaisesRegex(RuntimeError, "already running"):
            lifecycle.start("/runtime/endpoint.sock", {"health": self._handler})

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
