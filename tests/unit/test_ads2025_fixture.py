"""Parser regression tests for the recorded real ADS 2025 M3-07 fixture."""

from __future__ import annotations

import copy
import json
import re
import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import cast

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.errors import BridgeError  # noqa: E402
from ads_bridge.paging import CatalogPage, SchematicPage  # noqa: E402
from ads_bridge.snapshots import SessionSnapshot  # noqa: E402
from ads_bridge.targeting import TARGET_CANDIDATES_SCHEMA, TargetCandidate  # noqa: E402

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "ads2025" / "m3_07_live_fixture.json"
FIXTURE_SCHEMA = "ads-bridge-m3-07-live-fixture/1"
EXPECTED_TARGET = CatalogReference(
    "/home/userone/Desktop/MyWorkspace_wrk",
    "MyLibrary_lib",
    "BJT_IV_Gm_PowerCalcs",
    "schematic",
)
EXPECTED_KEY_FILES = {
    "BJT_IV_Gm_PowerCalcs.dds",
    "MyLibrary_lib/%B%J%T_%I%V_%Gm_%Power%Calcs/itemdef.ael",
    "MyLibrary_lib/%B%J%T_%I%V_%Gm_%Power%Calcs/schematic/sch.oa",
    "MyLibrary_lib/cell_1/schematic/sch.oa",
    "MyLibrary_lib/tech.db",
    "data/BJT_IV_Gm_PowerCalcs.ds",
    "lib.defs",
}
EXPECTED_CHECKS = {
    "session_repeat_stable",
    "catalog_libraries_repeat_stable",
    "catalog_cells_repeat_stable",
    "catalog_views_repeat_stable",
    "schematic_repeat_stable",
    "workspace_hashes_unchanged",
    "missing_target_rejected",
    "missing_target_has_resolution",
}


def _fixture() -> dict[str, object]:
    decoded = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    if not isinstance(decoded, dict):
        raise TypeError("ADS 2025 fixture must be an object")
    return cast(dict[str, object], decoded)


