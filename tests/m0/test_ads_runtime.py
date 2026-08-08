from __future__ import annotations

import socket
import unittest
from unittest import mock

from spikes.m0 import ads_bridge_m0_server as bridge
from spikes.m0 import ads_runtime
from spikes.m0.m0_client import M0Client
from spikes.m0.main_thread_dispatcher import (
    DispatchOutcome,
    DispatcherDeadlineExceededError,
    DispatcherTaskError,
)


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((bridge.BIND_HOST, 0))
        return int(probe.getsockname()[1])


class _Workspace:
    path = "/home/userone/Example_wrk"


class _DeModule:
    @staticmethod
    def is_pde_app() -> bool:
        return True

    @staticmethod
    def workspace_is_open() -> bool:
        return True

    @staticmethod
    def active_workspace() -> _Workspace:
        return _Workspace()


class _ImmediateDispatcher:
    def probe(self) -> dict[str, object]:
        return {
            "available": True,
            "backend": "test-main-thread",
            "private_api": False,
            "gui_thread_id": 1,
            "worker_thread_id": 2,
            "max_pending_requests": 8,
            "gui_concurrency": 1,
        }

    def dispatch(self, callback: object, *, deadline_ms: int) -> DispatchOutcome:
        self.last_deadline_ms = deadline_ms
        return DispatchOutcome(value=callback(), queue_ms=3, execution_ms=4)  # type: ignore[operator]


class _Window:
    window_type = 1
    _impl = object()


class _AppModule:
    @staticmethod
    def current_window() -> _Window:
        return _Window()


class _DesignImpl:
    design_name = "Example_lib:Top:schematic"
    is_schematic = True


class _PdeModule:
    @staticmethod
    def get_design_from_window(impl: object) -> _DesignImpl:
        return _DesignImpl()


class _Param:
    def __init__(self, name: str, value: str) -> None:
        self.name = name
        self.value = value


class _MasterLcv:
    def __init__(self, design_name: str) -> None:
        self.design_name = design_name


class _Instance:
    def __init__(self, name: str, definition: str, parameters: list[_Param]) -> None:
        self.inst_name = name
        self.master_lcv_name = _MasterLcv(definition)
        self.parameters = parameters


class _Net:
    def __init__(self, name: str) -> None:
        self.name = name


class _Design:
    design_name = "Example_lib:Top:schematic"
    instances = [
        _Instance("R2", "ads_rflib:R:symbol", [_Param("R", "75 Ohm")]),
        _Instance(
            "C1",
            "ads_rflib:C:symbol",
            [_Param("C", "1 pF"), _Param("Mode", "ideal")],
        ),
    ]
    nets = [_Net("net_z"), _Net("net_a")]


class _DbModule:
    class Design:
        @staticmethod
        def _from_impl(impl: object) -> _Design:
            return _Design()


