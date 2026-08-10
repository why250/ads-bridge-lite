"""Unit tests for deterministic filtering, cursor paging, and byte limits."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import (  # noqa: E402
    CatalogEntry,
    CatalogLevel,
    CatalogListing,
    CatalogReference,
)
from ads_bridge.paging import (  # noqa: E402
    CATALOG_PAGE_SCHEMA,
    MAX_PAGE_BYTES,
    SCHEMATIC_PAGE_SCHEMA,
    CatalogFilter,
    CatalogPage,
    CatalogPageRequest,
    PageSummary,
    PaginationError,
    PaginationErrorCode,
    SchematicFilter,
    SchematicPage,
    SchematicPageRequest,
    paginate_catalog,
    paginate_schematic,
)
from ads_bridge.schematic import (  # noqa: E402
    InstancePinSnapshot,
    InstanceSnapshot,
    NetSnapshot,
    ParameterOwnerKind,
    ParameterSnapshot,
    SchematicSnapshot,
)
from ads_bridge.snapshots import WorkspaceSnapshot  # noqa: E402

WORKSPACE_PATH = "/home/userone/Desktop/MyWorkspace_wrk"
WORKSPACE = WorkspaceSnapshot("MyWorkspace_wrk", WORKSPACE_PATH)
TARGET = CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic")


def _cell_listing(names: tuple[str, ...]) -> CatalogListing:
    scope = CatalogReference(WORKSPACE_PATH, "Lib")
    return CatalogListing(
        CatalogLevel.CELLS,
        WORKSPACE,
        scope,
        tuple(CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib", name)) for name in names),
    )


def _view_listing() -> CatalogListing:
    scope = CatalogReference(WORKSPACE_PATH, "Lib", "Top")
    return CatalogListing(
        CatalogLevel.VIEWS,
        WORKSPACE,
        scope,
        (
            CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib", "Top", "layout"), "layout"),
            CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic"), "schematic"),
            CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib", "Top", "symbol"), "symbol"),
        ),
    )


def _schematic(count: int, *, parameter_value: str = "1 V") -> SchematicSnapshot:
    instances = tuple(
        InstanceSnapshot(
            f"X{index:03d}",
            CatalogReference(WORKSPACE_PATH, "Lib", "Sub", "schematic"),
            parameter_count=1,
            instance_pin_count=1,
        )
        for index in range(count)
    )
    nets = tuple(NetSnapshot(f"N{index:03d}", instance_pin_count=1) for index in range(count))
    pins = tuple(InstancePinSnapshot(f"X{index:03d}", "1", "p", 1, f"N{index:03d}") for index in range(count))
    parameters = tuple(
        ParameterSnapshot(ParameterOwnerKind.INSTANCE, f"X{index:03d}", "P", parameter_value) for index in range(count)
    )
    return SchematicSnapshot(TARGET, True, instances, nets, pins, parameters)


def _encoded_size(value: CatalogPage | SchematicPage) -> int:
    return len(json.dumps(value.to_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8"))


class PagingModelTests(unittest.TestCase):
    """Verify exact request, filter, summary, and result schemas."""

    def test_requests_filters_and_summaries_round_trip_exactly(self) -> None:
        catalog = CatalogPageRequest(CatalogFilter("A", None), max_items=25)
        schematic = SchematicPageRequest(SchematicFilter("X", "N", "1", "P"), max_items_per_section=50)

        self.assertEqual(CatalogPageRequest.from_dict(catalog.to_dict()), catalog)
        self.assertEqual(SchematicPageRequest.from_dict(schematic.to_dict()), schematic)
        self.assertEqual(CatalogFilter.from_dict(catalog.filter.to_dict()), catalog.filter)
        self.assertEqual(SchematicFilter.from_dict(schematic.filter.to_dict()), schematic.filter)
        summary = PageSummary(10, 7, 2, 3)
        self.assertEqual(PageSummary.from_dict(summary.to_dict()), summary)
        self.assertEqual(summary.remaining_count, 2)

        invalid = summary.to_dict()
        invalid["remaining_count"] = 99
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            PageSummary.from_dict(invalid)
        with self.assertRaisesRegex(ValueError, "fields"):
            CatalogFilter.from_dict({"name_prefix": None})
        with self.assertRaises(ValueError):
            SchematicPageRequest(max_items_per_section=0)
        with self.assertRaises(ValueError):
            CatalogPageRequest(cursor="not+urlsafe")


class CatalogPaginationTests(unittest.TestCase):
    """Verify catalog filtering, stable cursors, summaries, and byte limits."""

    def test_prefix_filter_pages_and_round_trip_are_stable(self) -> None:
        listing = _cell_listing(("A0", "A1", "B0"))
        request = CatalogPageRequest(CatalogFilter(name_prefix="A"), max_items=1)

        first = paginate_catalog(listing, request)

        self.assertEqual(first.to_dict()["schema"], CATALOG_PAGE_SCHEMA)
        self.assertEqual([item.reference.cell for item in first.items], ["A0"])
        self.assertEqual(first.summary, PageSummary(3, 2, 0, 1))
        self.assertIsNotNone(first.next_cursor)
        self.assertEqual(CatalogPage.from_dict(first.to_dict()), first)

        second = paginate_catalog(
            listing,
            CatalogPageRequest(request.filter, request.max_items, first.next_cursor),
        )
        self.assertEqual([item.reference.cell for item in second.items], ["A1"])
        self.assertEqual(second.summary, PageSummary(3, 2, 1, 1))
        self.assertIsNone(second.next_cursor)
        self.assertEqual(paginate_catalog(listing, request), first)

    def test_cursor_rejects_source_query_and_encoding_changes(self) -> None:
        listing = _cell_listing(("A0", "A1", "B0"))
        first = paginate_catalog(listing, CatalogPageRequest(max_items=1))
        assert first.next_cursor is not None

        with self.assertRaises(PaginationError) as source:
            paginate_catalog(
                _cell_listing(("A0", "A1", "B0", "C0")),
                CatalogPageRequest(max_items=1, cursor=first.next_cursor),
            )
        self.assertEqual(source.exception.code, PaginationErrorCode.CURSOR_SOURCE_CHANGED)

        with self.assertRaises(PaginationError) as query:
            paginate_catalog(
                listing,
                CatalogPageRequest(CatalogFilter(name_prefix="A"), max_items=1, cursor=first.next_cursor),
            )
        self.assertEqual(query.exception.code, PaginationErrorCode.CURSOR_QUERY_CHANGED)

        with self.assertRaises(PaginationError) as invalid:
            paginate_catalog(listing, CatalogPageRequest(max_items=1, cursor="abc"))
        self.assertEqual(invalid.exception.code, PaginationErrorCode.INVALID_CURSOR)

    def test_exact_view_type_filter_and_page_byte_limit(self) -> None:
        filtered = paginate_catalog(
            _view_listing(),
            CatalogPageRequest(CatalogFilter(view_type_name="schematic"), max_items=10),
        )
        self.assertEqual([item.reference.view for item in filtered.items], ["schematic"])
        with self.assertRaisesRegex(ValueError, "views listing"):
            paginate_catalog(
                _cell_listing(("A",)),
                CatalogPageRequest(CatalogFilter(view_type_name="schematic")),
            )

        names = tuple(f"C{index:03d}-" + "x" * 500 for index in range(500))
        bounded = paginate_catalog(_cell_listing(names), CatalogPageRequest(max_items=500))
        self.assertTrue(bounded.byte_limit_reached)
        self.assertLess(len(bounded.items), 500)
        self.assertLessEqual(_encoded_size(bounded), MAX_PAGE_BYTES)
        self.assertIsNotNone(bounded.next_cursor)


class SchematicPaginationTests(unittest.TestCase):
    """Verify relational filters and bound multi-section cursors."""

    def test_all_sections_page_together_with_stable_summaries(self) -> None:
        snapshot = _schematic(3)
        request = SchematicPageRequest(max_items_per_section=1)

        first = paginate_schematic(snapshot, request)

        self.assertEqual(first.to_dict()["schema"], SCHEMATIC_PAGE_SCHEMA)
        self.assertEqual([item.name for item in first.instances], ["X000"])
        self.assertEqual([item.name for item in first.nets], ["N000"])
        self.assertEqual(first.summaries["parameters"], PageSummary(3, 3, 0, 1))
        self.assertEqual(SchematicPage.from_dict(first.to_dict()), first)
        with self.assertRaises(TypeError):
            first.summaries["instances"] = PageSummary(0, 0, 0, 0)  # type: ignore[index]
        assert first.next_cursor is not None

        second = paginate_schematic(
            snapshot,
            SchematicPageRequest(request.filter, request.max_items_per_section, first.next_cursor),
        )
        self.assertEqual([item.name for item in second.instances], ["X001"])
        self.assertEqual(second.summaries["instances"].offset, 1)
        self.assertEqual(paginate_schematic(snapshot, request), first)

    def test_relational_prefix_filters_are_case_sensitive(self) -> None:
        page = paginate_schematic(
            _schematic(3),
            SchematicPageRequest(
                SchematicFilter(
                    instance_prefix="X001",
                    net_prefix="N001",
                    pin_id_prefix="1",
                    parameter_name_prefix="P",
                ),
                max_items_per_section=10,
            ),
        )

        self.assertEqual([item.name for item in page.instances], ["X001"])
        self.assertEqual([item.name for item in page.nets], ["N001"])
        self.assertEqual([(item.instance, item.net) for item in page.pins], [("X001", "N001")])
        self.assertEqual([(item.owner, item.name) for item in page.parameters], [("X001", "P")])
        self.assertTrue(all(summary.matched_count == 1 for summary in page.summaries.values()))
        self.assertIsNone(page.next_cursor)

        empty = paginate_schematic(
            _schematic(3),
            SchematicPageRequest(SchematicFilter(instance_prefix="x")),
        )
        self.assertEqual(empty.summaries["instances"].matched_count, 0)
        self.assertEqual(empty.summaries["pins"].matched_count, 0)
        self.assertEqual(empty.summaries["parameters"].matched_count, 0)
        self.assertEqual(empty.summaries["nets"].matched_count, 3)

    def test_cursor_binding_and_page_byte_limit_fail_closed(self) -> None:
        snapshot = _schematic(3)
        first = paginate_schematic(snapshot, SchematicPageRequest(max_items_per_section=1))
        assert first.next_cursor is not None

        with self.assertRaises(PaginationError) as source:
            paginate_schematic(
                _schematic(4),
                SchematicPageRequest(max_items_per_section=1, cursor=first.next_cursor),
            )
        self.assertEqual(source.exception.code, PaginationErrorCode.CURSOR_SOURCE_CHANGED)
        with self.assertRaises(PaginationError) as query:
            paginate_schematic(
                snapshot,
                SchematicPageRequest(SchematicFilter(instance_prefix="X"), 1, first.next_cursor),
            )
        self.assertEqual(query.exception.code, PaginationErrorCode.CURSOR_QUERY_CHANGED)

        bounded = paginate_schematic(
            _schematic(100, parameter_value="v" * 4_096),
            SchematicPageRequest(max_items_per_section=100),
        )
        self.assertTrue(bounded.byte_limit_reached)
        self.assertLess(len(bounded.parameters), 100)
        self.assertLessEqual(_encoded_size(bounded), MAX_PAGE_BYTES)
        self.assertIsNotNone(bounded.next_cursor)


if __name__ == "__main__":
    unittest.main()
