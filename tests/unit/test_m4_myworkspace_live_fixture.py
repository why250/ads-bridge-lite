"""Strict regression checks for the recorded MyWorkspace typed live result."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from uuid import UUID

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ads2025" / "m4_myworkspace_vac_live_response.json"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class M4MyWorkspaceLiveFixtureTests(unittest.TestCase):
    """Keep the successful, stale, restore, and exact-target evidence strict."""

    def test_recorded_live_result_has_the_exact_success_and_stale_contract(self) -> None:
        result = json.loads(FIXTURE.read_text(encoding="utf-8"))

        self.assertEqual(
            set(result),
            {"schema", "checks", "constraint_name", "target", "calls", "apply", "stale", "restore"},
        )
        self.assertEqual(result["schema"], "ads-bridge-m4-myworkspace-vac-live/1")
        self.assertEqual(result["constraint_name"], "myworkspace.bjt_iv.src3.vac")
        self.assertTrue(all(result["checks"].values()))
        self.assertEqual(
            result["target"],
            {
                "view": {
                    "workspace_path": "/home/userone/Desktop/MyWorkspace_wrk",
                    "library": "MyLibrary_lib",
                    "cell": "BJT_IV_Gm_PowerCalcs",
                    "view": "schematic",
                },
                "instance": "SRC3",
                "parameter": "Vac",
                "instance_definition": {
                    "workspace_path": "/home/userone/Desktop/MyWorkspace_wrk",
                    "library": "ads_sources",
                    "cell": "V_AC",
                    "view": "symbol",
                },
            },
        )

        calls = result["calls"]
        self.assertEqual(
            set(calls),
            {"initial", "preview", "apply", "stale", "changed", "restore_preview", "restore", "final"},
        )
        for call in calls.values():
            self.assertEqual(
                set(call),
                {"request_id", "operation", "ok", "status", "execution_state", "error_code", "response_sha256"},
            )
            UUID(call["request_id"])
            self.assertEqual(call["execution_state"], "completed")
            self.assertRegex(call["response_sha256"], SHA256_PATTERN)

        self.assertEqual(
            (calls["stale"]["ok"], calls["stale"]["status"], calls["stale"]["error_code"]),
            (False, "failed", "VALIDATION_FAILED"),
        )
        self.assertEqual(
            (result["stale"]["outcome"], result["stale"]["succeeded"], result["stale"]["recovery_requirements"]),
            ("failed_no_change", False, []),
        )
        for phase in ("apply", "restore"):
            self.assertEqual(
                (result[phase]["outcome"], result[phase]["succeeded"], result[phase]["recovery_requirements"]),
                ("succeeded", True, []),
            )
        for phase in ("apply", "stale", "restore"):
            self.assertRegex(result[phase]["audit_trace_sha256"], SHA256_PATTERN)


if __name__ == "__main__":
    unittest.main()