class AdsRuntimeSnapshotTests(unittest.TestCase):
    def test_version_is_inferred_from_ads_installation_root(self) -> None:
        self.assertEqual(
            "2025",
            ads_runtime._version_from_environment(
                {"HPEESOF_DIR": "/home/userone/eda/agilent/ADS2025"}
            ),
        )
        self.assertIsNone(ads_runtime._version_from_environment({}))

    @mock.patch.dict(
        "spikes.m0.ads_runtime.os.environ",
        {"HPEESOF_DIR": "/opt/Keysight/ADS2025"},
        clear=False,
    )
    def test_health_snapshot_reads_only_active_workspace_identity(self) -> None:
        snapshot = ads_runtime._health_snapshot(_DeModule())

        self.assertEqual("ready", snapshot["state"])
        self.assertTrue(snapshot["is_pde_app"])
        self.assertEqual("2025", snapshot["ads"]["version"])
        self.assertEqual(
            {"name": "Example_wrk", "path": "/home/userone/Example_wrk"},
            snapshot["workspace"],
        )
        self.assertGreater(snapshot["process"]["pid"], 0)

    def test_session_snapshot_uses_stable_window_type_and_lcv(self) -> None:
        snapshot = ads_runtime._session_snapshot(
            _DeModule(), _AppModule(), _PdeModule()
        )

        self.assertTrue(snapshot["is_pde_app"])
        self.assertEqual("Example_wrk", snapshot["workspace"]["name"])
        self.assertEqual(
            {
                "type_code": 1,
                "type_name": "SCHEMATIC_WINDOW",
                "lcv_name": "Example_lib:Top:schematic",
            },
            snapshot["current_window"],
        )

    def test_schematic_snapshot_is_sorted_bounded_and_read_only(self) -> None:
        snapshot = ads_runtime._schematic_snapshot(
            _DeModule(),
            _AppModule(),
            _DbModule(),
            _PdeModule(),
            {"max_items_per_section": 1, "include_parameter_values": False},
        )

        self.assertEqual("Example_lib:Top:schematic", snapshot["target"]["lcv_name"])
        self.assertEqual("current_window", snapshot["target"]["selection"])
        self.assertEqual(
            {"instances": 2, "nets": 2, "parameters": 3}, snapshot["counts"]
        )
        self.assertEqual("C1", snapshot["instances"][0]["name"])
        self.assertEqual("net_a", snapshot["nets"][0]["name"])
        self.assertEqual("C", snapshot["parameters"][0]["name"])
        self.assertIsNone(snapshot["parameters"][0]["value"])
        self.assertEqual(
            {"instances": True, "nets": True, "parameters": True},
            snapshot["truncated"],
        )

    def test_active_schematic_rejects_non_schematic_window(self) -> None:
        class MainWindow:
            window_type = 0

        class MainWindowApp:
            @staticmethod
            def current_window() -> MainWindow:
                return MainWindow()

        with self.assertRaises(ads_runtime.NoActiveSchematicError):
            ads_runtime._active_schematic_design(
                MainWindowApp(), _DbModule(), _PdeModule()
            )

    def test_schematic_snapshot_uses_only_open_schematic_when_console_is_current(self) -> None:
        class MainWindow:
            window_type = 0

        class ConsoleAwareApp:
            @staticmethod
            def current_window() -> MainWindow:
                return MainWindow()

            @staticmethod
            def find_windows_by_type(window_type: int) -> list[_Window]:
                self.assertEqual(1, window_type)
                return [_Window()]

        snapshot = ads_runtime._schematic_snapshot(
            _DeModule(),
            ConsoleAwareApp(),
            _DbModule(),
            _PdeModule(),
            {"max_items_per_section": 10, "include_parameter_values": True},
        )

        self.assertEqual("only_open_schematic", snapshot["target"]["selection"])
        self.assertEqual("Example_lib:Top:schematic", snapshot["target"]["lcv_name"])

    def test_active_schematic_rejects_ambiguous_open_schematics(self) -> None:
        class MainWindow:
            window_type = 0

        class AmbiguousApp:
            @staticmethod
            def current_window() -> MainWindow:
                return MainWindow()

            @staticmethod
            def find_windows_by_type(window_type: int) -> list[_Window]:
                return [_Window(), _Window()]

        with self.assertRaises(ads_runtime.NoActiveSchematicError):
            ads_runtime._active_schematic_design(
                AmbiguousApp(), _DbModule(), _PdeModule()
            )