def _object(value: object, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise TypeError(f"fixture {field} must be an object")
    return cast(Mapping[str, object], value)


class Ads2025FixtureTests(unittest.TestCase):
    """Validate exact real-data codecs, semantics, and corruption rejection."""

    def test_real_fixture_is_canonical_and_all_models_round_trip(self) -> None:
        fixture = _fixture()
        self.assertEqual(
            set(fixture),
            {
                "schema",
                "target",
                "checks",
                "workspace_hashes_before",
                "workspace_hashes_after",
                "snapshots",
                "missing_target_error",
            },
        )
        self.assertEqual(fixture["schema"], FIXTURE_SCHEMA)
        self.assertEqual(CatalogReference.from_dict(_object(fixture["target"], "target")), EXPECTED_TARGET)

        raw = FIXTURE_PATH.read_text(encoding="utf-8")
        self.assertEqual(
            raw,
            json.dumps(fixture, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n",
        )

        checks = _object(fixture["checks"], "checks")
        self.assertEqual(set(checks), EXPECTED_CHECKS)
        self.assertTrue(all(value is True for value in checks.values()))

        hashes_before = _object(fixture["workspace_hashes_before"], "workspace_hashes_before")
        hashes_after = _object(fixture["workspace_hashes_after"], "workspace_hashes_after")
        self.assertEqual(hashes_before, hashes_after)
        self.assertEqual(set(hashes_before), EXPECTED_KEY_FILES)
        self.assertTrue(
            all(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) for digest in hashes_before.values())
        )

        snapshots = _object(fixture["snapshots"], "snapshots")
        self.assertEqual(
            set(snapshots),
            {"session", "catalog_libraries", "catalog_cells", "catalog_views", "schematic"},
        )
        session_value = _object(snapshots["session"], "session")
        session = SessionSnapshot.from_dict(session_value)
        self.assertEqual(session.to_dict(), session_value)
        self.assertEqual(
            session.current_window.lcv_name if session.current_window is not None else None, EXPECTED_TARGET.lcv_name
        )

        expected_catalog_totals = {
            "catalog_libraries": 22,
            "catalog_cells": 2,
            "catalog_views": 1,
        }
        for name, total in expected_catalog_totals.items():
            value = _object(snapshots[name], name)
            page = CatalogPage.from_dict(value)
            self.assertEqual(page.to_dict(), value)
            self.assertEqual(page.summary.total_count, total)
            self.assertIsNone(page.next_cursor)

        schematic_value = _object(snapshots["schematic"], "schematic")
        schematic = SchematicPage.from_dict(schematic_value)
        self.assertEqual(schematic.to_dict(), schematic_value)
        self.assertEqual(schematic.target, EXPECTED_TARGET)
        self.assertTrue(schematic.include_parameter_values)
        self.assertEqual(
            (
                schematic.summaries["instances"].total_count,
                schematic.summaries["nets"].total_count,
                schematic.summaries["pins"].total_count,
                schematic.summaries["parameters"].total_count,
            ),
            (14, 5, 14, 322),
        )
        values = {(parameter.owner, parameter.name): parameter.value for parameter in schematic.parameters}
        self.assertEqual(values[("AC1", "CalcNoise")], "")
        self.assertEqual(values[("VAR1", "Variable Value")], '[["VCE_Start","0"],["VCE_Stop","5"],["VCE_Step","0.1"]]')

        error = BridgeError.from_dict(_object(fixture["missing_target_error"], "missing_target_error"))
        self.assertEqual(error.to_dict(), fixture["missing_target_error"])
        self.assertEqual(error.code, "NO_ACTIVE_SCHEMATIC")
        resolution = _object(error.details["resolution"], "missing_target_error.details.resolution")
        self.assertEqual(resolution["schema"], TARGET_CANDIDATES_SCHEMA)
        self.assertEqual(resolution["code"], "target_not_found")
        candidates = resolution["candidates"]
        self.assertIsInstance(candidates, list)
        assert isinstance(candidates, list)
        self.assertEqual(len(candidates), 1)
        candidate = TargetCandidate.from_dict(_object(candidates[0], "candidate"))
        self.assertEqual(candidate.reference, EXPECTED_TARGET)
        self.assertEqual(candidate.window_count, 1)

    def test_real_fixture_parsers_reject_schema_and_count_drift(self) -> None:
        fixture = _fixture()
        snapshots = _object(fixture["snapshots"], "snapshots")

        session_value = copy.deepcopy(dict(_object(snapshots["session"], "session")))
        session_value["extra"] = None
        with self.assertRaisesRegex(ValueError, "fields"):
            SessionSnapshot.from_dict(session_value)

        catalog_value = copy.deepcopy(dict(_object(snapshots["catalog_cells"], "catalog_cells")))
        catalog_value["items"] = []
        with self.assertRaises(ValueError):
            CatalogPage.from_dict(catalog_value)

        schematic_value = copy.deepcopy(dict(_object(snapshots["schematic"], "schematic")))
        schematic_value["schema"] = "ads-bridge-schematic-page/999"
        with self.assertRaisesRegex(ValueError, "unsupported"):
            SchematicPage.from_dict(schematic_value)

        error_value = _object(fixture["missing_target_error"], "missing_target_error")
        error = BridgeError.from_dict(error_value)
        resolution = _object(error.details["resolution"], "resolution")
        candidates = resolution["candidates"]
        assert isinstance(candidates, list)
        candidate_value = copy.deepcopy(dict(_object(candidates[0], "candidate")))
        candidate_value["window_count"] = 0
        with self.assertRaisesRegex(ValueError, "outside the bound"):
            TargetCandidate.from_dict(candidate_value)


if __name__ == "__main__":
    unittest.main()
