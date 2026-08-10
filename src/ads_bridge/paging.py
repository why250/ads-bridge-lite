"""Deterministic filtering, cursor pagination, summaries, and byte limits."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final, cast

from ads_bridge._json import JSONValue
from ads_bridge.catalog import (
    MAX_CATALOG_ITEMS,
    MAX_CATALOG_SCAN_ITEMS,
    CatalogEntry,
    CatalogLevel,
    CatalogListing,
    CatalogReference,
)
from ads_bridge.operations import MAX_SCHEMATIC_ITEMS
from ads_bridge.protocol import MAX_RESPONSE_BYTES
from ads_bridge.schematic import (
    MAX_SCHEMATIC_SCAN_ITEMS,
    InstancePinSnapshot,
    InstanceSnapshot,
    NetSnapshot,
    ParameterSnapshot,
    SchematicSnapshot,
)
from ads_bridge.snapshots import WorkspaceSnapshot

CATALOG_PAGE_SCHEMA: Final = "ads-bridge-catalog-page/1"
SCHEMATIC_PAGE_SCHEMA: Final = "ads-bridge-schematic-page/1"
PAGE_CURSOR_SCHEMA: Final = "ads-bridge-page-cursor/1"
MAX_PAGE_BYTES: Final = MAX_RESPONSE_BYTES // 2
MAX_CURSOR_CODEPOINTS: Final = 4_096
MAX_FILTER_CODEPOINTS: Final = 512

_CATALOG_OFFSET_KEYS: Final = frozenset({"items"})
_SCHEMATIC_OFFSET_KEYS: Final = frozenset({"instances", "nets", "pins", "parameters"})
_HEX_DIGEST_LENGTH: Final = 64
_MAX_PAGE_SOURCE_ITEMS: Final = max(MAX_CATALOG_SCAN_ITEMS, MAX_SCHEMATIC_SCAN_ITEMS)


class PaginationErrorCode(StrEnum):
    """Stable, non-secret pagination failure codes."""

    INVALID_CURSOR = "invalid_cursor"
    CURSOR_SOURCE_CHANGED = "cursor_source_changed"
    CURSOR_QUERY_CHANGED = "cursor_query_changed"
    ITEM_TOO_LARGE = "item_too_large"


class PaginationError(RuntimeError):
    """A bounded page could not be produced safely."""

    def __init__(self, code: PaginationErrorCode, safe_message: str) -> None:
        """Store one stable error code and bounded public message."""

        if not isinstance(code, PaginationErrorCode):
            raise TypeError("pagination error code must be a PaginationErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("pagination error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


def _exact_mapping(value: object, *, field: str, expected: set[str] | frozenset[str]) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ValueError(f"{field} fields do not match the schema")
    return value


def _optional_filter_text(value: object, *, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_FILTER_CODEPOINTS:
        raise ValueError(f"{field} must be null or a non-empty bounded string")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError(f"{field} must not contain control characters")
    return value


def _page_size(value: object, *, field: str, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{field} must be an integer in 1..{maximum}")
    return int(value)


def _cursor_text(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_CURSOR_CODEPOINTS:
        raise ValueError("cursor must be null or a bounded string")
    if not value.isascii() or any(
        character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for character in value
    ):
        raise ValueError("cursor contains unsupported characters")
    return value


def _canonical_bytes(value: Mapping[str, JSONValue]) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _sha256(value: Mapping[str, JSONValue]) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


@dataclass(frozen=True)
class PageSummary:
    """Counts for one complete, filtered, and paged section."""

    total_count: int
    matched_count: int
    offset: int
    returned_count: int

    def __post_init__(self) -> None:
        """Validate monotonic bounded section counts."""

        for field, value in (
            ("total_count", self.total_count),
            ("matched_count", self.matched_count),
            ("offset", self.offset),
            ("returned_count", self.returned_count),
        ):
            if type(value) is not int or not 0 <= value <= _MAX_PAGE_SOURCE_ITEMS:
                raise ValueError(f"page summary {field} must be a bounded non-negative integer")
        if self.matched_count > self.total_count:
            raise ValueError("page summary matched_count exceeds total_count")
        if self.offset > self.matched_count or self.returned_count > self.matched_count - self.offset:
            raise ValueError("page summary offset or returned_count exceeds matched_count")

    @property
    def remaining_count(self) -> int:
        """Return matched entries not yet emitted after this page."""

        return self.matched_count - self.offset - self.returned_count

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> PageSummary:
        """Parse one exact section summary."""

        parsed = _exact_mapping(
            value,
            field="page summary",
            expected={"total_count", "matched_count", "offset", "returned_count", "remaining_count"},
        )
        summary = cls(
            total_count=parsed["total_count"],  # type: ignore[arg-type]
            matched_count=parsed["matched_count"],  # type: ignore[arg-type]
            offset=parsed["offset"],  # type: ignore[arg-type]
            returned_count=parsed["returned_count"],  # type: ignore[arg-type]
        )
        if type(parsed["remaining_count"]) is not int or parsed["remaining_count"] != summary.remaining_count:
            raise ValueError("page summary remaining_count is inconsistent")
        return summary

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact summary object."""

        return {
            "total_count": self.total_count,
            "matched_count": self.matched_count,
            "offset": self.offset,
            "returned_count": self.returned_count,
            "remaining_count": self.remaining_count,
        }


