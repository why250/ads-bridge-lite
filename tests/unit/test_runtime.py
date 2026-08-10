"""Unit tests for the versioned release runtime entry point."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.protocol import RequestEnvelope, encode_request  # noqa: E402
from ads_bridge.reports import HealthReport  # noqa: E402
from ads_bridge.runtime import ReleaseRuntime, create_ads2025_runtime  # noqa: E402


class _Facade:
    @staticmethod
    def session(request: RequestEnvelope) -> dict[str, JSONValue]:
        return {"operation": request.operation}

    handlers = {"session.inspect": session}


class ReleaseRuntimeTests(unittest.TestCase):
    """Verify loader context binding and runtime health identity."""

    @staticmethod
    def _context() -> dict[str, JSONValue]:
        return {
            "loader_version": "1",
            "release_sha256": "a" * 64,
            "profile_scope": "lab-0123456789ab",
            "client_id": "client-a",
            "generation": 4,
        }

    def test_factory_binds_health_to_exact_loader_release_identity(self) -> None:
        de_module = SimpleNamespace(is_pde_app=lambda: True, workspace_is_open=lambda: False)
        with (
            patch("ads_bridge.runtime.create_ads2025_read_facade", return_value=_Facade()),
            patch("ads_bridge.runtime.import_module", return_value=de_module),
            patch("ads_bridge.runtime._current_uid", return_value=1000),
            patch.dict(os.environ, {"HPEESOF_DIR": "/opt/eda/agilent/ADS2025"}, clear=False),
        ):
            runtime = create_ads2025_runtime(self._context())
            request, _frame = encode_request("health")
            health_value = runtime.handlers["health"](request)

        self.assertIsInstance(runtime, ReleaseRuntime)
        self.assertEqual(tuple(runtime.handlers), ("health", "session.inspect"))
        self.assertIsInstance(health_value, dict)
        health = HealthReport.from_dict(health_value)  # type: ignore[arg-type]
        self.assertEqual(health.runtime_release_sha256, "a" * 64)
        self.assertEqual(health.runtime_generation, 4)
        self.assertEqual(health.ads_version, "2025")

    def test_factory_rejects_partial_invalid_or_unknown_context_before_ads_import(self) -> None:
        invalid = self._context()
        invalid["release_sha256"] = "A" * 64
        with patch("ads_bridge.runtime.import_module") as import_ads:
            with self.assertRaisesRegex(ValueError, "digest"):
                create_ads2025_runtime(invalid)
            import_ads.assert_not_called()

        missing = self._context()
        del missing["generation"]
        with self.assertRaisesRegex(ValueError, "fields"):
            create_ads2025_runtime(missing)


if __name__ == "__main__":
    unittest.main()
