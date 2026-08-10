"""Unit tests for deterministic schematic target resolution."""

from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path, PurePosixPath

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.targeting import (  # noqa: E402
    MAX_TARGET_CANDIDATE_WINDOWS,
    TARGET_CANDIDATES_SCHEMA,
    TARGET_RESOLUTION_SCHEMA,
    AdsSchematicTargetResolver,
    SchematicTargetResolver,
    TargetCandidate,
    TargetResolutionError,
    TargetResolutionErrorCode,
    TargetSelection,
)

WORKSPACE_PATH = "/home/userone/Desktop/MyWorkspace_wrk"


@dataclass
class _Workspace:
    path: PurePosixPath


class _DeModule:
    def __init__(self, path: str | None = WORKSPACE_PATH) -> None:
        self.path = path

    def workspace_is_open(self) -> bool:
        return self.path is not None

    def active_workspace(self) -> _Workspace:
        if self.path is None:
            raise RuntimeError("workspace closed")
        return _Workspace(PurePosixPath(self.path))


@dataclass
class _Design:
    lib_name: str
    cell_name: str
    view_name: str = "schematic"
    is_schematic: bool = True


@dataclass
class _Window:
    design: _Design
    window_type: int = 1


class _WindowType(IntEnum):
    MAIN_WINDOW = 0
    SCHEMATIC_WINDOW = 1


class _AppModule:
    WindowType = _WindowType

    def __init__(self, current: _Window | None, windows: list[_Window]) -> None:
        self.current = current
        self.windows = windows
        self.find_calls = 0
        self.find_arguments: list[_WindowType] = []

    def current_window(self) -> _Window | None:
        return self.current

    def find_windows_by_type(self, window_type: _WindowType) -> list[_Window]:
        self.find_calls += 1
        self.find_arguments.append(window_type)
        return [window for window in self.windows if window.window_type == int(window_type)]


def _resolver(app: _AppModule, *, de: object | None = None) -> AdsSchematicTargetResolver:
    return AdsSchematicTargetResolver(
        _DeModule() if de is None else de,
        app,
        design_from_window=lambda window: window.design,  # type: ignore[attr-defined]
    )


