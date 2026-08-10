"""Strict LCV references and bounded read-only ADS catalog enumeration."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Final, Protocol, cast, runtime_checkable

from ads_bridge._json import JSONValue
from ads_bridge.snapshots import WorkspaceSnapshot

CATALOG_LISTING_SCHEMA: Final = "ads-bridge-catalog-listing/1"
MAX_CATALOG_ITEMS: Final = 500
MAX_CATALOG_SCAN_ITEMS: Final = 10_000
MAX_CATALOG_NAME_CODEPOINTS: Final = 512


class CatalogLevel(StrEnum):
    """Hierarchy level represented by one catalog scope or listing."""

    WORKSPACE = "workspace"
    LIBRARIES = "libraries"
    LIBRARY = "library"
    CELLS = "cells"
    CELL = "cell"
    VIEWS = "views"
    VIEW = "view"


class CatalogReadErrorCode(StrEnum):
    """Stable, non-secret failure codes for ADS catalog reads."""

    NO_ACTIVE_WORKSPACE = "no_active_workspace"
    WORKSPACE_CHANGED = "workspace_changed"
    TARGET_NOT_FOUND = "target_not_found"
    INVALID_ADS_DATA = "invalid_ads_data"
    ITEM_LIMIT_EXCEEDED = "item_limit_exceeded"


class CatalogReadError(RuntimeError):
    """A catalog read failed without retaining ADS objects or target text."""

    def __init__(self, code: CatalogReadErrorCode, safe_message: str) -> None:
        """Store a stable code and bounded public message."""

        if not isinstance(code, CatalogReadErrorCode):
            raise TypeError("catalog read error code must be a CatalogReadErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("catalog read error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


def _require_name(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_CATALOG_NAME_CODEPOINTS:
        raise ValueError(f"{field} must be a non-empty bounded string")
    if ":" in value or any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError(f"{field} must not contain colon or control characters")
    return value


def _require_workspace_path(value: object) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 4_096:
        raise ValueError("reference.workspace_path must be a non-empty bounded string")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("reference.workspace_path must not contain control characters")
    path = PurePosixPath(value)
    if not path.is_absolute() or path == PurePosixPath("/") or ".." in path.parts or path.as_posix() != value:
        raise ValueError("reference.workspace_path must be a canonical non-root absolute POSIX path")
    return value


def _exact_mapping(value: object, *, field: str, expected: set[str]) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ValueError(f"{field} fields do not match the schema")
    return value


@dataclass(frozen=True)
class CatalogReference:
    """Case-sensitive workspace, library, cell, or view identity."""

    workspace_path: str
    library: str | None = None
    cell: str | None = None
    view: str | None = None

    def __post_init__(self) -> None:
        """Validate components and reject hierarchy gaps."""

        workspace_path = _require_workspace_path(self.workspace_path)
        library = None if self.library is None else _require_name(self.library, field="reference.library")
        cell = None if self.cell is None else _require_name(self.cell, field="reference.cell")
        view = None if self.view is None else _require_name(self.view, field="reference.view")
        if library is None and (cell is not None or view is not None):
            raise ValueError("cell or view reference requires a library")
        if cell is None and view is not None:
            raise ValueError("view reference requires a cell")
        object.__setattr__(self, "workspace_path", workspace_path)
        object.__setattr__(self, "library", library)
        object.__setattr__(self, "cell", cell)
        object.__setattr__(self, "view", view)

    @property
    def level(self) -> CatalogLevel:
        """Return the exact hierarchy level of this reference."""

        if self.view is not None:
            return CatalogLevel.VIEW
        if self.cell is not None:
            return CatalogLevel.CELL
        if self.library is not None:
            return CatalogLevel.LIBRARY
        return CatalogLevel.WORKSPACE

    @property
    def lcv_name(self) -> str | None:
        """Return the unambiguous ADS LCV string for a view reference."""

        if self.view is None:
            return None
        if self.library is None or self.cell is None:  # pragma: no cover - guarded by construction
            raise RuntimeError("view reference lost its parent identity")
        return f"{self.library}:{self.cell}:{self.view}"

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CatalogReference:
        """Parse an exact four-field reference object."""

        parsed = _exact_mapping(
            value,
            field="reference",
            expected={"workspace_path", "library", "cell", "view"},
        )
        return cls(
            workspace_path=parsed["workspace_path"],  # type: ignore[arg-type]
            library=parsed["library"],  # type: ignore[arg-type]
            cell=parsed["cell"],  # type: ignore[arg-type]
            view=parsed["view"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable transport representation."""

        return {
            "workspace_path": self.workspace_path,
            "library": self.library,
            "cell": self.cell,
            "view": self.view,
        }


