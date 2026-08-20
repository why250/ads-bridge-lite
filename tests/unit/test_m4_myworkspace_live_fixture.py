"""Regression checks for the recorded MyWorkspace typed live result."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ads2025" / "m4_myworkspace_vac_live_response.json"


class M4MyWorkspaceLiveFixtureTests(unittest.TestCase):
    """Keep the exact target and 1 mV → 2 mV → 1 mV evidence."""

    def test_recorded_live_result_has_the_verified_value_loop(self) -> None:
        result = json.loads(FIXTURE.read_text(encoding="utf-8"))

        self.assertEqual(result["schema"], "ads-bridge-m4-myworkspace-vac-live/1")
        self.assertEqual(result["constraint_name"], "myworkspace.bjt_iv.src3.vac")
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
        checks = result["checks"]
        self.assertTrue(checks["initial_is_1mv"])
        self.assertTrue(checks["changed_is_2mv"])
        self.assertTrue(checks["final_is_1mv"])
        self.assertTrue(checks["apply_succeeded"])
        self.assertTrue(checks["restore_succeeded"])
        self.assertTrue(checks["target_stable"])


if __name__ == "__main__":
    unittest.main()
