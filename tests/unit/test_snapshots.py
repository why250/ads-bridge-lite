"""Unit tests for strict transport-neutral M3 snapshot models."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.snapshots import (  # noqa: E402
    MAX_SNAPSHOT_TEXT_CODEPOINTS,
    SESSION_SNAPSHOT_SCHEMA,
    WINDOW_TYPE_NAMES,
    SessionSnapshot,
    WindowSnapshot,
    WorkspaceSnapshot,
    canonical_window_type_name,
)


class SnapshotTests(unittest.TestCase):
    """Verify exact fields, canonical identities, limits, and round trips."""

    @staticmethod
    def _snapshot() -> SessionSnapshot:
        return SessionSnapshot(
            is_pde_app=True,
            workspace=WorkspaceSnapshot(name="MyWorkspace_wrk", path="/home/userone/Desktop/MyWorkspace_wrk"),
            current_window=WindowSnapshot(
                type_code=1,
                type_name="SCHEMATIC_WINDOW",
                lcv_name="MyLibrary_lib:BJT_IV_Gm_PowerCalcs:schematic",
            ),
        )

    def test_session_snapshot_round_trip_matches_the_versioned_schema(self) -> None:
        snapshot = self._snapshot()
        encoded = snapshot.to_dict()

        self.assertEqual(encoded["schema"], SESSION_SNAPSHOT_SCHEMA)
        self.assertEqual(SessionSnapshot.from_dict(encoded), snapshot)
        self.assertEqual(snapshot.to_dict(), encoded)
        self.assertIsNot(snapshot.to_dict(), encoded)
        self.assertIsNot(snapshot.to_dict()["workspace"], encoded["workspace"])

    def test_empty_pde_and_non_pde_sessions_are_explicit(self) -> None:
        pde = SessionSnapshot(is_pde_app=True, workspace=None, current_window=None)
        non_pde = SessionSnapshot(is_pde_app=False, workspace=None, current_window=None)

        self.assertEqual(SessionSnapshot.from_dict(pde.to_dict()), pde)
        self.assertEqual(SessionSnapshot.from_dict(non_pde.to_dict()), non_pde)
        with self.assertRaisesRegex(ValueError, "non-PDE"):
            SessionSnapshot(is_pde_app=False, workspace=self._snapshot().workspace, current_window=None)

    def test_schema_and_nested_fields_are_exact(self) -> None:
        valid = self._snapshot().to_dict()
        invalid_values: tuple[Mapping[str, object], ...] = (
            {**valid, "schema": "ads-bridge-session-snapshot/2"},
            {key: value for key, value in valid.items() if key != "workspace"},
            {**valid, "extra": None},
            {**valid, "workspace": {"name": "workspace", "path": "/workspace", "extra": None}},
            {**valid, "current_window": {"type_code": 1, "type_name": "SCHEMATIC_WINDOW"}},
        )
        for invalid in invalid_values:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                SessionSnapshot.from_dict(invalid)

    def test_workspace_paths_and_text_are_strict_and_bounded(self) -> None:
        for path in ("relative/workspace", "/", "/workspace/../other", "/workspace/", "/work\nspace"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                WorkspaceSnapshot(name="workspace", path=path)
        with self.assertRaisesRegex(ValueError, "bounded"):
            WorkspaceSnapshot(name="x" * 513, path="/workspace")
        with self.assertRaisesRegex(ValueError, "bounded"):
            WorkspaceSnapshot(name="workspace", path="/" + "x" * MAX_SNAPSHOT_TEXT_CODEPOINTS)

    def test_window_names_are_canonical_and_unknown_codes_are_stable(self) -> None:
        self.assertEqual(canonical_window_type_name(0), "MAIN_WINDOW")
        self.assertEqual(canonical_window_type_name(99), "UNKNOWN_99")
        self.assertEqual(
            WindowSnapshot(type_code=99, type_name="UNKNOWN_99", lcv_name=None).to_dict(),
            {"type_code": 99, "type_name": "UNKNOWN_99", "lcv_name": None},
        )
        for code in (-1, True, 2**31):
            with self.subTest(code=code), self.assertRaises(ValueError):
                canonical_window_type_name(code)
        with self.assertRaisesRegex(ValueError, "canonical"):
            WindowSnapshot(type_code=1, type_name="LAYOUT_WINDOW", lcv_name=None)

    def test_only_design_windows_carry_lcv_identity(self) -> None:
        with self.assertRaisesRegex(ValueError, "only schematic"):
            WindowSnapshot(type_code=0, type_name="MAIN_WINDOW", lcv_name="Library:Cell:view")
        with self.assertRaisesRegex(ValueError, "active workspace"):
            SessionSnapshot(
                is_pde_app=True,
                workspace=None,
                current_window=WindowSnapshot(type_code=1, type_name="SCHEMATIC_WINDOW", lcv_name="Library:Cell:view"),
            )

    def test_window_type_registry_is_read_only(self) -> None:
        self.assertIsInstance(WINDOW_TYPE_NAMES, MappingProxyType)
        with self.assertRaises(TypeError):
            WINDOW_TYPE_NAMES[8] = "OTHER_WINDOW"  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
