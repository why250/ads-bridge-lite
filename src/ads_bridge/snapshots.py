"""Strict transport-neutral session, window, and workspace snapshots."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Final

from ads_bridge._json import JSONValue

SESSION_SNAPSHOT_SCHEMA: Final = "ads-bridge-session-snapshot/1"
MAX_SNAPSHOT_TEXT_CODEPOINTS: Final = 4_096
MAX_WINDOW_TYPE_CODE: Final = 2**31 - 1

WINDOW_TYPE_NAMES: Mapping[int, str] = MappingProxyType(
    {
        0: "MAIN_WINDOW",
        1: "SCHEMATIC_WINDOW",
        2: "LAYOUT_WINDOW",
        3: "SYMBOL_WINDOW",
        4: "BROWSER_WINDOW",
        5: "SUBSTRATE_WINDOW",
        6: "NOTEBOOK_WINDOW",
        7: "CONFIG_VIEW_WINDOW",
    }
)
_DESIGN_WINDOW_TYPE_CODES: Final = frozenset({1, 2, 3})
_WINDOW_TYPE_NAME_PATTERN: Final = re.compile(r"[A-Z][A-Z0-9_]{0,127}")


def _require_bounded_text(value: object, *, field: str, maximum: int = MAX_SNAPSHOT_TEXT_CODEPOINTS) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum:
        raise ValueError(f"{field} must be a non-empty bounded string")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError(f"{field} must not contain control characters")
    return value


def _optional_bounded_text(value: object, *, field: str, maximum: int = MAX_SNAPSHOT_TEXT_CODEPOINTS) -> str | None:
    if value is None:
        return None
    return _require_bounded_text(value, field=field, maximum=maximum)


def _require_exact_mapping(value: object, *, field: str, expected: set[str]) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ValueError(f"{field} fields do not match the schema")
    return value


def _require_window_type_code(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_WINDOW_TYPE_CODE:
        raise ValueError("window.type_code must be a bounded non-negative integer")
    return int(value)


def canonical_window_type_name(type_code: int) -> str:
    """Return the stable ADS window type name for one validated integer code."""

    code = _require_window_type_code(type_code)
    return WINDOW_TYPE_NAMES.get(code, f"UNKNOWN_{code}")


def _require_workspace_path(value: object) -> str:
    text = _require_bounded_text(value, field="workspace.path")
    path = PurePosixPath(text)
    if not path.is_absolute() or path == PurePosixPath("/") or ".." in path.parts or path.as_posix() != text:
        raise ValueError("workspace.path must be a canonical non-root absolute POSIX path")
    return text


@dataclass(frozen=True)
class WorkspaceSnapshot:
    """Stable identity of the active ADS workspace."""

    name: str
    path: str

    def __post_init__(self) -> None:
        """Validate bounded workspace name and canonical host path."""

        object.__setattr__(self, "name", _require_bounded_text(self.name, field="workspace.name", maximum=512))
        object.__setattr__(self, "path", _require_workspace_path(self.path))

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> WorkspaceSnapshot:
        """Parse one exact workspace snapshot object."""

        parsed = _require_exact_mapping(value, field="workspace", expected={"name", "path"})
        return cls(name=parsed["name"], path=parsed["path"])  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object matching the workspace schema."""

        return {"name": self.name, "path": self.path}


@dataclass(frozen=True)
class WindowSnapshot:
    """Stable type and optional LCV identity of the current ADS window."""

    type_code: int
    type_name: str
    lcv_name: str | None

    def __post_init__(self) -> None:
        """Require canonical type names and bounded design identity."""

        code = _require_window_type_code(self.type_code)
        type_name = _require_bounded_text(self.type_name, field="window.type_name", maximum=128)
        if _WINDOW_TYPE_NAME_PATTERN.fullmatch(type_name) is None or type_name != canonical_window_type_name(code):
            raise ValueError("window.type_name does not match the canonical name for type_code")
        lcv_name = _optional_bounded_text(self.lcv_name, field="window.lcv_name", maximum=2_048)
        if lcv_name is not None and code not in _DESIGN_WINDOW_TYPE_CODES:
            raise ValueError("only schematic, layout, or symbol windows may carry an LCV name")
        object.__setattr__(self, "type_code", code)
        object.__setattr__(self, "type_name", type_name)
        object.__setattr__(self, "lcv_name", lcv_name)

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> WindowSnapshot:
        """Parse one exact window snapshot object."""

        parsed = _require_exact_mapping(value, field="window", expected={"type_code", "type_name", "lcv_name"})
        return cls(
            type_code=parsed["type_code"],  # type: ignore[arg-type]
            type_name=parsed["type_name"],  # type: ignore[arg-type]
            lcv_name=parsed["lcv_name"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object matching the window schema."""

        return {"type_code": self.type_code, "type_name": self.type_name, "lcv_name": self.lcv_name}


@dataclass(frozen=True)
class SessionSnapshot:
    """Read-only PDE, active workspace, and current-window snapshot."""

    is_pde_app: bool
    workspace: WorkspaceSnapshot | None
    current_window: WindowSnapshot | None

    def __post_init__(self) -> None:
        """Enforce exact types and cross-object session invariants."""

        if type(self.is_pde_app) is not bool:
            raise TypeError("session.is_pde_app must be a boolean")
        if self.workspace is not None and not isinstance(self.workspace, WorkspaceSnapshot):
            raise TypeError("session.workspace must be a WorkspaceSnapshot or None")
        if self.current_window is not None and not isinstance(self.current_window, WindowSnapshot):
            raise TypeError("session.current_window must be a WindowSnapshot or None")
        if not self.is_pde_app and (self.workspace is not None or self.current_window is not None):
            raise ValueError("a non-PDE session cannot report workspace or window identity")
        if self.current_window is not None and self.current_window.lcv_name is not None and self.workspace is None:
            raise ValueError("a window LCV identity requires an active workspace")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> SessionSnapshot:
        """Parse an exact versioned session snapshot object."""

        parsed = _require_exact_mapping(
            value,
            field="session",
            expected={"schema", "is_pde_app", "workspace", "current_window"},
        )
        if parsed["schema"] != SESSION_SNAPSHOT_SCHEMA:
            raise ValueError("session snapshot schema is unsupported")
        workspace_value = parsed["workspace"]
        window_value = parsed["current_window"]
        workspace = None
        if workspace_value is not None:
            if not isinstance(workspace_value, Mapping):
                raise ValueError("session.workspace must be null or an object")
            workspace = WorkspaceSnapshot.from_dict(workspace_value)
        current_window = None
        if window_value is not None:
            if not isinstance(window_value, Mapping):
                raise ValueError("session.current_window must be null or an object")
            current_window = WindowSnapshot.from_dict(window_value)
        return cls(is_pde_app=parsed["is_pde_app"], workspace=workspace, current_window=current_window)  # type: ignore[arg-type]

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object matching the stable session schema."""

        return {
            "schema": SESSION_SNAPSHOT_SCHEMA,
            "is_pde_app": self.is_pde_app,
            "workspace": None if self.workspace is None else self.workspace.to_dict(),
            "current_window": None if self.current_window is None else self.current_window.to_dict(),
        }


__all__ = [
    "MAX_SNAPSHOT_TEXT_CODEPOINTS",
    "MAX_WINDOW_TYPE_CODE",
    "SESSION_SNAPSHOT_SCHEMA",
    "WINDOW_TYPE_NAMES",
    "SessionSnapshot",
    "WindowSnapshot",
    "WorkspaceSnapshot",
    "canonical_window_type_name",
]
