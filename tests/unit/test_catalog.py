"""Unit tests for exact LCV references and bounded ADS catalog reads."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import (  # noqa: E402
    CATALOG_LISTING_SCHEMA,
    MAX_CATALOG_SCAN_ITEMS,
    AdsCatalogReader,
    CatalogEntry,
    CatalogLevel,
    CatalogListing,
    CatalogReader,
    CatalogReadError,
    CatalogReadErrorCode,
    CatalogReference,
)
from ads_bridge.snapshots import WorkspaceSnapshot  # noqa: E402

WORKSPACE_PATH = "/home/userone/Desktop/MyWorkspace_wrk"


class _Named(Protocol):
    name: str


class _NamedCollection:
    def __init__(self, values: Iterable[_Named]) -> None:
        self._values = list(values)

    def __iter__(self) -> Iterator[_Named]:
        return iter(self._values)

    def __getitem__(self, name: str) -> _Named:
        for value in self._values:
            if value.name == name:
                return value
        raise KeyError(name)


@dataclass
class _View:
    name: str
    view_type_name: str


@dataclass
class _Cell:
    name: str
    views: _NamedCollection


@dataclass
class _Library:
    name: str
    cells: _NamedCollection


@dataclass
class _Workspace:
    path: PurePosixPath
    libraries: _NamedCollection


class _DeModule:
    def __init__(self, workspace: _Workspace | None) -> None:
        self.workspace = workspace

    def workspace_is_open(self) -> bool:
        return self.workspace is not None

    def active_workspace(self) -> _Workspace:
        if self.workspace is None:
            raise RuntimeError("workspace is closed")
        return self.workspace


def _reader() -> AdsCatalogReader:
    top = _Cell(
        "Top",
        _NamedCollection([_View("symbol", "symbol"), _View("schematic", "schematic")]),
    )
    libraries = _NamedCollection(
        [
            _Library("zLib", _NamedCollection([])),
            _Library("Lib", _NamedCollection([_Cell("lower", _NamedCollection([])), top])),
        ]
    )
    return AdsCatalogReader(_DeModule(_Workspace(PurePosixPath(WORKSPACE_PATH), libraries)))


class CatalogReferenceTests(unittest.TestCase):
    """Verify strict hierarchical identity and exact codec behavior."""

    def test_view_reference_round_trip_and_lcv_are_exact(self) -> None:
        reference = CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic")

        self.assertEqual(reference.level, CatalogLevel.VIEW)
        self.assertEqual(reference.lcv_name, "Lib:Top:schematic")
        self.assertEqual(CatalogReference.from_dict(reference.to_dict()), reference)
        self.assertEqual(
            reference.to_dict(),
            {
                "workspace_path": WORKSPACE_PATH,
                "library": "Lib",
                "cell": "Top",
                "view": "schematic",
            },
        )

    def test_reference_hierarchy_paths_names_and_fields_are_strict(self) -> None:
        invalid_arguments = (
            {"workspace_path": "relative", "library": None, "cell": None, "view": None},
            {"workspace_path": WORKSPACE_PATH, "library": None, "cell": "Top", "view": None},
            {"workspace_path": WORKSPACE_PATH, "library": "Lib", "cell": None, "view": "schematic"},
            {"workspace_path": WORKSPACE_PATH, "library": "Bad:Lib", "cell": None, "view": None},
        )
        for arguments in invalid_arguments:
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                CatalogReference(**arguments)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "fields"):
            CatalogReference.from_dict({"workspace_path": WORKSPACE_PATH})

    def test_references_remain_case_sensitive(self) -> None:
        upper = CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic")
        lower = CatalogReference(WORKSPACE_PATH, "lib", "Top", "schematic")

        self.assertNotEqual(upper, lower)
        self.assertNotEqual(upper.lcv_name, lower.lcv_name)


class CatalogListingTests(unittest.TestCase):
    """Verify listing shape, ordering, scope, limits, and round trips."""

    @staticmethod
    def _listing() -> CatalogListing:
        workspace = WorkspaceSnapshot("MyWorkspace_wrk", WORKSPACE_PATH)
        scope = CatalogReference(WORKSPACE_PATH, "Lib", "Top")
        return CatalogListing(
            CatalogLevel.VIEWS,
            workspace,
            scope,
            (
                CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib", "Top", "layout"), "layout"),
                CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic"), "schematic"),
            ),
        )

    def test_listing_round_trip_matches_versioned_schema(self) -> None:
        listing = self._listing()
        encoded = listing.to_dict()

        self.assertEqual(encoded["schema"], CATALOG_LISTING_SCHEMA)
        self.assertEqual(encoded["count"], 2)
        self.assertEqual(CatalogListing.from_dict(encoded), listing)
        self.assertIsNot(listing.to_dict(), encoded)
        self.assertIsNot(listing.to_dict()["items"], encoded["items"])

    def test_listing_rejects_wrong_scope_children_order_duplicates_and_count(self) -> None:
        listing = self._listing()
        wrong_scope = CatalogReference("/other/workspace", "Lib", "Top")
        wrong_child = CatalogEntry(CatalogReference(WORKSPACE_PATH, "Other", "Top", "layout"), "layout")
        with self.assertRaisesRegex(ValueError, "workspace"):
            CatalogListing(listing.level, listing.workspace, wrong_scope, listing.items)
        with self.assertRaisesRegex(ValueError, "outside"):
            CatalogListing(listing.level, listing.workspace, listing.scope, (wrong_child,))
        with self.assertRaisesRegex(ValueError, "order"):
            CatalogListing(listing.level, listing.workspace, listing.scope, tuple(reversed(listing.items)))
        with self.assertRaisesRegex(ValueError, "unique"):
            CatalogListing(listing.level, listing.workspace, listing.scope, (listing.items[0], listing.items[0]))

        encoded = listing.to_dict()
        encoded["count"] = 1
        with self.assertRaisesRegex(ValueError, "count"):
            CatalogListing.from_dict(encoded)

    def test_view_type_is_present_only_for_view_entries(self) -> None:
        with self.assertRaisesRegex(ValueError, "requires"):
            CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic"))
        with self.assertRaisesRegex(ValueError, "only"):
            CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib"), "library")


class AdsCatalogReaderTests(unittest.TestCase):
    """Verify documented ADS collections are read exactly and boundedly."""

    def test_adapter_implements_protocol_and_lists_each_level_stably(self) -> None:
        reader = _reader()
        self.assertIsInstance(reader, CatalogReader)

        libraries = reader.list_libraries(CatalogReference(WORKSPACE_PATH))
        cells = reader.list_cells(CatalogReference(WORKSPACE_PATH, "Lib"))
        views = reader.list_views(CatalogReference(WORKSPACE_PATH, "Lib", "Top"))

        self.assertEqual([item.reference.library for item in libraries.items], ["Lib", "zLib"])
        self.assertEqual([item.reference.cell for item in cells.items], ["Top", "lower"])
        self.assertEqual([item.reference.view for item in views.items], ["schematic", "symbol"])
        self.assertEqual([item.view_type_name for item in views.items], ["schematic", "symbol"])
        self.assertEqual(views.workspace, WorkspaceSnapshot("MyWorkspace_wrk", WORKSPACE_PATH))

    def test_exact_lookup_is_case_sensitive_and_workspace_bound(self) -> None:
        reader = _reader()
        with self.assertRaises(CatalogReadError) as missing:
            reader.list_cells(CatalogReference(WORKSPACE_PATH, "lib"))
        self.assertEqual(missing.exception.code, CatalogReadErrorCode.TARGET_NOT_FOUND)

        with self.assertRaises(CatalogReadError) as changed:
            reader.list_libraries(CatalogReference("/home/userone/Desktop/Other_wrk"))
        self.assertEqual(changed.exception.code, CatalogReadErrorCode.WORKSPACE_CHANGED)

    def test_closed_workspace_invalid_ads_data_and_limits_fail_closed(self) -> None:
        with self.assertRaises(CatalogReadError) as closed:
            AdsCatalogReader(_DeModule(None)).list_libraries(CatalogReference(WORKSPACE_PATH))
        self.assertEqual(closed.exception.code, CatalogReadErrorCode.NO_ACTIVE_WORKSPACE)

        invalid_reader = AdsCatalogReader(object())
        with self.assertRaises(CatalogReadError) as invalid:
            invalid_reader.list_libraries(CatalogReference(WORKSPACE_PATH))
        self.assertEqual(invalid.exception.code, CatalogReadErrorCode.INVALID_ADS_DATA)

        pageable_libraries = [_Library(f"Page{index:03d}", _NamedCollection([])) for index in range(501)]
        pageable_workspace = _Workspace(PurePosixPath(WORKSPACE_PATH), _NamedCollection(pageable_libraries))
        self.assertEqual(
            len(AdsCatalogReader(_DeModule(pageable_workspace)).list_libraries(CatalogReference(WORKSPACE_PATH)).items),
            501,
        )

        many_libraries = [
            _Library(f"Lib{index:05d}", _NamedCollection([])) for index in range(MAX_CATALOG_SCAN_ITEMS + 1)
        ]
        workspace = _Workspace(PurePosixPath(WORKSPACE_PATH), _NamedCollection(many_libraries))
        with self.assertRaises(CatalogReadError) as oversized:
            AdsCatalogReader(_DeModule(workspace)).list_libraries(CatalogReference(WORKSPACE_PATH))
        self.assertEqual(oversized.exception.code, CatalogReadErrorCode.ITEM_LIMIT_EXCEEDED)

    def test_wrong_scope_level_is_rejected_before_ads_access(self) -> None:
        module = _DeModule(None)
        reader = AdsCatalogReader(module)

        with self.assertRaisesRegex(ValueError, "wrong hierarchy"):
            reader.list_libraries(CatalogReference(WORKSPACE_PATH, "Lib"))


if __name__ == "__main__":
    unittest.main()
