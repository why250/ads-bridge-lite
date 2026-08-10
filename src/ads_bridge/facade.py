"""Typed M3 ADS read facade, fixed handlers, and client-side model parsing."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Final, Generic, NoReturn, Protocol, TypeVar, cast

from ads_bridge._json import JSONValue
from ads_bridge.catalog import (
    AdsCatalogReader,
    CatalogLevel,
    CatalogReadError,
    CatalogReadErrorCode,
    CatalogReference,
)
from ads_bridge.dispatcher import OperationHandler
from ads_bridge.errors import BridgeError
from ads_bridge.paging import (
    CatalogPage,
    CatalogPageRequest,
    PaginationError,
    PaginationErrorCode,
    SchematicPage,
    SchematicPageRequest,
    paginate_catalog,
    paginate_schematic,
)
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.results import ExecutionResult
from ads_bridge.schematic import AdsSchematicReader, SchematicReadError, SchematicReadErrorCode
from ads_bridge.snapshots import (
    MAX_WINDOW_TYPE_CODE,
    SessionSnapshot,
    WindowSnapshot,
    WorkspaceSnapshot,
    canonical_window_type_name,
)
from ads_bridge.targeting import (
    AdsSchematicTargetResolver,
    TargetResolutionError,
    TargetResolutionErrorCode,
)

_DESIGN_WINDOW_TYPE_CODES: Final = frozenset({1, 2, 3})
_READ_OPERATIONS: Final = (
    "session.inspect",
    "catalog.list",
    "schematic.inspect_active",
    "schematic.inspect",
)


class SessionReadErrorCode(StrEnum):
    """Stable session adapter failure codes."""

    INVALID_ADS_DATA = "invalid_ads_data"


class SessionReadError(RuntimeError):
    """ADS did not provide a valid documented session identity."""

    def __init__(self, code: SessionReadErrorCode, safe_message: str) -> None:
        """Store one stable code and bounded public message."""

        if not isinstance(code, SessionReadErrorCode):
            raise TypeError("session read error code must be a SessionReadErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("session read error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class ReadResponseError(RuntimeError):
    """A successful read operation returned data outside its fixed model schema."""


class OperationCaller(Protocol):
    """Client call surface consumed by the typed read facade."""

    def call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Call one fixed operation and return its formal execution result."""


ReadValue = TypeVar("ReadValue")


@dataclass(frozen=True)
class ReadResult(Generic[ReadValue]):
    """Preserve the formal result while exposing a parsed success model."""

    result: ExecutionResult
    value: ReadValue | None

    def __post_init__(self) -> None:
        """Require a parsed value exactly for successful execution."""

        if not isinstance(self.result, ExecutionResult):
            raise TypeError("read result must contain an ExecutionResult")
        if self.result.ok != (self.value is not None):
            raise ValueError("read result value presence must match execution success")


