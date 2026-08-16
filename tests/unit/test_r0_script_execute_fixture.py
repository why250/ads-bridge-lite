"""Regression tests for the recorded ADS 2025 R0 script response."""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from collections.abc import Mapping
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.results import ExecutionResult  # noqa: E402

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "ads2025" / "r0_script_execute_live_response.json"
SOURCE_PATH = Path(__file__).resolve().parents[2] / "spikes" / "r0_03" / "cli_readonly_smoke.py"
FIXTURE_SCHEMA = "ads-bridge-r0-script-live-response-fixture/1"
EXECUTION_SCHEMA = "ads-bridge-script-execution/2"
EXPECTED_WORKSPACE = "/home/userone/Desktop/MyWorkspace_wrk"


def _object(value: object, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"fixture {field} must be an object")
    return value


class R0ScriptExecuteFixtureTests(unittest.TestCase):
    """Verify the live response remains canonical and parser-compatible."""

    def test_live_response_is_canonical_and_round_trips(self) -> None:
        raw = FIXTURE_PATH.read_text(encoding="utf-8")
        fixture = _object(json.loads(raw), "root")

        self.assertEqual(set(fixture), {"ads", "date", "response", "schema"})
        self.assertEqual(fixture["schema"], FIXTURE_SCHEMA)
        self.assertEqual(raw, json.dumps(fixture, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")

        response = _object(fixture["response"], "response")
        parsed = ExecutionResult.from_dict(response)
        self.assertEqual(parsed.to_dict(), response)
        self.assertTrue(parsed.ok)
        self.assertEqual(parsed.operation, "script.execute")

        assert parsed.data is not None
        self.assertEqual(parsed.data["schema"], EXECUTION_SCHEMA)
        self.assertEqual(parsed.data["language"], "python")
        result = _object(parsed.data["result"], "response.data.result")
        self.assertEqual(result["workspace_path"], EXPECTED_WORKSPACE)
        self.assertTrue(result["workspace_open"])
        self.assertTrue(result["is_pde_app"])
        self.assertEqual(result["script_thread_id"], parsed.metadata["gui_thread_id"])
        self.assertEqual(result["script_thread_id"], parsed.metadata["slot_thread_id"])

        source_sha256 = hashlib.sha256(SOURCE_PATH.read_bytes()).hexdigest()
        self.assertEqual(parsed.data["source_sha256"], source_sha256)


if __name__ == "__main__":
    unittest.main()
