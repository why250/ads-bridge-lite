"""Deterministic focused-window and explicit schematic target resolution."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Final, NoReturn, Protocol, cast, runtime_checkable

from ads_bridge._json import JSONValue
from ads_bridge.catalog import CatalogLevel, CatalogReference
from ads_bridge.snapshots import WorkspaceSnapshot

TARGET_CANDIDATES_SCHEMA: Final = "ads-bridge-target-candidates/1"
TARGET_RESOLUTION_SCHEMA: Final = "ads-bridge-target-resolution/1"
MAX_TARGET_CANDIDATE_WINDOWS: Final = 32
SCHEMATIC_WINDOW_TYPE_CODE: Final = 1


class TargetSelection(StrEnum):
    """Deterministic rule that selected one schematic target."""

    EXPLICIT = "explicit"
    CURRENT_WINDOW = "current_window"
    ONLY_OPEN_SCHEMATIC = "only_open_schematic"


class TargetResolutionErrorCode(StrEnum):
    """Stable, non-secret target resolution failure codes."""

    NO_ACTIVE_WORKSPACE = "no_active_workspace"
    WORKSPACE_CHANGED = "workspace_changed"
    TARGET_NOT_FOUND = "target_not_found"
    AMBIGUOUS_TARGET = "ambiguous_target"
    CANDIDATE_LIMIT_EXCEEDED = "candidate_limit_exceeded"
    INVALID_ADS_DATA = "invalid_ads_data"


@dataclass(frozen=True)
class TargetCandidate:
    """One exact target and the number of open windows that expose it."""

    reference: CatalogReference
    window_count: int

    def __post_init__(self) -> None:
        """Require an exact view reference and bounded positive count."""

        if not isinstance(self.reference, CatalogReference) or self.reference.level is not CatalogLevel.VIEW:
            raise ValueError("target candidate must contain an exact view reference")
        if type(self.window_count) is not int or not 1 <= self.window_count <= MAX_TARGET_CANDIDATE_WINDOWS:
            raise ValueError("target candidate window_count is outside the bound")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> TargetCandidate:
        """Parse one exact candidate object."""

        if set(value) != {"reference", "window_count"}:
            raise ValueError("target candidate fields do not match the schema")
        reference = value["reference"]
        if not isinstance(reference, Mapping):
            raise ValueError("target candidate reference must be an object")
        return cls(
            reference=CatalogReference.from_dict(reference),
            window_count=value["window_count"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact candidate object."""

        return {"reference": self.reference.to_dict(), "window_count": self.window_count}