@dataclass(frozen=True)
class CatalogEntry:
    """One exact catalog reference and optional view type identity."""

    reference: CatalogReference
    view_type_name: str | None = None

    def __post_init__(self) -> None:
        """Require view type metadata exactly for view entries."""

        if not isinstance(self.reference, CatalogReference):
            raise TypeError("catalog entry reference must be a CatalogReference")
        view_type_name = (
            None if self.view_type_name is None else _require_name(self.view_type_name, field="entry.view_type_name")
        )
        if self.reference.level is CatalogLevel.VIEW and view_type_name is None:
            raise ValueError("view entry requires view_type_name")
        if self.reference.level is not CatalogLevel.VIEW and view_type_name is not None:
            raise ValueError("only a view entry may carry view_type_name")
        object.__setattr__(self, "view_type_name", view_type_name)

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CatalogEntry:
        """Parse one exact catalog entry."""

        parsed = _exact_mapping(value, field="catalog item", expected={"reference", "view_type_name"})
        reference = parsed["reference"]
        if not isinstance(reference, Mapping):
            raise ValueError("catalog item reference must be an object")
        return cls(
            reference=CatalogReference.from_dict(reference),
            view_type_name=parsed["view_type_name"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact catalog item object."""

        return {"reference": self.reference.to_dict(), "view_type_name": self.view_type_name}


_LISTING_SCOPE_LEVEL: Final = {
    CatalogLevel.LIBRARIES: CatalogLevel.WORKSPACE,
    CatalogLevel.CELLS: CatalogLevel.LIBRARY,
    CatalogLevel.VIEWS: CatalogLevel.CELL,
}
_LISTING_ITEM_LEVEL: Final = {
    CatalogLevel.LIBRARIES: CatalogLevel.LIBRARY,
    CatalogLevel.CELLS: CatalogLevel.CELL,
    CatalogLevel.VIEWS: CatalogLevel.VIEW,
}


def _reference_sort_key(reference: CatalogReference) -> tuple[str, str, str]:
    return (reference.library or "", reference.cell or "", reference.view or "")


def _is_child(scope: CatalogReference, child: CatalogReference) -> bool:
    if scope.workspace_path != child.workspace_path:
        return False
    if scope.library is not None and scope.library != child.library:
        return False
    return scope.cell is None or scope.cell == child.cell


@dataclass(frozen=True)
class CatalogListing:
    """Stable sorted result for one bounded hierarchy enumeration."""

    level: CatalogLevel
    workspace: WorkspaceSnapshot
    scope: CatalogReference
    items: tuple[CatalogEntry, ...]

    def __post_init__(self) -> None:
        """Enforce scope, item hierarchy, order, uniqueness, and count limits."""

        if self.level not in _LISTING_SCOPE_LEVEL:
            raise ValueError("catalog listing level must be libraries, cells, or views")
        if not isinstance(self.workspace, WorkspaceSnapshot):
            raise TypeError("catalog listing workspace must be a WorkspaceSnapshot")
        if not isinstance(self.scope, CatalogReference):
            raise TypeError("catalog listing scope must be a CatalogReference")
        if not isinstance(self.items, tuple) or any(not isinstance(item, CatalogEntry) for item in self.items):
            raise TypeError("catalog listing items must be a tuple of CatalogEntry values")
        if self.workspace.path != self.scope.workspace_path:
            raise ValueError("catalog listing workspace does not match its scope")
        if self.scope.level is not _LISTING_SCOPE_LEVEL[self.level]:
            raise ValueError("catalog listing scope is at the wrong hierarchy level")
        if len(self.items) > MAX_CATALOG_SCAN_ITEMS:
            raise ValueError("catalog listing exceeds the scan limit")
        expected_item_level = _LISTING_ITEM_LEVEL[self.level]
        references = tuple(item.reference for item in self.items)
        if any(
            reference.level is not expected_item_level or not _is_child(self.scope, reference)
            for reference in references
        ):
            raise ValueError("catalog listing item is outside its exact scope")
        keys = tuple(_reference_sort_key(reference) for reference in references)
        if keys != tuple(sorted(keys)):
            raise ValueError("catalog listing items must use stable case-sensitive order")
        if len(set(keys)) != len(keys):
            raise ValueError("catalog listing items must be unique")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CatalogListing:
        """Parse one exact versioned catalog listing."""

        parsed = _exact_mapping(
            value,
            field="catalog listing",
            expected={"schema", "level", "workspace", "scope", "count", "items"},
        )
        if parsed["schema"] != CATALOG_LISTING_SCHEMA:
            raise ValueError("catalog listing schema is unsupported")
        level_value = parsed["level"]
        if not isinstance(level_value, str):
            raise ValueError("catalog listing level is unsupported") from None
        try:
            level = CatalogLevel(level_value)
        except ValueError:
            raise ValueError("catalog listing level is unsupported") from None
        workspace_value = parsed["workspace"]
        scope_value = parsed["scope"]
        items_value = parsed["items"]
        if not isinstance(workspace_value, Mapping) or not isinstance(scope_value, Mapping):
            raise ValueError("catalog listing workspace and scope must be objects")
        if not isinstance(items_value, list) or any(not isinstance(item, Mapping) for item in items_value):
            raise ValueError("catalog listing items must be an object list")
        if type(parsed["count"]) is not int or parsed["count"] != len(items_value):
            raise ValueError("catalog listing count must match its items")
        return cls(
            level=level,
            workspace=WorkspaceSnapshot.from_dict(workspace_value),
            scope=CatalogReference.from_dict(scope_value),
            items=tuple(CatalogEntry.from_dict(item) for item in items_value),
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object matching the listing schema."""

        return {
            "schema": CATALOG_LISTING_SCHEMA,
            "level": self.level.value,
            "workspace": self.workspace.to_dict(),
            "scope": self.scope.to_dict(),
            "count": len(self.items),
            "items": [item.to_dict() for item in self.items],
        }


@runtime_checkable
class CatalogReader(Protocol):
    """Read-only catalog adapter surface used by later handlers and fakes."""

    def list_libraries(self, scope: CatalogReference) -> CatalogListing:
        """List open libraries below an exact workspace scope."""

    def list_cells(self, scope: CatalogReference) -> CatalogListing:
        """List cells below an exact library scope."""

    def list_views(self, scope: CatalogReference) -> CatalogListing:
        """List views below an exact cell scope."""


class AdsCatalogReader:
    """Enumerate documented ADS workspace collections without importing ADS eagerly."""

    def __init__(self, de_module: object) -> None:
        """Store an injected ``keysight.ads.de`` module or test double."""

        if de_module is None:
            raise TypeError("ADS DE module must not be None")
        self._de_module = de_module

    def list_libraries(self, scope: CatalogReference) -> CatalogListing:
        """List ``Workspace.libraries`` in stable case-sensitive order."""

        self._require_scope(scope, CatalogLevel.WORKSPACE)
        workspace_object, workspace = self._active_workspace(scope)
        entries = self._collect(
            self._attribute(workspace_object, "libraries"),
            lambda library: CatalogEntry(CatalogReference(scope.workspace_path, library=self._name(library, "name"))),
        )
        return CatalogListing(CatalogLevel.LIBRARIES, workspace, scope, entries)

    def list_cells(self, scope: CatalogReference) -> CatalogListing:
        """Resolve one exact library and list its ``cells`` collection."""

        self._require_scope(scope, CatalogLevel.LIBRARY)
        workspace_object, workspace = self._active_workspace(scope)
        library = self._resolve_named(self._attribute(workspace_object, "libraries"), scope.library, "name")
        entries = self._collect(
            self._attribute(library, "cells"),
            lambda cell: CatalogEntry(
                CatalogReference(scope.workspace_path, library=scope.library, cell=self._name(cell, "name"))
            ),
        )
        return CatalogListing(CatalogLevel.CELLS, workspace, scope, entries)

    def list_views(self, scope: CatalogReference) -> CatalogListing:
        """Resolve one exact cell and list its views with documented type names."""

        self._require_scope(scope, CatalogLevel.CELL)
        workspace_object, workspace = self._active_workspace(scope)
        library = self._resolve_named(self._attribute(workspace_object, "libraries"), scope.library, "name")
        cell = self._resolve_named(self._attribute(library, "cells"), scope.cell, "name")
        entries = self._collect(
            self._attribute(cell, "views"),
            lambda view: CatalogEntry(
                CatalogReference(
                    scope.workspace_path,
                    library=scope.library,
                    cell=scope.cell,
                    view=self._name(view, "name"),
                ),
                view_type_name=self._name(view, "view_type_name"),
            ),
        )
        return CatalogListing(CatalogLevel.VIEWS, workspace, scope, entries)

    @staticmethod
    def _require_scope(scope: CatalogReference, expected: CatalogLevel) -> None:
        if not isinstance(scope, CatalogReference):
            raise TypeError("catalog scope must be a CatalogReference")
        if scope.level is not expected:
            raise ValueError("catalog scope is at the wrong hierarchy level")

    def _active_workspace(self, scope: CatalogReference) -> tuple[object, WorkspaceSnapshot]:
        try:
            workspace_is_open = self._attribute(self._de_module, "workspace_is_open")
            if not callable(workspace_is_open):
                raise TypeError("workspace_is_open is not callable")
            is_open = workspace_is_open()
        except BaseException as exc:
            raise CatalogReadError(
                CatalogReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a valid workspace availability result.",
            ) from exc
        if type(is_open) is not bool:
            raise CatalogReadError(
                CatalogReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a valid workspace availability result.",
            )
        if not is_open:
            raise CatalogReadError(
                CatalogReadErrorCode.NO_ACTIVE_WORKSPACE,
                "ADS has no active workspace.",
            )
        try:
            active_workspace_function = self._attribute(self._de_module, "active_workspace")
            if not callable(active_workspace_function):
                raise TypeError("active_workspace is not callable")
            active_workspace = active_workspace_function()
            workspace_path = str(self._attribute(active_workspace, "path"))
            workspace = WorkspaceSnapshot(name=PurePosixPath(workspace_path).name, path=workspace_path)
        except BaseException as exc:
            raise CatalogReadError(
                CatalogReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a valid active workspace identity.",
            ) from exc
        if workspace.path != scope.workspace_path:
            raise CatalogReadError(
                CatalogReadErrorCode.WORKSPACE_CHANGED,
                "The active ADS workspace does not match the exact catalog scope.",
            )
        return active_workspace, workspace

    @staticmethod
    def _attribute(value: object, name: str) -> object:
        try:
            return getattr(value, name)
        except BaseException as exc:
            raise CatalogReadError(
                CatalogReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a documented catalog collection.",
            ) from exc

    @staticmethod
    def _name(value: object, attribute: str) -> str:
        try:
            return _require_name(getattr(value, attribute), field="ADS catalog name")
        except BaseException as exc:
            raise CatalogReadError(
                CatalogReadErrorCode.INVALID_ADS_DATA,
                "ADS returned an invalid catalog name.",
            ) from exc

    @classmethod
    def _resolve_named(cls, collection: object, name: str | None, attribute: str) -> object:
        if name is None:  # pragma: no cover - guarded by scope level
            raise RuntimeError("exact catalog scope lost a required name")
        try:
            candidate = collection[name]  # type: ignore[index]
        except (IndexError, KeyError, LookupError):
            raise CatalogReadError(
                CatalogReadErrorCode.TARGET_NOT_FOUND,
                "The exact catalog target does not exist in the active workspace.",
            ) from None
        except BaseException as exc:
            raise CatalogReadError(
                CatalogReadErrorCode.INVALID_ADS_DATA,
                "ADS could not resolve an exact catalog target.",
            ) from exc
        if cls._name(candidate, attribute) != name:
            raise CatalogReadError(
                CatalogReadErrorCode.TARGET_NOT_FOUND,
                "The exact catalog target does not exist in the active workspace.",
            )
        return candidate

    @staticmethod
    def _collect(collection: object, factory: Callable[[object], CatalogEntry]) -> tuple[CatalogEntry, ...]:
        try:
            iterator = iter(cast(Iterable[object], collection))
            values: list[CatalogEntry] = []
            for item in iterator:
                if len(values) >= MAX_CATALOG_SCAN_ITEMS:
                    raise CatalogReadError(
                        CatalogReadErrorCode.ITEM_LIMIT_EXCEEDED,
                        "The ADS catalog exceeds the bounded scan limit.",
                    )
                values.append(factory(item))
        except CatalogReadError:
            raise
        except BaseException as exc:
            raise CatalogReadError(
                CatalogReadErrorCode.INVALID_ADS_DATA,
                "ADS could not enumerate a documented catalog collection.",
            ) from exc
        return tuple(sorted(values, key=lambda value: _reference_sort_key(value.reference)))


__all__ = [
    "CATALOG_LISTING_SCHEMA",
    "MAX_CATALOG_ITEMS",
    "MAX_CATALOG_SCAN_ITEMS",
    "MAX_CATALOG_NAME_CODEPOINTS",
    "AdsCatalogReader",
    "CatalogEntry",
    "CatalogLevel",
    "CatalogListing",
    "CatalogReadError",
    "CatalogReadErrorCode",
    "CatalogReader",
    "CatalogReference",
]