class AdsSessionReader:
    """Read documented PDE, workspace, and current-window identity without mutation."""

    def __init__(
        self,
        de_module: object,
        app_module: object,
        *,
        design_from_window: Callable[[object], object],
    ) -> None:
        """Store injected ADS modules and one side-effect-free design adapter."""

        if de_module is None or app_module is None:
            raise TypeError("ADS DE and app modules must not be None")
        if not callable(design_from_window):
            raise TypeError("design_from_window must be callable")
        self._de_module = de_module
        self._app_module = app_module
        self._design_from_window = design_from_window

    def read(self) -> SessionSnapshot:
        """Return a stable session snapshot from documented ADS functions."""

        try:
            is_pde = self._call_boolean(self._de_module, "is_pde_app")
            if not is_pde:
                return SessionSnapshot(False, None, None)
            workspace = self._workspace()
            current_window = self._call(self._app_module, "current_window")
            window = None if current_window is None else self._window(current_window, workspace)
            return SessionSnapshot(True, workspace, window)
        except SessionReadError:
            raise
        except BaseException as exc:
            raise SessionReadError(
                SessionReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a valid documented session snapshot.",
            ) from exc

    def _workspace(self) -> WorkspaceSnapshot | None:
        if not self._call_boolean(self._de_module, "workspace_is_open"):
            return None
        workspace = self._call(self._de_module, "active_workspace")
        path = str(self._attribute(workspace, "path"))
        return WorkspaceSnapshot(PurePosixPath(path).name, path)

    def _window(self, window: object, workspace: WorkspaceSnapshot | None) -> WindowSnapshot:
        window_type = self._attribute(window, "window_type")
        if (
            isinstance(window_type, bool)
            or not isinstance(window_type, int)
            or not 0 <= window_type <= MAX_WINDOW_TYPE_CODE
        ):
            self._invalid()
        type_code = int(window_type)
        lcv_name = None
        if type_code in _DESIGN_WINDOW_TYPE_CODES:
            if workspace is None:
                self._invalid()
            design = self._design_from_window(window)
            reference = CatalogReference(
                workspace.path,
                library=self._name(design, "lib_name"),
                cell=self._name(design, "cell_name"),
                view=self._name(design, "view_name"),
            )
            lcv_name = reference.lcv_name
        return WindowSnapshot(type_code, canonical_window_type_name(type_code), lcv_name)

    @classmethod
    def _call_boolean(cls, value: object, name: str) -> bool:
        result = cls._call(value, name)
        if type(result) is not bool:
            cls._invalid()
        return result

    @classmethod
    def _call(cls, value: object, name: str) -> object:
        function = cls._attribute(value, name)
        if not callable(function):
            cls._invalid()
        return function()

    @classmethod
    def _name(cls, value: object, name: str) -> str:
        result = cls._attribute(value, name)
        if not isinstance(result, str):
            cls._invalid()
        return result

    @classmethod
    def _attribute(cls, value: object, name: str) -> object:
        try:
            return getattr(value, name)
        except BaseException as exc:
            raise SessionReadError(
                SessionReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a documented session property.",
            ) from exc

    @staticmethod
    def _invalid() -> NoReturn:
        raise SessionReadError(
            SessionReadErrorCode.INVALID_ADS_DATA,
            "ADS did not provide valid documented session data.",
        )