class TargetResolutionError(RuntimeError):
    """Target resolution failed with bounded stable candidate details."""

    def __init__(
        self,
        code: TargetResolutionErrorCode,
        safe_message: str,
        *,
        candidates: tuple[TargetCandidate, ...] = (),
    ) -> None:
        """Store one stable code, message, and sorted candidate set."""

        if not isinstance(code, TargetResolutionErrorCode):
            raise TypeError("target resolution error code must be a TargetResolutionErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("target resolution error message must be a bounded string")
        if not isinstance(candidates, tuple) or any(
            not isinstance(candidate, TargetCandidate) for candidate in candidates
        ):
            raise TypeError("target resolution candidates must be a tuple of TargetCandidate values")
        keys = tuple(_reference_key(candidate.reference) for candidate in candidates)
        if keys != tuple(sorted(keys)) or len(set(keys)) != len(keys):
            raise ValueError("target resolution candidates must be sorted and unique")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message
        self.candidates = candidates

    def to_dict(self) -> dict[str, JSONValue]:
        """Return stable safe details suitable for a structured error."""

        return {
            "schema": TARGET_CANDIDATES_SCHEMA,
            "code": self.code.value,
            "candidates": [candidate.to_dict() for candidate in self.candidates],
        }


@dataclass(frozen=True)
class ResolvedSchematicTarget:
    """One deterministic target and its process-local resolved ADS design."""

    target: CatalogReference
    selection: TargetSelection
    design: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        """Validate the transport identity while leaving the design process-local."""

        if not isinstance(self.target, CatalogReference) or self.target.level is not CatalogLevel.VIEW:
            raise ValueError("resolved schematic target must be an exact view reference")
        if not isinstance(self.selection, TargetSelection):
            raise TypeError("resolved schematic selection must be a TargetSelection")
        if self.design is None:
            raise TypeError("resolved schematic design must not be None")

    def to_dict(self) -> dict[str, JSONValue]:
        """Return only the transport-safe target and selection identity."""

        return {
            "schema": TARGET_RESOLUTION_SCHEMA,
            "target": self.target.to_dict(),
            "selection": self.selection.value,
        }


@runtime_checkable
class SchematicTargetResolver(Protocol):
    """Resolve an exact or focused schematic without changing ADS state."""

    def resolve(self, explicit_target: CatalogReference | None = None) -> ResolvedSchematicTarget:
        """Return one unambiguous schematic target or raise a typed error."""


def _reference_key(reference: CatalogReference) -> tuple[str, str, str, str]:
    return (
        reference.workspace_path,
        reference.library or "",
        reference.cell or "",
        reference.view or "",
    )


class AdsSchematicTargetResolver:
    """Use documented ADS window APIs and an injected design extractor."""

    def __init__(
        self,
        de_module: object,
        app_module: object,
        *,
        design_from_window: Callable[[object], object],
    ) -> None:
        """Store injected ADS modules and a side-effect-free window adapter."""

        if de_module is None or app_module is None:
            raise TypeError("ADS DE and app modules must not be None")
        if not callable(design_from_window):
            raise TypeError("design_from_window must be callable")
        self._de_module = de_module
        self._app_module = app_module
        self._design_from_window = design_from_window

    def resolve(self, explicit_target: CatalogReference | None = None) -> ResolvedSchematicTarget:
        """Resolve an explicit target or the deterministic focused-window policy."""

        if explicit_target is not None and (
            not isinstance(explicit_target, CatalogReference) or explicit_target.level is not CatalogLevel.VIEW
        ):
            raise ValueError("explicit schematic target must be an exact view reference")
        workspace = self._active_workspace()
        if explicit_target is not None and explicit_target.workspace_path != workspace.path:
            raise TargetResolutionError(
                TargetResolutionErrorCode.WORKSPACE_CHANGED,
                "The active ADS workspace does not match the explicit target.",
            )
        if explicit_target is not None:
            return self._resolve_explicit(explicit_target, workspace)
        return self._resolve_focused(workspace)

    def _resolve_explicit(
        self,
        explicit_target: CatalogReference,
        workspace: WorkspaceSnapshot,
    ) -> ResolvedSchematicTarget:
        candidates = self._open_schematic_windows(workspace)
        matches = tuple(candidate for candidate in candidates if candidate[0] == explicit_target)
        grouped = self._group_candidates(candidates)
        if not matches:
            raise TargetResolutionError(
                TargetResolutionErrorCode.TARGET_NOT_FOUND,
                "The explicit schematic target is not open in ADS.",
                candidates=grouped,
            )
        if len(matches) != 1:
            raise TargetResolutionError(
                TargetResolutionErrorCode.AMBIGUOUS_TARGET,
                "More than one ADS window matches the explicit schematic target.",
                candidates=grouped,
            )
        return ResolvedSchematicTarget(explicit_target, TargetSelection.EXPLICIT, matches[0][1])

    def _resolve_focused(self, workspace: WorkspaceSnapshot) -> ResolvedSchematicTarget:
        current_window = self._call(self._app_module, "current_window")
        if current_window is not None:
            window_type = self._window_type(current_window)
            if window_type == SCHEMATIC_WINDOW_TYPE_CODE:
                target, design = self._candidate(current_window, workspace)
                return ResolvedSchematicTarget(target, TargetSelection.CURRENT_WINDOW, design)

        candidates = self._open_schematic_windows(workspace)
        if not candidates:
            raise TargetResolutionError(
                TargetResolutionErrorCode.TARGET_NOT_FOUND,
                "ADS does not have an open schematic target.",
            )
        if len(candidates) != 1:
            raise TargetResolutionError(
                TargetResolutionErrorCode.AMBIGUOUS_TARGET,
                "ADS has more than one open schematic target and the current window is not schematic.",
                candidates=self._group_candidates(candidates),
            )
        target, design = candidates[0]
        return ResolvedSchematicTarget(target, TargetSelection.ONLY_OPEN_SCHEMATIC, design)

    def _active_workspace(self) -> WorkspaceSnapshot:
        is_open = self._call(self._de_module, "workspace_is_open")
        if type(is_open) is not bool:
            self._invalid("ADS did not provide a valid workspace availability result.")
        if not is_open:
            raise TargetResolutionError(
                TargetResolutionErrorCode.NO_ACTIVE_WORKSPACE,
                "ADS has no active workspace.",
            )
        active_workspace = self._call(self._de_module, "active_workspace")
        try:
            path = str(self._attribute(active_workspace, "path"))
            return WorkspaceSnapshot(PurePosixPath(path).name, path)
        except TargetResolutionError:
            raise
        except BaseException as exc:
            raise TargetResolutionError(
                TargetResolutionErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a valid active workspace identity.",
            ) from exc

    def _open_schematic_windows(self, workspace: WorkspaceSnapshot) -> tuple[tuple[CatalogReference, object], ...]:
        find_windows = self._attribute(self._app_module, "find_windows_by_type")
        if not callable(find_windows):
            self._invalid("ADS did not provide documented schematic window enumeration.")
        try:
            window_type = self._schematic_window_type()
            raw_windows = find_windows(window_type)
            windows: list[object] = []
            for window in iter(cast(Iterable[object], raw_windows)):
                if len(windows) >= MAX_TARGET_CANDIDATE_WINDOWS:
                    raise TargetResolutionError(
                        TargetResolutionErrorCode.CANDIDATE_LIMIT_EXCEEDED,
                        "ADS has more open schematic windows than the candidate limit.",
                    )
                windows.append(window)
        except TargetResolutionError:
            raise
        except BaseException as exc:
            raise TargetResolutionError(
                TargetResolutionErrorCode.INVALID_ADS_DATA,
                "ADS could not enumerate documented schematic windows.",
            ) from exc
        candidates = tuple(self._candidate(window, workspace) for window in windows)
        return tuple(sorted(candidates, key=lambda candidate: _reference_key(candidate[0])))

    def _schematic_window_type(self) -> object:
        window_type_class = self._attribute(self._app_module, "WindowType")
        window_type = self._attribute(window_type_class, "SCHEMATIC_WINDOW")
        if isinstance(window_type, bool) or not isinstance(window_type, int):
            self._invalid("ADS did not provide the documented schematic WindowType value.")
        if int(window_type) != SCHEMATIC_WINDOW_TYPE_CODE:
            self._invalid("ADS schematic WindowType does not match the version-locked protocol code.")
        return window_type

    def _candidate(self, window: object, workspace: WorkspaceSnapshot) -> tuple[CatalogReference, object]:
        if self._window_type(window) != SCHEMATIC_WINDOW_TYPE_CODE:
            self._invalid("ADS returned a non-schematic window in schematic enumeration.")
        try:
            design = self._design_from_window(window)
            is_schematic = self._attribute(design, "is_schematic")
            if type(is_schematic) is not bool or not is_schematic:
                self._invalid("ADS window did not resolve to a valid schematic design.")
            reference = CatalogReference(
                workspace.path,
                library=self._name(design, "lib_name"),
                cell=self._name(design, "cell_name"),
                view=self._name(design, "view_name"),
            )
            return reference, design
        except TargetResolutionError:
            raise
        except BaseException as exc:
            raise TargetResolutionError(
                TargetResolutionErrorCode.INVALID_ADS_DATA,
                "ADS window did not provide a valid schematic identity.",
            ) from exc

    @staticmethod
    def _group_candidates(candidates: tuple[tuple[CatalogReference, object], ...]) -> tuple[TargetCandidate, ...]:
        counts: dict[CatalogReference, int] = {}
        for reference, _design in candidates:
            counts[reference] = counts.get(reference, 0) + 1
        return tuple(
            TargetCandidate(reference, count)
            for reference, count in sorted(counts.items(), key=lambda item: _reference_key(item[0]))
        )

    @classmethod
    def _window_type(cls, window: object) -> int:
        value = cls._attribute(window, "window_type")
        if isinstance(value, bool) or not isinstance(value, int):
            cls._invalid("ADS window did not provide a valid type code.")
        code = int(value)
        if not 0 <= code <= 2**31 - 1:
            cls._invalid("ADS window did not provide a valid type code.")
        return code

    @classmethod
    def _name(cls, value: object, attribute: str) -> str:
        name = cls._attribute(value, attribute)
        if not isinstance(name, str) or not 1 <= len(name) <= 512:
            cls._invalid("ADS schematic target contains an invalid name.")
        if ":" in name or any(ord(character) < 32 or ord(character) == 127 for character in name):
            cls._invalid("ADS schematic target contains an invalid name.")
        return name

    @classmethod
    def _call(cls, value: object, name: str) -> object:
        function = cls._attribute(value, name)
        if not callable(function):
            cls._invalid("ADS did not provide a documented target resolution function.")
        try:
            return function()
        except BaseException as exc:
            raise TargetResolutionError(
                TargetResolutionErrorCode.INVALID_ADS_DATA,
                "ADS target resolution function failed.",
            ) from exc

    @classmethod
    def _attribute(cls, value: object, name: str) -> object:
        try:
            return getattr(value, name)
        except BaseException as exc:
            raise TargetResolutionError(
                TargetResolutionErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a documented target resolution property.",
            ) from exc

    @staticmethod
    def _invalid(message: str) -> NoReturn:
        raise TargetResolutionError(TargetResolutionErrorCode.INVALID_ADS_DATA, message)


__all__ = [
    "MAX_TARGET_CANDIDATE_WINDOWS",
    "SCHEMATIC_WINDOW_TYPE_CODE",
    "TARGET_CANDIDATES_SCHEMA",
    "TARGET_RESOLUTION_SCHEMA",
    "AdsSchematicTargetResolver",
    "ResolvedSchematicTarget",
    "SchematicTargetResolver",
    "TargetCandidate",
    "TargetResolutionError",
    "TargetResolutionErrorCode",
    "TargetSelection",
]
