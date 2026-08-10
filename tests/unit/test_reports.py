"""Unit tests for stable health and capability reports."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from uuid import uuid4

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.operations import RiskLevel  # noqa: E402
from ads_bridge.reports import (  # noqa: E402
    CapabilityReport,
    DispatcherCapability,
    HealthReport,
    HealthState,
    OperationCapability,
)


class ReportTests(unittest.TestCase):
    """Verify health identity and capability safety invariants."""

    def _health_report(self, **overrides: object) -> HealthReport:
        values: dict[str, object] = {
            "state": HealthState.READY,
            "server_instance_id": str(uuid4()),
            "started_at": "2026-08-08T13:42:38.117+00:00",
            "process_id": 1234,
            "user_id": 1000,
            "username": "userone",
            "is_pde_app": True,
            "ads_version": "2025",
            "pde_version": "610",
            "workspace_name": "MyWorkspace_wrk",
            "workspace_path": "/home/userone/Desktop/MyWorkspace_wrk",
            "dispatcher_available": True,
            "dispatcher_backend": "PySide2.QLocalServer+Qt.QueuedConnection",
            "reasons": (),
        }
        values.update(overrides)
        return HealthReport(**values)  # type: ignore[arg-type]

    def test_health_report_round_trip_preserves_allowlisted_identity(self) -> None:
        report = self._health_report()
        restored = HealthReport.from_dict(report.to_dict())

        self.assertEqual(restored, report)
        self.assertEqual(restored.workspace_name, "MyWorkspace_wrk")
        self.assertNotIn("token", restored.to_dict())

    def test_ready_health_requires_pde_and_dispatcher(self) -> None:
        with self.assertRaisesRegex(ValueError, "ready health"):
            self._health_report(dispatcher_available=False, dispatcher_backend=None)
        with self.assertRaisesRegex(ValueError, "present or absent together"):
            self._health_report(workspace_path=None)
        with self.assertRaisesRegex(ValueError, "timezone"):
            self._health_report(started_at="2026-08-08T13:42:38")

    def test_health_runtime_identity_is_exact_optional_and_round_trips(self) -> None:
        report = self._health_report(
            runtime_loader_version="1",
            runtime_release_sha256="a" * 64,
            runtime_profile_scope="lab-0123456789ab",
            runtime_client_id="client-a",
            runtime_generation=3,
        )

        self.assertEqual(HealthReport.from_dict(report.to_dict()), report)
        runtime_value = report.to_dict()["runtime"]
        self.assertIsInstance(runtime_value, dict)
        assert isinstance(runtime_value, dict)
        self.assertEqual(runtime_value["release_sha256"], "a" * 64)
        with self.assertRaisesRegex(ValueError, "wholly present"):
            self._health_report(runtime_loader_version="1")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self._health_report(
                runtime_loader_version="1",
                runtime_release_sha256="A" * 64,
                runtime_profile_scope="lab-0123456789ab",
                runtime_client_id="client-a",
                runtime_generation=1,
            )

    def test_capability_report_is_derived_from_fixed_registry(self) -> None:
        dispatcher = DispatcherCapability(
            available=True,
            backend="PySide2.QLocalServer+Qt.QueuedConnection",
            private_api=False,
        )
        report = CapabilityReport.from_registry(
            available_operations={"health", "capabilities", "session.inspect"},
            dispatcher=dispatcher,
            max_pending_requests=8,
            gui_concurrency=1,
        )
        availability = {operation.name: operation.available for operation in report.operations}

        self.assertEqual(
            availability,
            {
                "health": True,
                "capabilities": True,
                "runtime.status": False,
                "runtime.activate": False,
                "runtime.rollback": False,
                "session.inspect": True,
                "catalog.list": False,
                "schematic.inspect_active": False,
                "schematic.inspect": False,
            },
        )
        self.assertFalse(report.security.raw_python)
        self.assertFalse(report.security.raw_ael)
        self.assertFalse(report.security.write_operations)
        self.assertEqual(CapabilityReport.from_dict(report.to_dict()), report)

    def test_capability_report_rejects_unregistered_or_impossible_availability(self) -> None:
        unavailable = DispatcherCapability(available=False, backend=None, private_api=None)
        with self.assertRaisesRegex(ValueError, "outside the fixed registry"):
            CapabilityReport.from_registry(
                available_operations={"raw.python"},
                dispatcher=unavailable,
                max_pending_requests=0,
                gui_concurrency=0,
            )

        with self.assertRaisesRegex(ValueError, "lowercase dotted"):
            OperationCapability(
                name="Raw.Python",
                risk=RiskLevel.READ,
                available=False,
                default_deadline_ms=1_000,
                dispatcher_required=False,
            )
        with self.assertRaisesRegex(ValueError, "without a dispatcher"):
            CapabilityReport.from_registry(
                available_operations={"health"},
                dispatcher=unavailable,
                max_pending_requests=0,
                gui_concurrency=0,
            )


if __name__ == "__main__":
    unittest.main()