class AdsReadFacade:
    """Compose M3 read adapters and expose only fixed structured handlers."""

    def __init__(
        self,
        de_module: object,
        app_module: object,
        *,
        design_from_window: Callable[[object], object],
    ) -> None:
        """Create side-effect-free readers around injected ADS modules."""

        self._session_reader = AdsSessionReader(
            de_module,
            app_module,
            design_from_window=design_from_window,
        )
        self._catalog_reader = AdsCatalogReader(de_module)
        self._target_resolver = AdsSchematicTargetResolver(
            de_module,
            app_module,
            design_from_window=design_from_window,
        )
        self._schematic_reader = AdsSchematicReader()
        handlers: dict[str, OperationHandler] = {
            "session.inspect": self._handle_session,
            "catalog.list": self._handle_catalog,
            "schematic.inspect_active": self._handle_schematic_active,
            "schematic.inspect": self._handle_schematic,
        }
        if tuple(handlers) != _READ_OPERATIONS:  # pragma: no cover - fixed local construction
            raise RuntimeError("fixed read handler order changed unexpectedly")
        self._handlers: Mapping[str, OperationHandler] = MappingProxyType(handlers)

    @property
    def handlers(self) -> Mapping[str, OperationHandler]:
        """Return the immutable fixed read handler mapping."""

        return self._handlers

    def inspect_session(self) -> SessionSnapshot:
        """Read one stable ADS session snapshot."""

        return self._session_reader.read()

    def list_catalog(self, scope: CatalogReference, request: CatalogPageRequest) -> CatalogPage:
        """Read and page the next hierarchy level under an exact scope."""

        if scope.level is CatalogLevel.WORKSPACE:
            listing = self._catalog_reader.list_libraries(scope)
        elif scope.level is CatalogLevel.LIBRARY:
            listing = self._catalog_reader.list_cells(scope)
        elif scope.level is CatalogLevel.CELL:
            listing = self._catalog_reader.list_views(scope)
        else:
            raise ValueError("catalog list scope must be workspace, library, or cell")
        return paginate_catalog(listing, request)

    def inspect_schematic(
        self,
        target: CatalogReference | None,
        *,
        include_parameter_values: bool,
        page_request: SchematicPageRequest,
    ) -> SchematicPage:
        """Resolve, read, filter, and page one exact or focused schematic."""

        resolved = self._target_resolver.resolve(target)
        snapshot = self._schematic_reader.read(
            resolved.target,
            resolved.design,
            include_parameter_values=include_parameter_values,
        )
        return paginate_schematic(snapshot, page_request)

    def _handle_session(self, request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        return self._handle(request, "session.inspect", lambda: self.inspect_session().to_dict())

    def _handle_catalog(self, request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        def run() -> Mapping[str, JSONValue]:
            payload = request.payload
            scope_value = payload["scope"]
            filter_value = payload["filter"]
            if not isinstance(scope_value, Mapping) or not isinstance(filter_value, Mapping):
                raise ValueError("catalog payload nested models must be objects")
            scope = CatalogReference.from_dict(scope_value)
            page_request = CatalogPageRequest.from_dict(
                {
                    "filter": filter_value,
                    "max_items": payload["max_items"],
                    "cursor": payload["cursor"],
                }
            )
            return self.list_catalog(scope, page_request).to_dict()

        return self._handle(request, "catalog.list", run)

    def _handle_schematic_active(self, request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        def run() -> Mapping[str, JSONValue]:
            payload = request.payload
            page_request = SchematicPageRequest(max_items_per_section=cast(int, payload["max_items_per_section"]))
            return self.inspect_schematic(
                None,
                include_parameter_values=cast(bool, payload["include_parameter_values"]),
                page_request=page_request,
            ).to_dict()

        return self._handle(request, "schematic.inspect_active", run)

    def _handle_schematic(self, request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        def run() -> Mapping[str, JSONValue]:
            payload = request.payload
            target_value = payload["target"]
            filter_value = payload["filter"]
            if target_value is not None and not isinstance(target_value, Mapping):
                raise ValueError("schematic target must be null or an object")
            if not isinstance(filter_value, Mapping):
                raise ValueError("schematic filter must be an object")
            target = None if target_value is None else CatalogReference.from_dict(target_value)
            page_request = SchematicPageRequest.from_dict(
                {
                    "filter": filter_value,
                    "max_items_per_section": payload["max_items_per_section"],
                    "cursor": payload["cursor"],
                }
            )
            return self.inspect_schematic(
                target,
                include_parameter_values=cast(bool, payload["include_parameter_values"]),
                page_request=page_request,
            ).to_dict()

        return self._handle(request, "schematic.inspect", run)

    @staticmethod
    def _handle(
        request: RequestEnvelope,
        expected_operation: str,
        function: Callable[[], Mapping[str, JSONValue]],
    ) -> Mapping[str, JSONValue] | BridgeError:
        if request.operation != expected_operation:
            return BridgeError.from_code("INVALID_REQUEST", "The fixed handler received the wrong operation identity.")
        try:
            return function()
        except (TypeError, ValueError):
            return BridgeError.from_code("INVALID_REQUEST", "The read operation payload or target is invalid.")
        except SessionReadError:
            return BridgeError.from_code("ADS_API_ERROR", "ADS session data is invalid or unavailable.")
        except CatalogReadError as exc:
            return _catalog_error(exc)
        except TargetResolutionError as exc:
            return _target_error(exc)
        except SchematicReadError as exc:
            return _schematic_error(exc)
        except PaginationError as exc:
            return _pagination_error(exc)


def _catalog_error(error: CatalogReadError) -> BridgeError:
    codes = {
        CatalogReadErrorCode.NO_ACTIVE_WORKSPACE: "NO_ACTIVE_WORKSPACE",
        CatalogReadErrorCode.WORKSPACE_CHANGED: "TARGET_MISMATCH",
        CatalogReadErrorCode.TARGET_NOT_FOUND: "TARGET_MISMATCH",
        CatalogReadErrorCode.ITEM_LIMIT_EXCEEDED: "ITEM_LIMIT_EXCEEDED",
        CatalogReadErrorCode.INVALID_ADS_DATA: "ADS_API_ERROR",
    }
    return BridgeError.from_code(codes[error.code], error.safe_message)


def _target_error(error: TargetResolutionError) -> BridgeError:
    codes = {
        TargetResolutionErrorCode.NO_ACTIVE_WORKSPACE: "NO_ACTIVE_WORKSPACE",
        TargetResolutionErrorCode.WORKSPACE_CHANGED: "TARGET_MISMATCH",
        TargetResolutionErrorCode.TARGET_NOT_FOUND: "NO_ACTIVE_SCHEMATIC",
        TargetResolutionErrorCode.AMBIGUOUS_TARGET: "TARGET_AMBIGUOUS",
        TargetResolutionErrorCode.CANDIDATE_LIMIT_EXCEEDED: "ITEM_LIMIT_EXCEEDED",
        TargetResolutionErrorCode.INVALID_ADS_DATA: "ADS_API_ERROR",
    }
    return BridgeError.from_code(codes[error.code], error.safe_message, details={"resolution": error.to_dict()})


def _schematic_error(error: SchematicReadError) -> BridgeError:
    codes = {
        SchematicReadErrorCode.TARGET_NOT_SCHEMATIC: "NO_ACTIVE_SCHEMATIC",
        SchematicReadErrorCode.TARGET_MISMATCH: "TARGET_MISMATCH",
        SchematicReadErrorCode.ITEM_LIMIT_EXCEEDED: "ITEM_LIMIT_EXCEEDED",
        SchematicReadErrorCode.INVALID_ADS_DATA: "ADS_API_ERROR",
    }
    return BridgeError.from_code(codes[error.code], error.safe_message)


def _pagination_error(error: PaginationError) -> BridgeError:
    codes = {
        PaginationErrorCode.INVALID_CURSOR: "INVALID_CURSOR",
        PaginationErrorCode.CURSOR_SOURCE_CHANGED: "CURSOR_SOURCE_CHANGED",
        PaginationErrorCode.CURSOR_QUERY_CHANGED: "CURSOR_QUERY_CHANGED",
        PaginationErrorCode.ITEM_TOO_LARGE: "RESPONSE_TOO_LARGE",
    }
    return BridgeError.from_code(codes[error.code], error.safe_message)


class AdsReadClient:
    """Typed Python facade over one strict operation caller."""

    def __init__(self, caller: OperationCaller) -> None:
        """Store a side-effect-free formal operation caller."""

        if not callable(getattr(caller, "call", None)):
            raise TypeError("read client caller must provide call")
        self._caller = caller

    def inspect_session(
        self,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ReadResult[SessionSnapshot]:
        """Call session.inspect and parse a successful snapshot."""

        result = self._caller.call("session.inspect", deadline_ms=deadline_ms, request_id=request_id)
        return self._parse(result, SessionSnapshot.from_dict)

    def list_catalog(
        self,
        scope: CatalogReference,
        page_request: CatalogPageRequest | None = None,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ReadResult[CatalogPage]:
        """Call catalog.list and parse a successful catalog page."""

        actual_page_request = CatalogPageRequest() if page_request is None else page_request
        if not isinstance(scope, CatalogReference) or not isinstance(actual_page_request, CatalogPageRequest):
            raise TypeError("catalog client requires CatalogReference and CatalogPageRequest values")
        payload = actual_page_request.to_dict()
        payload["scope"] = scope.to_dict()
        result = self._caller.call(
            "catalog.list",
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        return self._parse(result, CatalogPage.from_dict)

    def inspect_schematic(
        self,
        target: CatalogReference | None = None,
        *,
        include_parameter_values: bool = False,
        page_request: SchematicPageRequest | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ReadResult[SchematicPage]:
        """Call schematic.inspect and parse a successful schematic page."""

        if target is not None and not isinstance(target, CatalogReference):
            raise TypeError("schematic client target must be a CatalogReference or None")
        actual_page_request = SchematicPageRequest() if page_request is None else page_request
        if type(include_parameter_values) is not bool or not isinstance(actual_page_request, SchematicPageRequest):
            raise TypeError("schematic client options have invalid types")
        payload = actual_page_request.to_dict()
        payload["target"] = None if target is None else target.to_dict()
        payload["include_parameter_values"] = include_parameter_values
        result = self._caller.call(
            "schematic.inspect",
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        return self._parse(result, SchematicPage.from_dict)

    @staticmethod
    def _parse(
        result: ExecutionResult,
        parser: Callable[[Mapping[str, object]], ReadValue],
    ) -> ReadResult[ReadValue]:
        if not isinstance(result, ExecutionResult):
            raise TypeError("operation caller returned a non-ExecutionResult value")
        if not result.ok:
            return ReadResult(result, None)
        if result.data is None:  # pragma: no cover - guarded by ExecutionResult
            raise ReadResponseError("successful read response omitted data")
        try:
            value = parser(cast(Mapping[str, object], result.data))
        except (TypeError, ValueError) as exc:
            raise ReadResponseError("successful read response violates its fixed data schema") from exc
        return ReadResult(result, value)


__all__ = [
    "AdsReadClient",
    "AdsReadFacade",
    "AdsSessionReader",
    "OperationCaller",
    "ReadResponseError",
    "ReadResult",
    "SessionReadError",
    "SessionReadErrorCode",
]