class TargetResolutionTests(unittest.TestCase):
    """Verify explicit, focused, fallback, and ambiguous resolution rules."""

    def test_current_schematic_window_wins_without_enumeration(self) -> None:
        current = _Window(_Design("Lib", "Focused"))
        app = _AppModule(current, [current, _Window(_Design("Lib", "Other"))])
        resolver = _resolver(app)
        self.assertIsInstance(resolver, SchematicTargetResolver)

        resolved = resolver.resolve()

        self.assertEqual(resolved.target, CatalogReference(WORKSPACE_PATH, "Lib", "Focused", "schematic"))
        self.assertIs(resolved.design, current.design)
        self.assertIs(resolved.selection, TargetSelection.CURRENT_WINDOW)
        self.assertEqual(app.find_calls, 0)
        self.assertEqual(resolved.to_dict()["schema"], TARGET_RESOLUTION_SCHEMA)

    def test_non_schematic_current_window_uses_only_open_schematic(self) -> None:
        schematic = _Window(_Design("Lib", "Only"))
        app = _AppModule(_Window(_Design("Lib", "Console"), window_type=0), [schematic])

        resolved = _resolver(app).resolve()

        self.assertEqual(resolved.target.cell, "Only")
        self.assertIs(resolved.selection, TargetSelection.ONLY_OPEN_SCHEMATIC)
        self.assertEqual(app.find_calls, 1)
        self.assertEqual(app.find_arguments, [_WindowType.SCHEMATIC_WINDOW])

    def test_explicit_target_matches_case_sensitively_among_multiple_windows(self) -> None:
        upper = _Window(_Design("Lib", "Top"))
        lower = _Window(_Design("lib", "Top"))
        app = _AppModule(None, [lower, upper])
        target = CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic")

        resolved = _resolver(app).resolve(target)

        self.assertEqual(resolved.target, target)
        self.assertIs(resolved.design, upper.design)
        self.assertIs(resolved.selection, TargetSelection.EXPLICIT)

    def test_multiple_fallback_windows_are_rejected_with_sorted_grouped_candidates(self) -> None:
        duplicate_a = _Window(_Design("Lib", "A"))
        duplicate_a_two = _Window(_Design("Lib", "A"))
        b = _Window(_Design("Lib", "B"))
        app = _AppModule(None, [b, duplicate_a_two, duplicate_a])

        with self.assertRaises(TargetResolutionError) as captured:
            _resolver(app).resolve()

        error = captured.exception
        self.assertEqual(error.code, TargetResolutionErrorCode.AMBIGUOUS_TARGET)
        self.assertEqual([(item.reference.cell, item.window_count) for item in error.candidates], [("A", 2), ("B", 1)])
        self.assertEqual(error.to_dict()["schema"], TARGET_CANDIDATES_SCHEMA)

    def test_duplicate_windows_for_one_explicit_target_remain_ambiguous(self) -> None:
        target = CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic")
        app = _AppModule(None, [_Window(_Design("Lib", "Top")), _Window(_Design("Lib", "Top"))])

        with self.assertRaises(TargetResolutionError) as captured:
            _resolver(app).resolve(target)

        self.assertEqual(captured.exception.code, TargetResolutionErrorCode.AMBIGUOUS_TARGET)
        self.assertEqual(captured.exception.candidates[0].window_count, 2)

    def test_zero_or_missing_explicit_target_returns_available_candidates(self) -> None:
        with self.assertRaises(TargetResolutionError) as absent:
            _resolver(_AppModule(None, [])).resolve()
        self.assertEqual(absent.exception.code, TargetResolutionErrorCode.TARGET_NOT_FOUND)
        self.assertEqual(absent.exception.candidates, ())

        app = _AppModule(None, [_Window(_Design("Lib", "Candidate"))])
        with self.assertRaises(TargetResolutionError) as missing:
            _resolver(app).resolve(CatalogReference(WORKSPACE_PATH, "Lib", "Missing", "schematic"))
        self.assertEqual(missing.exception.code, TargetResolutionErrorCode.TARGET_NOT_FOUND)
        self.assertEqual([item.reference.cell for item in missing.exception.candidates], ["Candidate"])

    def test_workspace_mismatch_and_closed_workspace_fail_before_window_access(self) -> None:
        app = _AppModule(None, [])
        with self.assertRaises(TargetResolutionError) as changed:
            _resolver(app).resolve(CatalogReference("/other/workspace", "Lib", "Top", "schematic"))
        self.assertEqual(changed.exception.code, TargetResolutionErrorCode.WORKSPACE_CHANGED)
        self.assertEqual(app.find_calls, 0)

        with self.assertRaises(TargetResolutionError) as closed:
            _resolver(app, de=_DeModule(None)).resolve()
        self.assertEqual(closed.exception.code, TargetResolutionErrorCode.NO_ACTIVE_WORKSPACE)

    def test_invalid_window_design_and_candidate_limit_fail_closed(self) -> None:
        invalid = _Window(_Design("Lib", "Top", is_schematic=False))
        with self.assertRaises(TargetResolutionError) as invalid_design:
            _resolver(_AppModule(invalid, [invalid])).resolve()
        self.assertEqual(invalid_design.exception.code, TargetResolutionErrorCode.INVALID_ADS_DATA)

        windows = [_Window(_Design("Lib", f"Cell{index:02d}")) for index in range(MAX_TARGET_CANDIDATE_WINDOWS + 1)]
        with self.assertRaises(TargetResolutionError) as limited:
            _resolver(_AppModule(None, windows)).resolve()
        self.assertEqual(limited.exception.code, TargetResolutionErrorCode.CANDIDATE_LIMIT_EXCEEDED)

    def test_exact_fields_and_candidate_order_are_enforced(self) -> None:
        app = _AppModule(None, [_Window(_Design("Lib", "B")), _Window(_Design("Lib", "A"))])
        with self.assertRaises(TargetResolutionError) as captured:
            _resolver(app).resolve()
        value = captured.exception.candidates[0].to_dict()
        value["extra"] = None

        with self.assertRaisesRegex(ValueError, "fields do not match"):
            TargetCandidate.from_dict(value)

        self.assertNotIn("design", captured.exception.to_dict())
        self.assertEqual([item.reference.cell for item in captured.exception.candidates], ["A", "B"])


if __name__ == "__main__":
    unittest.main()
