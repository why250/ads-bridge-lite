"""Tests for the explicit read-only ADS Console attach boundary."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.manual_attach as manual_module  # noqa: E402
from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.m4_myworkspace_target import (  # noqa: E402
    M5_SIMULATION_OPERATION,
    M5_TYPED_SDK_OPERATION_REGISTRY,
)
from ads_bridge.operations import (  # noqa: E402
    DEFAULT_OPERATION_REGISTRY,
    RAW_DEMO_OPERATION_REGISTRY,
    OperationRegistry,
)
from ads_bridge.parameter_handler import TYPED_PARAMETER_OPERATION_REGISTRY  # noqa: E402
from ads_bridge.parameter_service import ParameterService  # noqa: E402
from ads_bridge.protocol import RequestEnvelope  # noqa: E402

SOCKET_PATH = "/runtime/manual/endpoint.sock"


def _read_handler(_request: RequestEnvelope) -> dict[str, JSONValue]:
    return {"read": True}


class _DeModule:
    @staticmethod
    def is_pde_app() -> bool:
        return True

    @staticmethod
    def workspace_is_open() -> bool:
        return True

    @staticmethod
    def active_workspace() -> object:
        return SimpleNamespace(path="/home/userone/ads_bridge_test_wrk")


class ManualAttachTests(unittest.TestCase):
    def setUp(self) -> None:
        manual_module._MANUAL_SESSION = None

    @staticmethod
    def _facade() -> object:
        return SimpleNamespace(
            handlers={
                "session.inspect": _read_handler,
                "catalog.list": _read_handler,
                "schematic.inspect_active": _read_handler,
                "schematic.inspect": _read_handler,
            }
        )

    def test_attach_starts_only_fixed_read_handlers_and_duplicate_is_idempotent(self) -> None:
        captured_handlers: dict[str, object] = {}

        captured_registries: list[OperationRegistry] = []

        def start(
            _socket_path: str,
            handlers: Mapping[str, object],
            *,
            registry: OperationRegistry,
        ) -> dict[str, JSONValue]:
            captured_handlers.update(handlers)
            captured_registries.append(registry)
            return {"running": True, "socket_path": SOCKET_PATH, "available_operations": list(handlers)}

        statuses = (
            {"running": False, "backend": "test"},
            {
                "running": True,
                "socket_path": SOCKET_PATH,
                "available_operations": list(manual_module._READ_ONLY_OPERATIONS),
            },
        )
        with (
            mock.patch.object(manual_module, "addon_status", side_effect=statuses),
            mock.patch.object(manual_module, "start_addon", side_effect=start) as starter,
            mock.patch.object(manual_module, "import_module", return_value=_DeModule()),
            mock.patch.object(manual_module, "create_ads2025_read_facade", return_value=self._facade()),
            mock.patch.dict("os.environ", {"HPEESOF_DIR": "/opt/eda/agilent/ADS2025"}),
        ):
            first = manual_module.manual_attach_readonly(SOCKET_PATH)
            duplicate = manual_module.manual_attach_readonly(SOCKET_PATH)
            health = captured_handlers["health"]
            assert callable(health)
            report = health(object())

        self.assertFalse(first["already_running"])
        self.assertTrue(duplicate["already_running"])
        self.assertEqual(first["attach_schema"], manual_module.MANUAL_ATTACH_SCHEMA)
        self.assertEqual(first["attach_mode"], "manual_console")
        self.assertEqual(tuple(captured_handlers), manual_module._READ_ONLY_OPERATIONS)
        self.assertEqual(captured_registries, [DEFAULT_OPERATION_REGISTRY])
        starter.assert_called_once()

        self.assertEqual(report["state"], "ready")
        self.assertEqual(report["ads"], {"version": "2025", "pde_version": None})
        self.assertEqual(
            report["workspace"],
            {"name": "ads_bridge_test_wrk", "path": "/home/userone/ads_bridge_test_wrk"},
        )

    def test_raw_demo_attach_is_separate_and_explicitly_adds_only_script_execute(self) -> None:
        captured_handlers: dict[str, object] = {}
        captured_registries: list[OperationRegistry] = []

        def start(
            _socket_path: str,
            handlers: Mapping[str, object],
            *,
            registry: OperationRegistry,
        ) -> dict[str, JSONValue]:
            captured_handlers.update(handlers)
            captured_registries.append(registry)
            return {"running": True, "socket_path": SOCKET_PATH, "available_operations": list(handlers)}

        with (
            mock.patch.object(manual_module, "addon_status", return_value={"running": False}),
            mock.patch.object(manual_module, "start_addon", side_effect=start),
            mock.patch.object(manual_module, "import_module", return_value=_DeModule()),
            mock.patch.object(manual_module, "create_ads2025_read_facade", return_value=self._facade()),
        ):
            result = manual_module.manual_attach_raw_demo(SOCKET_PATH)

        self.assertEqual(result["attach_mode"], "manual_console_raw_demo")
        self.assertEqual(tuple(captured_handlers), (*manual_module._READ_ONLY_OPERATIONS, "script.execute"))
        self.assertEqual(captured_registries, [RAW_DEMO_OPERATION_REGISTRY])

    def test_m4_parameter_attach_uses_only_the_fixed_typed_registry_and_service(self) -> None:
        captured_handlers: dict[str, object] = {}
        captured_registries: list[OperationRegistry] = []
        service = object.__new__(ParameterService)

        def start(
            _socket_path: str,
            handlers: Mapping[str, object],
            *,
            registry: OperationRegistry,
        ) -> dict[str, JSONValue]:
            captured_handlers.update(handlers)
            captured_registries.append(registry)
            return {"running": True, "socket_path": SOCKET_PATH, "available_operations": list(handlers)}

        with (
            mock.patch.object(manual_module, "addon_status", return_value={"running": False}),
            mock.patch.object(manual_module, "start_addon", side_effect=start),
            mock.patch.object(manual_module, "import_module", return_value=_DeModule()),
            mock.patch.object(manual_module, "create_ads2025_read_facade", return_value=self._facade()),
            mock.patch.object(
                manual_module,
                "create_m4_parameter_fixture_service",
                return_value=service,
            ) as service_factory,
        ):
            result = manual_module.manual_attach_m4_parameter_fixture(
                SOCKET_PATH,
                "/home/userone/disposable_wrk",
            )

        self.assertEqual(result["attach_mode"], "manual_console_m4_parameter_fixture")
        self.assertEqual(tuple(captured_handlers), manual_module._M4_PARAMETER_OPERATIONS)
        self.assertEqual(captured_registries, [TYPED_PARAMETER_OPERATION_REGISTRY])
        service_factory.assert_called_once_with("/home/userone/disposable_wrk")

    def test_myworkspace_attach_uses_only_the_authorized_service(self) -> None:
        captured_handlers: dict[str, object] = {}
        captured_registries: list[OperationRegistry] = []
        service = object.__new__(ParameterService)

        def start(
            _socket_path: str,
            handlers: Mapping[str, object],
            *,
            registry: OperationRegistry,
        ) -> dict[str, JSONValue]:
            captured_handlers.update(handlers)
            captured_registries.append(registry)
            return {"running": True, "socket_path": SOCKET_PATH, "available_operations": list(handlers)}

        with (
            mock.patch.object(manual_module, "addon_status", return_value={"running": False}),
            mock.patch.object(manual_module, "start_addon", side_effect=start),
            mock.patch.object(manual_module, "import_module", return_value=_DeModule()),
            mock.patch.object(manual_module, "create_ads2025_read_facade", return_value=self._facade()),
            mock.patch.object(
                manual_module,
                "create_m4_myworkspace_src3_vac_service",
                return_value=service,
            ) as service_factory,
            mock.patch.object(
                manual_module,
                "create_m5_myworkspace_simulation_handler",
                return_value=_read_handler,
            ) as simulation_factory,
        ):
            result = manual_module.manual_attach_m4_myworkspace_src3_vac(SOCKET_PATH)

        self.assertEqual(result["attach_mode"], "manual_console_m4_myworkspace_src3_vac")
        self.assertEqual(tuple(captured_handlers), (*manual_module._M4_PARAMETER_OPERATIONS, M5_SIMULATION_OPERATION))
        self.assertEqual(captured_registries, [M5_TYPED_SDK_OPERATION_REGISTRY])
        service_factory.assert_called_once_with()
        simulation_factory.assert_called_once_with()

    def test_readonly_and_raw_demo_modes_cannot_replace_each_other(self) -> None:
        manual_module._MANUAL_SESSION = manual_module._ManualAttachSession(
            SOCKET_PATH,
            "00000000-0000-0000-0000-000000000001",
            "2026-08-12T00:00:00+00:00",
            {},
            "manual_console",
            DEFAULT_OPERATION_REGISTRY,
        )
        with (
            mock.patch.object(
                manual_module,
                "addon_status",
                return_value={"running": True, "socket_path": SOCKET_PATH},
            ),
            self.assertRaisesRegex(RuntimeError, "different manual Bridge mode"),
        ):
            manual_module.manual_attach_raw_demo(SOCKET_PATH)

    def test_running_endpoint_not_owned_by_manual_attach_is_refused_without_ads_import(self) -> None:
        with (
            mock.patch.object(
                manual_module,
                "addon_status",
                return_value={"running": True, "socket_path": SOCKET_PATH},
            ),
            mock.patch.object(manual_module, "import_module") as importer,
            mock.patch.object(manual_module, "start_addon") as starter,
            self.assertRaisesRegex(RuntimeError, "not owned"),
        ):
            manual_module.manual_attach_readonly(SOCKET_PATH)

        importer.assert_not_called()
        starter.assert_not_called()

    def test_failed_start_does_not_publish_manual_session(self) -> None:
        with (
            mock.patch.object(manual_module, "addon_status", return_value={"running": False}),
            mock.patch.object(manual_module, "start_addon", side_effect=RuntimeError("listen failed")),
            mock.patch.object(manual_module, "import_module", return_value=_DeModule()),
            mock.patch.object(manual_module, "create_ads2025_read_facade", return_value=self._facade()),
            self.assertRaisesRegex(RuntimeError, "listen failed"),
        ):
            manual_module.manual_attach_readonly(SOCKET_PATH)

        self.assertIsNone(manual_module._MANUAL_SESSION)

    def test_invalid_or_different_duplicate_target_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-empty"):
            manual_module.manual_attach_readonly("")

        manual_module._MANUAL_SESSION = manual_module._ManualAttachSession(
            SOCKET_PATH,
            "00000000-0000-0000-0000-000000000001",
            "2026-08-12T00:00:00+00:00",
            {},
            "manual_console",
            DEFAULT_OPERATION_REGISTRY,
        )
        with (
            mock.patch.object(
                manual_module,
                "addon_status",
                return_value={"running": True, "socket_path": SOCKET_PATH},
            ),
            self.assertRaisesRegex(RuntimeError, "different"),
        ):
            manual_module.manual_attach_readonly("/runtime/other/endpoint.sock")


if __name__ == "__main__":
    unittest.main()
