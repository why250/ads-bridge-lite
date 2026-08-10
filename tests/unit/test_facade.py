"""Unit tests for fixed M3 read handlers and the typed client facade."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path, PurePosixPath
from typing import Protocol

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.catalog import (  # noqa: E402
    CatalogEntry,
    CatalogLevel,
    CatalogListing,
    CatalogReference,
)
from ads_bridge.errors import BridgeError  # noqa: E402
from ads_bridge.facade import (  # noqa: E402
    AdsReadClient,
    AdsReadFacade,
    AdsSessionReader,
    ReadResponseError,
)
from ads_bridge.paging import (  # noqa: E402
    CatalogFilter,
    CatalogPageRequest,
    SchematicFilter,
    SchematicPageRequest,
    paginate_catalog,
    paginate_schematic,
)
from ads_bridge.protocol import encode_request  # noqa: E402
from ads_bridge.results import ExecutionResult, ExecutionState  # noqa: E402
from ads_bridge.schematic import SchematicSnapshot  # noqa: E402
from ads_bridge.snapshots import SessionSnapshot, WorkspaceSnapshot  # noqa: E402
from ads_bridge.targeting import TARGET_CANDIDATES_SCHEMA  # noqa: E402

WORKSPACE_PATH = "/home/userone/Desktop/MyWorkspace_wrk"
TARGET = CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic")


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


@dataclass
class _Master:
    library_name: str
    cell_name: str
    view_name: str


class _Instance:
    inst_name = "R1"
    master_lcv_name = _Master("ads_rflib", "R", "schematic")
    inst_pins: list[object] = []
    parameters: list[object] = []


class _Design:
    is_schematic = True
    lib_name = "Lib"
    cell_name = "Top"
    view_name = "schematic"
    instances = [_Instance()]
    nets: list[object] = []


@dataclass
class _Window:
    design: _Design
    window_type: int = 1


class _WindowType(IntEnum):
    MAIN_WINDOW = 0
    SCHEMATIC_WINDOW = 1


class _DeModule:
    def __init__(self) -> None:
        top = _Cell("Top", _NamedCollection([_View("schematic", "schematic")]))
        self.workspace = _Workspace(
            PurePosixPath(WORKSPACE_PATH),
            _NamedCollection([_Library("Lib", _NamedCollection([top]))]),
        )

    @staticmethod
    def is_pde_app() -> bool:
        return True

    @staticmethod
    def workspace_is_open() -> bool:
        return True

    def active_workspace(self) -> _Workspace:
        return self.workspace


class _AppModule:
    WindowType = _WindowType

    def __init__(self, current: _Window | None, windows: list[_Window]) -> None:
        self.current = current
        self.windows = windows

    def current_window(self) -> _Window | None:
        return self.current

    def find_windows_by_type(self, window_type: _WindowType) -> list[_Window]:
        return [window for window in self.windows if window.window_type == int(window_type)]


def _facade(*, current: _Window | None = None, windows: list[_Window] | None = None) -> AdsReadFacade:
    actual_windows = [] if windows is None else windows
    app = _AppModule(current, actual_windows)
    return AdsReadFacade(
        _DeModule(),
        app,
        design_from_window=lambda window: window.design,  # type: ignore[attr-defined]
    )


class _Caller:
    def __init__(self, data: Mapping[str, Mapping[str, JSONValue]]) -> None:
        self.data = data
        self.calls: list[tuple[str, Mapping[str, JSONValue] | None, int | None, str | None]] = []

    def call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        self.calls.append((operation, payload, deadline_ms, request_id))
        request, _frame = encode_request(
            operation,
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        return ExecutionResult.success(request, data=self.data[operation])


class SessionReaderTests(unittest.TestCase):
    """Verify documented session adaptation and stable identity."""

    def test_documented_pde_workspace_and_window_are_adapted(self) -> None:
        window = _Window(_Design())
        reader = AdsSessionReader(
            _DeModule(),
            _AppModule(window, [window]),
            design_from_window=lambda value: value.design,  # type: ignore[attr-defined]
        )

        snapshot = reader.read()

        self.assertEqual(snapshot.workspace, WorkspaceSnapshot("MyWorkspace_wrk", WORKSPACE_PATH))
        assert snapshot.current_window is not None
        self.assertEqual(snapshot.current_window.type_name, "SCHEMATIC_WINDOW")
        self.assertEqual(snapshot.current_window.lcv_name, "Lib:Top:schematic")


class ReadFacadeTests(unittest.TestCase):
    """Verify facade composition, immutable handlers, and stable failures."""

    def test_session_catalog_and_schematic_facade_are_deterministic(self) -> None:
        window = _Window(_Design())
        facade = _facade(current=window, windows=[window])

        session = facade.inspect_session()
        catalog = facade.list_catalog(
            CatalogReference(WORKSPACE_PATH, "Lib", "Top"),
            CatalogPageRequest(CatalogFilter(view_type_name="schematic")),
        )
        schematic = facade.inspect_schematic(
            None,
            include_parameter_values=False,
            page_request=SchematicPageRequest(SchematicFilter(instance_prefix="R")),
        )

        self.assertEqual(
            session.current_window.lcv_name if session.current_window else None,
            "Lib:Top:schematic",
        )
        self.assertEqual([item.reference.view for item in catalog.items], ["schematic"])
        self.assertEqual([item.name for item in schematic.instances], ["R1"])

    def test_handler_mapping_is_fixed_immutable_and_validates_identity(self) -> None:
        facade = _facade()

        self.assertEqual(
            tuple(facade.handlers),
            ("session.inspect", "catalog.list", "schematic.inspect_active", "schematic.inspect"),
        )
        with self.assertRaises(TypeError):
            facade.handlers["other"] = facade.handlers["session.inspect"]  # type: ignore[index]

        wrong_request, _frame = encode_request("session.inspect")
        error = facade.handlers["catalog.list"](wrong_request)
        self.assertEqual(error.code, "INVALID_REQUEST")  # type: ignore[union-attr]

    def test_ambiguous_target_returns_grouped_bounded_candidates(self) -> None:
        facade = _facade(windows=[_Window(_Design()), _Window(_Design())])
        request, _frame = encode_request(
            "schematic.inspect",
            payload={
                "target": None,
                "include_parameter_values": False,
                "filter": SchematicFilter().to_dict(),
                "max_items_per_section": 100,
                "cursor": None,
            },
        )

        error = facade.handlers["schematic.inspect"](request)

        self.assertEqual(error.code, "TARGET_AMBIGUOUS")  # type: ignore[union-attr]
        resolution = error.details["resolution"]  # type: ignore[union-attr]
        self.assertIsInstance(resolution, dict)
        assert isinstance(resolution, dict)
        self.assertEqual(resolution["schema"], TARGET_CANDIDATES_SCHEMA)
        candidates = resolution["candidates"]
        assert isinstance(candidates, list)
        candidate = candidates[0]
        assert isinstance(candidate, dict)
        self.assertEqual(candidate["window_count"], 2)


class ReadClientTests(unittest.TestCase):
    """Verify typed success parsing and fail-closed response validation."""

    @staticmethod
    def _pages() -> tuple[Mapping[str, JSONValue], Mapping[str, JSONValue]]:
        workspace = WorkspaceSnapshot("MyWorkspace_wrk", WORKSPACE_PATH)
        listing = CatalogListing(
            CatalogLevel.LIBRARIES,
            workspace,
            CatalogReference(WORKSPACE_PATH),
            (CatalogEntry(CatalogReference(WORKSPACE_PATH, "Lib")),),
        )
        catalog = paginate_catalog(listing, CatalogPageRequest())
        schematic = paginate_schematic(
            SchematicSnapshot(TARGET, False, (), (), (), ()),
            SchematicPageRequest(),
        )
        return catalog.to_dict(), schematic.to_dict()

    def test_client_parses_all_success_models_and_builds_exact_payloads(self) -> None:
        catalog, schematic = self._pages()
        session = SessionSnapshot(True, WorkspaceSnapshot("MyWorkspace_wrk", WORKSPACE_PATH), None)
        caller = _Caller(
            {
                "session.inspect": session.to_dict(),
                "catalog.list": catalog,
                "schematic.inspect": schematic,
            }
        )
        client = AdsReadClient(caller)

        session_result = client.inspect_session(deadline_ms=1_000)
        catalog_result = client.list_catalog(CatalogReference(WORKSPACE_PATH))
        schematic_result = client.inspect_schematic(TARGET, include_parameter_values=False)

        self.assertEqual(session_result.value, session)
        self.assertEqual(catalog_result.value.to_dict() if catalog_result.value else None, catalog)
        self.assertEqual(schematic_result.value.to_dict() if schematic_result.value else None, schematic)
        catalog_payload = caller.calls[1][1]
        schematic_payload = caller.calls[2][1]
        assert catalog_payload is not None and schematic_payload is not None
        self.assertEqual(catalog_payload["scope"], CatalogReference(WORKSPACE_PATH).to_dict())
        self.assertEqual(schematic_payload["target"], TARGET.to_dict())

    def test_success_with_invalid_data_schema_is_rejected(self) -> None:
        client = AdsReadClient(_Caller({"session.inspect": {"schema": "wrong"}}))

        with self.assertRaises(ReadResponseError):
            client.inspect_session()

    def test_failed_execution_is_preserved_without_parsing_data(self) -> None:
        class FailedCaller:
            @staticmethod
            def call(
                operation: str,
                *,
                payload: Mapping[str, JSONValue] | None = None,
                deadline_ms: int | None = None,
                request_id: str | None = None,
            ) -> ExecutionResult:
                request, _frame = encode_request(operation, payload=payload, request_id=request_id)
                return ExecutionResult.failure(
                    request_id=request.request_id,
                    operation=request.operation,
                    error=BridgeError.from_code("NO_ACTIVE_WORKSPACE", "ADS has no active workspace."),
                    execution_state=ExecutionState.COMPLETED,
                )

        result = AdsReadClient(FailedCaller()).inspect_session()

        self.assertIsNone(result.value)
        self.assertFalse(result.result.ok)
        self.assertEqual(result.result.error.code if result.result.error else None, "NO_ACTIVE_WORKSPACE")


if __name__ == "__main__":
    unittest.main()