class HealthRpcTests(unittest.TestCase):
    def setUp(self) -> None:
        bridge.stop_server()
        self.port = _free_loopback_port()
        self.token = bridge.generate_token()
        self.dispatcher = _ImmediateDispatcher()

    def tearDown(self) -> None:
        bridge.stop_server()

    def test_dispatcher_and_health_handler_must_be_installed_together(self) -> None:
        with self.assertRaises(ValueError):
            bridge.start_server(
                port=self.port,
                token=self.token,
                dispatcher=self.dispatcher,  # type: ignore[arg-type]
            )

    def test_capabilities_reports_health_and_bounded_dispatcher(self) -> None:
        bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=self.dispatcher,  # type: ignore[arg-type]
            health_handler=lambda: {"unused": True},
        )
        response = M0Client(port=self.port, token=self.token).call("capabilities")

        operations = {
            item["name"]: item["available"]
            for item in response.envelope["data"]["operations"]
        }
        self.assertEqual(
            {
                "health": True,
                "capabilities": True,
                "session.inspect": False,
                "schematic.inspect_active": False,
            },
            operations,
        )
        self.assertEqual(8, response.envelope["data"]["limits"]["max_pending_requests"])
        self.assertEqual(1, response.envelope["data"]["limits"]["gui_concurrency"])

    def test_health_round_trip_includes_runtime_identity_and_timing(self) -> None:
        handler = lambda: {
            "state": "ready",
            "is_pde_app": True,
            "process": {"pid": 123, "uid": 1000, "username": "userone"},
            "ads": {"version": "2025", "pde_version": None},
            "workspace": {
                "name": "Example_wrk",
                "path": "/home/userone/Example_wrk",
            },
        }
        started = bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=self.dispatcher,  # type: ignore[arg-type]
            health_handler=handler,
        )
        response = M0Client(port=self.port, token=self.token).call("health")

        self.assertTrue(response.ok)
        self.assertTrue(response.envelope["data"]["is_pde_app"])
        self.assertEqual("2025", response.envelope["meta"]["ads_version"])
        self.assertEqual(
            started["server_instance_id"],
            response.envelope["data"]["server"]["instance_id"],
        )
        self.assertEqual(bridge.BIND_HOST, response.envelope["data"]["server"]["bind_host"])
        self.assertEqual(3, response.envelope["meta"]["timing_ms"]["queue"])
        self.assertEqual(4, response.envelope["meta"]["timing_ms"]["execution"])

    def test_health_handler_exception_is_safely_marshaled(self) -> None:
        class FailingDispatcher(_ImmediateDispatcher):
            def dispatch(self, callback: object, *, deadline_ms: int) -> DispatchOutcome:
                raise DispatcherTaskError(
                    exception_type="RuntimeError",
                    safe_message="read-only probe failed",
                )

        bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=FailingDispatcher(),  # type: ignore[arg-type]
            health_handler=lambda: {},
        )
        response = M0Client(port=self.port, token=self.token).call("health")

        self.assertEqual(500, response.http_status)
        self.assertFalse(response.ok)
        self.assertEqual("ADS_API_ERROR", response.envelope["error"]["code"])
        self.assertEqual(
            "RuntimeError",
            response.envelope["error"]["details"]["exception_type"],
        )

    def test_listener_survives_empty_probe_and_health_handler_failure(self) -> None:
        class FailingDispatcher(_ImmediateDispatcher):
            def dispatch(self, callback: object, *, deadline_ms: int) -> DispatchOutcome:
                raise DispatcherTaskError(
                    exception_type="RuntimeError",
                    safe_message="read-only probe failed",
                )

        bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=FailingDispatcher(),  # type: ignore[arg-type]
            health_handler=lambda: {},
        )
        with socket.create_connection((bridge.BIND_HOST, self.port), timeout=1.0):
            pass

        client = M0Client(port=self.port, token=self.token)
        failed_health = client.call("health")
        capabilities_after_failure = client.call("capabilities")

        self.assertEqual(500, failed_health.http_status)
        self.assertTrue(capabilities_after_failure.ok)

    def test_session_and_schematic_handlers_are_fixed_and_discoverable(self) -> None:
        bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=self.dispatcher,  # type: ignore[arg-type]
            health_handler=lambda: {"state": "ready"},
            session_handler=lambda: {
                "is_pde_app": True,
                "workspace": None,
                "current_window": None,
            },
            schematic_handler=lambda payload: {
                "target": {},
                "counts": {},
                "instances": [],
                "nets": [],
                "parameters": [],
                "truncated": {},
            },
        )
        client = M0Client(port=self.port, token=self.token)
        capabilities = client.call("capabilities")
        session = client.call("session.inspect")
        schematic = client.call(
            "schematic.inspect_active",
            payload={
                "max_items_per_section": 10,
                "include_parameter_values": True,
            },
        )

        availability = {
            item["name"]: item["available"]
            for item in capabilities.envelope["data"]["operations"]
        }
        self.assertTrue(all(availability.values()))
        self.assertTrue(session.ok)
        self.assertTrue(schematic.ok)

    def test_no_active_schematic_has_stable_domain_error(self) -> None:
        class NoSchematicDispatcher(_ImmediateDispatcher):
            def dispatch(self, callback: object, *, deadline_ms: int) -> DispatchOutcome:
                raise DispatcherTaskError(
                    exception_type="NoActiveSchematicError",
                    safe_message="the current window is not a schematic",
                )

        bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=NoSchematicDispatcher(),  # type: ignore[arg-type]
            health_handler=lambda: {},
            schematic_handler=lambda payload: {},
        )
        response = M0Client(port=self.port, token=self.token).call(
            "schematic.inspect_active",
            payload={
                "max_items_per_section": 10,
                "include_parameter_values": True,
            },
        )

        self.assertEqual(409, response.http_status)
        self.assertFalse(response.ok)
        self.assertEqual("NO_ACTIVE_SCHEMATIC", response.envelope["error"]["code"])

    def test_non_raising_domain_failure_has_stable_error(self) -> None:
        bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=self.dispatcher,  # type: ignore[arg-type]
            health_handler=lambda: {},
            schematic_handler=lambda payload: bridge.OperationFailure(
                code="NO_ACTIVE_SCHEMATIC"
            ),
        )
        response = M0Client(port=self.port, token=self.token).call(
            "schematic.inspect_active",
            payload={
                "max_items_per_section": 10,
                "include_parameter_values": True,
            },
        )

        self.assertEqual(409, response.http_status)
        self.assertEqual("NO_ACTIVE_SCHEMATIC", response.envelope["error"]["code"])
        self.assertEqual("completed", response.envelope["meta"]["execution_state"])

    def test_running_deadline_has_stable_completion_unknown_error(self) -> None:
        class DeadlineDispatcher(_ImmediateDispatcher):
            def dispatch(self, callback: object, *, deadline_ms: int) -> DispatchOutcome:
                raise DispatcherDeadlineExceededError(
                    phase="running",
                    execution_state="completion_unknown",
                )

        bridge.start_server(
            port=self.port,
            token=self.token,
            dispatcher=DeadlineDispatcher(),  # type: ignore[arg-type]
            health_handler=lambda: {},
            session_handler=lambda: {},
        )
        response = M0Client(port=self.port, token=self.token).call(
            "session.inspect",
            deadline_ms=100,
        )

        self.assertEqual(408, response.http_status)
        self.assertEqual("DEADLINE_EXCEEDED", response.envelope["error"]["code"])
        self.assertEqual("dispatcher", response.envelope["error"]["layer"])
        self.assertEqual(
            "completion_unknown", response.envelope["meta"]["execution_state"]
        )


if __name__ == "__main__":
    unittest.main()