@dataclass(frozen=True)
class CatalogFilter:
    """Case-sensitive prefix and exact view-type filters for catalog entries."""

    name_prefix: str | None = None
    view_type_name: str | None = None

    def __post_init__(self) -> None:
        """Validate bounded optional filter text."""

        object.__setattr__(
            self, "name_prefix", _optional_filter_text(self.name_prefix, field="catalog filter name_prefix")
        )
        object.__setattr__(
            self,
            "view_type_name",
            _optional_filter_text(self.view_type_name, field="catalog filter view_type_name"),
        )

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CatalogFilter:
        """Parse an exact catalog filter object."""

        parsed = _exact_mapping(value, field="catalog filter", expected={"name_prefix", "view_type_name"})
        return cls(
            name_prefix=parsed["name_prefix"],  # type: ignore[arg-type]
            view_type_name=parsed["view_type_name"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact catalog filter object."""

        return {"name_prefix": self.name_prefix, "view_type_name": self.view_type_name}


@dataclass(frozen=True)
class SchematicFilter:
    """Case-sensitive relational prefixes for schematic sections."""

    instance_prefix: str | None = None
    net_prefix: str | None = None
    pin_id_prefix: str | None = None
    parameter_name_prefix: str | None = None

    def __post_init__(self) -> None:
        """Validate all bounded optional prefixes."""

        for field in ("instance_prefix", "net_prefix", "pin_id_prefix", "parameter_name_prefix"):
            object.__setattr__(
                self, field, _optional_filter_text(getattr(self, field), field=f"schematic filter {field}")
            )

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> SchematicFilter:
        """Parse an exact schematic filter object."""

        parsed = _exact_mapping(
            value,
            field="schematic filter",
            expected={"instance_prefix", "net_prefix", "pin_id_prefix", "parameter_name_prefix"},
        )
        return cls(
            instance_prefix=parsed["instance_prefix"],  # type: ignore[arg-type]
            net_prefix=parsed["net_prefix"],  # type: ignore[arg-type]
            pin_id_prefix=parsed["pin_id_prefix"],  # type: ignore[arg-type]
            parameter_name_prefix=parsed["parameter_name_prefix"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact schematic filter object."""

        return {
            "instance_prefix": self.instance_prefix,
            "net_prefix": self.net_prefix,
            "pin_id_prefix": self.pin_id_prefix,
            "parameter_name_prefix": self.parameter_name_prefix,
        }


@dataclass(frozen=True)
class CatalogPageRequest:
    """One bounded deterministic catalog page request."""

    filter: CatalogFilter = CatalogFilter()
    max_items: int = 100
    cursor: str | None = None

    def __post_init__(self) -> None:
        """Validate exact filter, page size, and opaque cursor bounds."""

        if not isinstance(self.filter, CatalogFilter):
            raise TypeError("catalog page filter must be a CatalogFilter")
        object.__setattr__(
            self,
            "max_items",
            _page_size(self.max_items, field="catalog max_items", maximum=MAX_CATALOG_ITEMS),
        )
        object.__setattr__(self, "cursor", _cursor_text(self.cursor))

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CatalogPageRequest:
        """Parse one exact catalog page request."""

        parsed = _exact_mapping(value, field="catalog page request", expected={"filter", "max_items", "cursor"})
        filter_value = parsed["filter"]
        if not isinstance(filter_value, Mapping):
            raise ValueError("catalog page request filter must be an object")
        return cls(
            filter=CatalogFilter.from_dict(filter_value),
            max_items=parsed["max_items"],  # type: ignore[arg-type]
            cursor=parsed["cursor"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact request object."""

        return {"filter": self.filter.to_dict(), "max_items": self.max_items, "cursor": self.cursor}


@dataclass(frozen=True)
class SchematicPageRequest:
    """One bounded deterministic schematic page request."""

    filter: SchematicFilter = SchematicFilter()
    max_items_per_section: int = 100
    cursor: str | None = None

    def __post_init__(self) -> None:
        """Validate exact filter, section page size, and opaque cursor bounds."""

        if not isinstance(self.filter, SchematicFilter):
            raise TypeError("schematic page filter must be a SchematicFilter")
        object.__setattr__(
            self,
            "max_items_per_section",
            _page_size(
                self.max_items_per_section,
                field="schematic max_items_per_section",
                maximum=MAX_SCHEMATIC_ITEMS,
            ),
        )
        object.__setattr__(self, "cursor", _cursor_text(self.cursor))

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> SchematicPageRequest:
        """Parse one exact schematic page request."""

        parsed = _exact_mapping(
            value,
            field="schematic page request",
            expected={"filter", "max_items_per_section", "cursor"},
        )
        filter_value = parsed["filter"]
        if not isinstance(filter_value, Mapping):
            raise ValueError("schematic page request filter must be an object")
        return cls(
            filter=SchematicFilter.from_dict(filter_value),
            max_items_per_section=parsed["max_items_per_section"],  # type: ignore[arg-type]
            cursor=parsed["cursor"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact request object."""

        return {
            "filter": self.filter.to_dict(),
            "max_items_per_section": self.max_items_per_section,
            "cursor": self.cursor,
        }


def _validate_page_tail(
    *, next_cursor: str | None, byte_limit_reached: object, summaries: tuple[PageSummary, ...]
) -> None:
    if type(byte_limit_reached) is not bool:
        raise TypeError("page byte_limit_reached must be a boolean")
    remaining = any(summary.remaining_count > 0 for summary in summaries)
    if (next_cursor is not None) != remaining:
        raise ValueError("page cursor presence must match remaining items")
    if byte_limit_reached and not remaining:
        raise ValueError("byte-limited page must have remaining items")


@dataclass(frozen=True)
class CatalogPage:
    """One transport-safe catalog page with exact count summary."""

    level: CatalogLevel
    workspace: WorkspaceSnapshot
    scope: CatalogReference
    filter: CatalogFilter
    max_items: int
    summary: PageSummary
    items: tuple[CatalogEntry, ...]
    next_cursor: str | None
    byte_limit_reached: bool

    def __post_init__(self) -> None:
        """Validate scope, items, counts, cursor, and truncation semantics."""

        if not isinstance(self.filter, CatalogFilter):
            raise TypeError("catalog page filter must be a CatalogFilter")
        object.__setattr__(
            self,
            "max_items",
            _page_size(self.max_items, field="catalog page max_items", maximum=MAX_CATALOG_ITEMS),
        )
        if not isinstance(self.summary, PageSummary):
            raise TypeError("catalog page summary must be a PageSummary")
        CatalogListing(self.level, self.workspace, self.scope, self.items)
        if len(self.items) != self.summary.returned_count or len(self.items) > self.max_items:
            raise ValueError("catalog page items do not match the page summary or limit")
        object.__setattr__(self, "next_cursor", _cursor_text(self.next_cursor))
        _validate_page_tail(
            next_cursor=self.next_cursor,
            byte_limit_reached=self.byte_limit_reached,
            summaries=(self.summary,),
        )

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CatalogPage:
        """Parse one exact versioned catalog page."""

        parsed = _exact_mapping(
            value,
            field="catalog page",
            expected={
                "schema",
                "level",
                "workspace",
                "scope",
                "filter",
                "max_items",
                "summary",
                "items",
                "next_cursor",
                "byte_limit_reached",
            },
        )
        if parsed["schema"] != CATALOG_PAGE_SCHEMA:
            raise ValueError("catalog page schema is unsupported")
        try:
            level = CatalogLevel(parsed["level"])  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValueError("catalog page level is unsupported") from None
        workspace = parsed["workspace"]
        scope = parsed["scope"]
        filter_value = parsed["filter"]
        summary = parsed["summary"]
        items = parsed["items"]
        if not all(isinstance(item, Mapping) for item in (workspace, scope, filter_value, summary)):
            raise ValueError("catalog page nested models must be objects")
        if not isinstance(items, list) or any(not isinstance(item, Mapping) for item in items):
            raise ValueError("catalog page items must be an object list")
        return cls(
            level=level,
            workspace=WorkspaceSnapshot.from_dict(cast(Mapping[str, object], workspace)),
            scope=CatalogReference.from_dict(cast(Mapping[str, object], scope)),
            filter=CatalogFilter.from_dict(cast(Mapping[str, object], filter_value)),
            max_items=parsed["max_items"],  # type: ignore[arg-type]
            summary=PageSummary.from_dict(cast(Mapping[str, object], summary)),
            items=tuple(CatalogEntry.from_dict(item) for item in items),
            next_cursor=parsed["next_cursor"],  # type: ignore[arg-type]
            byte_limit_reached=parsed["byte_limit_reached"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact catalog page object."""

        return {
            "schema": CATALOG_PAGE_SCHEMA,
            "level": self.level.value,
            "workspace": self.workspace.to_dict(),
            "scope": self.scope.to_dict(),
            "filter": self.filter.to_dict(),
            "max_items": self.max_items,
            "summary": self.summary.to_dict(),
            "items": [item.to_dict() for item in self.items],
            "next_cursor": self.next_cursor,
            "byte_limit_reached": self.byte_limit_reached,
        }


@dataclass(frozen=True)
class SchematicPage:
    """One transport-safe multi-section schematic page and count summary."""

    target: CatalogReference
    include_parameter_values: bool
    filter: SchematicFilter
    max_items_per_section: int
    summaries: Mapping[str, PageSummary]
    instances: tuple[InstanceSnapshot, ...]
    nets: tuple[NetSnapshot, ...]
    pins: tuple[InstancePinSnapshot, ...]
    parameters: tuple[ParameterSnapshot, ...]
    next_cursor: str | None
    byte_limit_reached: bool

    def __post_init__(self) -> None:
        """Validate exact sections without requiring omitted cross-page parents."""

        if not isinstance(self.target, CatalogReference) or self.target.level is not CatalogLevel.VIEW:
            raise ValueError("schematic page target must be an exact view reference")
        if type(self.include_parameter_values) is not bool:
            raise TypeError("schematic page include_parameter_values must be a boolean")
        if not isinstance(self.filter, SchematicFilter):
            raise TypeError("schematic page filter must be a SchematicFilter")
        object.__setattr__(
            self,
            "max_items_per_section",
            _page_size(
                self.max_items_per_section,
                field="schematic page max_items_per_section",
                maximum=MAX_SCHEMATIC_ITEMS,
            ),
        )
        if not isinstance(self.summaries, Mapping) or set(self.summaries) != _SCHEMATIC_OFFSET_KEYS:
            raise ValueError("schematic page summary fields do not match the schema")
        summaries = {name: self.summaries[name] for name in sorted(_SCHEMATIC_OFFSET_KEYS)}
        if any(not isinstance(summary, PageSummary) for summary in summaries.values()):
            raise TypeError("schematic page summaries must contain PageSummary values")
        object.__setattr__(self, "summaries", MappingProxyType(summaries))
        self._require_section(self.instances, InstanceSnapshot, "instances")
        self._require_section(self.nets, NetSnapshot, "nets")
        self._require_section(self.pins, InstancePinSnapshot, "pins")
        self._require_section(self.parameters, ParameterSnapshot, "parameters")
        self._require_keys(tuple(item.name for item in self.instances), "instances")
        self._require_keys(tuple(item.name for item in self.nets), "nets")
        self._require_keys(tuple(f"{item.instance}\0{item.pin_id}" for item in self.pins), "pins")
        self._require_keys(
            tuple(f"{item.owner_kind.value}\0{item.owner}\0{item.name}" for item in self.parameters),
            "parameters",
        )
        sections = {
            "instances": self.instances,
            "nets": self.nets,
            "pins": self.pins,
            "parameters": self.parameters,
        }
        if any(
            len(sections[name]) != summaries[name].returned_count or len(sections[name]) > self.max_items_per_section
            for name in _SCHEMATIC_OFFSET_KEYS
        ):
            raise ValueError("schematic page sections do not match summaries or limits")
        if any(instance.definition.workspace_path != self.target.workspace_path for instance in self.instances):
            raise ValueError("schematic page instance workspace does not match target")
        if self.include_parameter_values:
            if any(parameter.value is None for parameter in self.parameters):
                raise ValueError("schematic page included parameter values must not be null")
        elif any(parameter.value is not None for parameter in self.parameters):
            raise ValueError("schematic page excluded parameter values must be null")
        object.__setattr__(self, "next_cursor", _cursor_text(self.next_cursor))
        _validate_page_tail(
            next_cursor=self.next_cursor,
            byte_limit_reached=self.byte_limit_reached,
            summaries=tuple(summaries.values()),
        )

    @staticmethod
    def _require_section(values: object, item_type: type[object], field: str) -> None:
        if not isinstance(values, tuple) or any(not isinstance(item, item_type) for item in values):
            raise TypeError(f"schematic page {field} must contain the expected model")

    @staticmethod
    def _require_keys(keys: tuple[str, ...], field: str) -> None:
        if keys != tuple(sorted(keys)) or len(set(keys)) != len(keys):
            raise ValueError(f"schematic page {field} must be sorted and unique")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> SchematicPage:
        """Parse one exact versioned schematic page."""

        parsed = _exact_mapping(
            value,
            field="schematic page",
            expected={
                "schema",
                "target",
                "include_parameter_values",
                "filter",
                "max_items_per_section",
                "summary",
                "instances",
                "nets",
                "pins",
                "parameters",
                "next_cursor",
                "byte_limit_reached",
            },
        )
        if parsed["schema"] != SCHEMATIC_PAGE_SCHEMA:
            raise ValueError("schematic page schema is unsupported")
        target = parsed["target"]
        filter_value = parsed["filter"]
        summary_value = parsed["summary"]
        if (
            not isinstance(target, Mapping)
            or not isinstance(filter_value, Mapping)
            or not isinstance(summary_value, Mapping)
        ):
            raise ValueError("schematic page target, filter, and summary must be objects")
        if set(summary_value) != _SCHEMATIC_OFFSET_KEYS or any(
            not isinstance(item, Mapping) for item in summary_value.values()
        ):
            raise ValueError("schematic page summary fields do not match the schema")

        def model_list(field: str) -> list[Mapping[str, object]]:
            items = parsed[field]
            if not isinstance(items, list) or any(not isinstance(item, Mapping) for item in items):
                raise ValueError(f"schematic page {field} must be an object list")
            return cast(list[Mapping[str, object]], items)

        return cls(
            target=CatalogReference.from_dict(target),
            include_parameter_values=parsed["include_parameter_values"],  # type: ignore[arg-type]
            filter=SchematicFilter.from_dict(filter_value),
            max_items_per_section=parsed["max_items_per_section"],  # type: ignore[arg-type]
            summaries={
                name: PageSummary.from_dict(cast(Mapping[str, object], summary_value[name])) for name in summary_value
            },
            instances=tuple(InstanceSnapshot.from_dict(item) for item in model_list("instances")),
            nets=tuple(NetSnapshot.from_dict(item) for item in model_list("nets")),
            pins=tuple(InstancePinSnapshot.from_dict(item) for item in model_list("pins")),
            parameters=tuple(ParameterSnapshot.from_dict(item) for item in model_list("parameters")),
            next_cursor=parsed["next_cursor"],  # type: ignore[arg-type]
            byte_limit_reached=parsed["byte_limit_reached"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact schematic page object."""

        return {
            "schema": SCHEMATIC_PAGE_SCHEMA,
            "target": self.target.to_dict(),
            "include_parameter_values": self.include_parameter_values,
            "filter": self.filter.to_dict(),
            "max_items_per_section": self.max_items_per_section,
            "summary": {name: self.summaries[name].to_dict() for name in sorted(_SCHEMATIC_OFFSET_KEYS)},
            "instances": [item.to_dict() for item in self.instances],
            "nets": [item.to_dict() for item in self.nets],
            "pins": [item.to_dict() for item in self.pins],
            "parameters": [item.to_dict() for item in self.parameters],
            "next_cursor": self.next_cursor,
            "byte_limit_reached": self.byte_limit_reached,
        }


def _catalog_item_name(entry: CatalogEntry) -> str:
    reference = entry.reference
    if reference.view is not None:
        return reference.view
    if reference.cell is not None:
        return reference.cell
    if reference.library is not None:
        return reference.library
    raise RuntimeError("catalog entry lost its item identity")


def _matches(value: str | None, prefix: str | None) -> bool:
    return prefix is None or (value is not None and value.startswith(prefix))


def _query_digest(kind: str, filter_value: Mapping[str, JSONValue], maximum: int) -> str:
    return _sha256({"kind": kind, "filter": dict(filter_value), "maximum": maximum})


def _cursor_core(kind: str, source_digest: str, query_digest: str, offsets: Mapping[str, int]) -> dict[str, JSONValue]:
    return {
        "schema": PAGE_CURSOR_SCHEMA,
        "kind": kind,
        "source_sha256": source_digest,
        "query_sha256": query_digest,
        "offsets": dict(offsets),
    }


def _encode_cursor(kind: str, source_digest: str, query_digest: str, offsets: Mapping[str, int]) -> str:
    encoded = base64.urlsafe_b64encode(_canonical_bytes(_cursor_core(kind, source_digest, query_digest, offsets)))
    return encoded.rstrip(b"=").decode("ascii")


def _decode_cursor(
    value: str | None,
    *,
    kind: str,
    expected_offsets: frozenset[str],
    source_digest: str,
    query_digest: str,
) -> dict[str, int]:
    if value is None:
        return dict.fromkeys(expected_offsets, 0)
    try:
        padding = "=" * (-len(value) % 4)
        raw = base64.b64decode((value + padding).encode("ascii"), altchars=b"-_", validate=True)

        def pairs_hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
            result: dict[str, object] = {}
            for key, child in pairs:
                if key in result:
                    raise ValueError("duplicate cursor field")
                result[key] = child
            return result

        decoded = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=pairs_hook,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("non-finite cursor value")),
        )
        parsed = _exact_mapping(
            decoded,
            field="cursor",
            expected={"schema", "kind", "source_sha256", "query_sha256", "offsets"},
        )
        offsets = _exact_mapping(parsed["offsets"], field="cursor offsets", expected=expected_offsets)
        if parsed["schema"] != PAGE_CURSOR_SCHEMA or parsed["kind"] != kind:
            raise ValueError("wrong cursor identity")
        for digest_field in ("source_sha256", "query_sha256"):
            digest = parsed[digest_field]
            if (
                not isinstance(digest, str)
                or len(digest) != _HEX_DIGEST_LENGTH
                or any(character not in "0123456789abcdef" for character in digest)
            ):
                raise ValueError("invalid cursor digest")
        if any(type(offset) is not int or not 0 <= offset <= _MAX_PAGE_SOURCE_ITEMS for offset in offsets.values()):
            raise ValueError("invalid cursor offset")
    except (UnicodeError, ValueError, TypeError, binascii.Error) as exc:
        raise PaginationError(PaginationErrorCode.INVALID_CURSOR, "The pagination cursor is invalid.") from exc
    if parsed["source_sha256"] != source_digest:
        raise PaginationError(
            PaginationErrorCode.CURSOR_SOURCE_CHANGED,
            "The source snapshot changed after the pagination cursor was issued.",
        )
    if parsed["query_sha256"] != query_digest:
        raise PaginationError(
            PaginationErrorCode.CURSOR_QUERY_CHANGED,
            "The pagination filter or page size changed after the cursor was issued.",
        )
    return {name: cast(int, offsets[name]) for name in expected_offsets}


def _page_fits(value: CatalogPage | SchematicPage) -> bool:
    return len(_canonical_bytes(value.to_dict())) <= MAX_PAGE_BYTES


def paginate_catalog(listing: CatalogListing, request: CatalogPageRequest) -> CatalogPage:
    """Filter and page one complete bounded catalog listing."""

    if not isinstance(listing, CatalogListing) or not isinstance(request, CatalogPageRequest):
        raise TypeError("catalog pagination requires CatalogListing and CatalogPageRequest values")
    if request.filter.view_type_name is not None and listing.level is not CatalogLevel.VIEWS:
        raise ValueError("view_type_name filtering requires a views listing")
    matched = tuple(
        item
        for item in listing.items
        if _matches(_catalog_item_name(item), request.filter.name_prefix)
        and (request.filter.view_type_name is None or item.view_type_name == request.filter.view_type_name)
    )
    source_digest = _sha256(listing.to_dict())
    query_digest = _query_digest("catalog", request.filter.to_dict(), request.max_items)
    offset = _decode_cursor(
        request.cursor,
        kind="catalog",
        expected_offsets=_CATALOG_OFFSET_KEYS,
        source_digest=source_digest,
        query_digest=query_digest,
    )["items"]
    if offset > len(matched):
        raise PaginationError(PaginationErrorCode.INVALID_CURSOR, "The pagination cursor offset is invalid.")
    maximum = min(request.max_items, len(matched) - offset)

    def build(count: int) -> CatalogPage:
        items = matched[offset : offset + count]
        remaining = len(matched) - offset - count
        next_cursor = (
            _encode_cursor("catalog", source_digest, query_digest, {"items": offset + count}) if remaining else None
        )
        return CatalogPage(
            level=listing.level,
            workspace=listing.workspace,
            scope=listing.scope,
            filter=request.filter,
            max_items=request.max_items,
            summary=PageSummary(len(listing.items), len(matched), offset, count),
            items=items,
            next_cursor=next_cursor,
            byte_limit_reached=count < maximum,
        )

    low = 0
    high = maximum
    while low < high:
        middle = (low + high + 1) // 2
        if _page_fits(build(middle)):
            low = middle
        else:
            high = middle - 1
    if maximum and low == 0:
        raise PaginationError(PaginationErrorCode.ITEM_TOO_LARGE, "One catalog item cannot fit in a bounded page.")
    page = build(low)
    if not _page_fits(page):
        raise PaginationError(PaginationErrorCode.ITEM_TOO_LARGE, "Catalog page metadata cannot fit the byte limit.")
    return page


def paginate_schematic(snapshot: SchematicSnapshot, request: SchematicPageRequest) -> SchematicPage:
    """Filter and page every stable schematic section using one bound cursor."""

    if not isinstance(snapshot, SchematicSnapshot) or not isinstance(request, SchematicPageRequest):
        raise TypeError("schematic pagination requires SchematicSnapshot and SchematicPageRequest values")
    filtered: dict[str, tuple[object, ...]] = {
        "instances": tuple(item for item in snapshot.instances if _matches(item.name, request.filter.instance_prefix)),
        "nets": tuple(item for item in snapshot.nets if _matches(item.name, request.filter.net_prefix)),
        "pins": tuple(
            item
            for item in snapshot.pins
            if _matches(item.instance, request.filter.instance_prefix)
            and _matches(item.pin_id, request.filter.pin_id_prefix)
            and _matches(item.net, request.filter.net_prefix)
        ),
        "parameters": tuple(
            item
            for item in snapshot.parameters
            if _matches(item.owner, request.filter.instance_prefix)
            and _matches(item.name, request.filter.parameter_name_prefix)
        ),
    }
    totals = {
        "instances": len(snapshot.instances),
        "nets": len(snapshot.nets),
        "pins": len(snapshot.pins),
        "parameters": len(snapshot.parameters),
    }
    source_digest = _sha256(snapshot.to_dict())
    query_digest = _query_digest("schematic", request.filter.to_dict(), request.max_items_per_section)
    offsets = _decode_cursor(
        request.cursor,
        kind="schematic",
        expected_offsets=_SCHEMATIC_OFFSET_KEYS,
        source_digest=source_digest,
        query_digest=query_digest,
    )
    if any(offsets[name] > len(filtered[name]) for name in _SCHEMATIC_OFFSET_KEYS):
        raise PaginationError(PaginationErrorCode.INVALID_CURSOR, "The pagination cursor offset is invalid.")
    maximum = max(
        (min(request.max_items_per_section, len(filtered[name]) - offsets[name]) for name in _SCHEMATIC_OFFSET_KEYS),
        default=0,
    )

    def build(cap: int) -> SchematicPage:
        sections = {
            name: filtered[name][offsets[name] : offsets[name] + min(cap, request.max_items_per_section)]
            for name in _SCHEMATIC_OFFSET_KEYS
        }
        next_offsets = {name: offsets[name] + len(sections[name]) for name in _SCHEMATIC_OFFSET_KEYS}
        remaining = any(next_offsets[name] < len(filtered[name]) for name in _SCHEMATIC_OFFSET_KEYS)
        next_cursor = _encode_cursor("schematic", source_digest, query_digest, next_offsets) if remaining else None
        summaries = {
            name: PageSummary(totals[name], len(filtered[name]), offsets[name], len(sections[name]))
            for name in _SCHEMATIC_OFFSET_KEYS
        }
        return SchematicPage(
            target=snapshot.target,
            include_parameter_values=snapshot.include_parameter_values,
            filter=request.filter,
            max_items_per_section=request.max_items_per_section,
            summaries=summaries,
            instances=cast(tuple[InstanceSnapshot, ...], sections["instances"]),
            nets=cast(tuple[NetSnapshot, ...], sections["nets"]),
            pins=cast(tuple[InstancePinSnapshot, ...], sections["pins"]),
            parameters=cast(tuple[ParameterSnapshot, ...], sections["parameters"]),
            next_cursor=next_cursor,
            byte_limit_reached=cap < maximum,
        )

    low = 0
    high = maximum
    while low < high:
        middle = (low + high + 1) // 2
        if _page_fits(build(middle)):
            low = middle
        else:
            high = middle - 1
    if maximum and low == 0:
        raise PaginationError(
            PaginationErrorCode.ITEM_TOO_LARGE, "One item per non-empty section cannot fit in a bounded page."
        )
    page = build(low)
    if not _page_fits(page):
        raise PaginationError(PaginationErrorCode.ITEM_TOO_LARGE, "Schematic page metadata cannot fit the byte limit.")
    return page


__all__ = [
    "CATALOG_PAGE_SCHEMA",
    "MAX_CURSOR_CODEPOINTS",
    "MAX_FILTER_CODEPOINTS",
    "MAX_PAGE_BYTES",
    "PAGE_CURSOR_SCHEMA",
    "SCHEMATIC_PAGE_SCHEMA",
    "CatalogFilter",
    "CatalogPage",
    "CatalogPageRequest",
    "PageSummary",
    "PaginationError",
    "PaginationErrorCode",
    "SchematicFilter",
    "SchematicPage",
    "SchematicPageRequest",
    "paginate_catalog",
    "paginate_schematic",
]
