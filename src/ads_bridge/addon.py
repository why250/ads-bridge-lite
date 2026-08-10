"""Lazy Qt Addon endpoint and process-wide lifecycle management."""

from __future__ import annotations

import os
import stat
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any, Final, Protocol, TypeAlias

from ads_bridge._json import JSONValue
from ads_bridge._request_cache import RequestCache
from ads_bridge.dispatcher import MainThreadDispatcher, OperationHandler
from ads_bridge.errors import BridgeError
from ads_bridge.protocol import MAX_REQUEST_BYTES, ProtocolError, RequestEnvelope, decode_request
from ads_bridge.results import ExecutionResult, ExecutionState, ResultValidationError, encode_result

QT_BACKEND: Final = "PySide2.QLocalServer+Qt.QueuedConnection"
MAX_UNIX_SOCKET_PATH_BYTES: Final = 100
MAX_ENDPOINT_CONNECTIONS: Final = 16
MAX_PENDING_REQUESTS: Final = 8


class AddonEndpoint(Protocol):
    """Lifecycle surface implemented by the Qt endpoint and test doubles."""

    socket_path: str

    @property
    def running(self) -> bool:
        """Return whether the endpoint is accepting requests."""

    def status(self) -> dict[str, JSONValue]:
        """Return non-secret lifecycle state."""

    def stop(self) -> dict[str, JSONValue]:
        """Stop the endpoint and release its local resources."""


class GuiCallbackHandle(Protocol):
    """Cancelable handle for one callback queued to the ADS GUI thread."""

    def cancel(self) -> bool:
        """Cancel a callback that has not started and report whether it was canceled."""


EndpointFactory: TypeAlias = Callable[[str, MainThreadDispatcher], AddonEndpoint]


@dataclass(frozen=True)
class _QtRuntime:
    QCoreApplication: Any
    QObject: Any
    QThread: Any
    Qt: Any
    Signal: Any
    Slot: Any
    QLocalServer: Any
    QLocalSocket: Any


@dataclass(slots=True)
class _ConnectionState:
    socket: Any
    buffer: bytearray = field(default_factory=bytearray)
    dispatched: bool = False


@dataclass(frozen=True)
class _PendingRequest:
    request: RequestEnvelope
    connection_key: int
    received_at: float


@dataclass(slots=True)
class _EndpointAdmission:
    connection_limit: int = MAX_ENDPOINT_CONNECTIONS
    pending_request_limit: int = MAX_PENDING_REQUESTS
    connection_count: int = 0
    max_connection_count: int = 0
    pending_request_count: int = 0
    max_pending_request_count: int = 0
    rejected_connection_count: int = 0
    queue_full_count: int = 0

    def __post_init__(self) -> None:
        if type(self.connection_limit) is not int or self.connection_limit < 1:
            raise ValueError("endpoint connection limit must be a positive integer")
        if type(self.pending_request_limit) is not int or self.pending_request_limit < 1:
            raise ValueError("endpoint pending request limit must be a positive integer")

    def connection_opened(self) -> bool:
        if self.connection_count >= self.connection_limit:
            self.rejected_connection_count += 1
            return False
        self.connection_count += 1
        self.max_connection_count = max(self.max_connection_count, self.connection_count)
        return True

    def connection_closed(self) -> None:
        if self.connection_count < 1:
            raise RuntimeError("endpoint connection admission count underflow")
        self.connection_count -= 1

    def request_enqueued(self) -> bool:
        if self.pending_request_count >= self.pending_request_limit:
            self.queue_full_count += 1
            return False
        self.pending_request_count += 1
        self.max_pending_request_count = max(self.max_pending_request_count, self.pending_request_count)
        return True

    def request_dequeued(self) -> None:
        if self.pending_request_count < 1:
            raise RuntimeError("endpoint pending request admission count underflow")
        self.pending_request_count -= 1

    def status(self) -> dict[str, JSONValue]:
        return {
            "connection_count": self.connection_count,
            "connection_limit": self.connection_limit,
            "max_connection_count": self.max_connection_count,
            "rejected_connection_count": self.rejected_connection_count,
            "pending_request_count": self.pending_request_count,
            "pending_request_limit": self.pending_request_limit,
            "max_pending_request_count": self.max_pending_request_count,
            "queue_full_count": self.queue_full_count,
        }


def _load_qt_runtime() -> _QtRuntime:
    core = import_module("PySide2.QtCore")
    network = import_module("PySide2.QtNetwork")

    return _QtRuntime(
        QCoreApplication=core.QCoreApplication,
        QObject=core.QObject,
        QThread=core.QThread,
        Qt=core.Qt,
        Signal=core.Signal,
        Slot=core.Slot,
        QLocalServer=network.QLocalServer,
        QLocalSocket=network.QLocalSocket,
    )


def probe_qt_capability() -> dict[str, JSONValue]:
    """Fail closed unless PySide2, a Qt app, and the GUI thread are present."""

    try:
        runtime = _load_qt_runtime()
    except Exception as exc:
        return {
            "available": False,
            "backend": None,
            "fallback": None,
            "reason": "pyside2_unavailable",
            "exception_type": type(exc).__name__[:128],
        }
    application = runtime.QCoreApplication.instance()
    if application is None:
        return {
            "available": False,
            "backend": None,
            "fallback": None,
            "reason": "qt_application_unavailable",
        }
    if runtime.QThread.currentThread() != application.thread():
        return {
            "available": False,
            "backend": None,
            "fallback": None,
            "reason": "caller_is_not_gui_thread",
            "caller_thread_id": threading.get_ident(),
        }
    return {
        "available": True,
        "backend": QT_BACKEND,
        "fallback": None,
        "caller_thread_id": threading.get_ident(),
        "qt_thread_matches": True,
        "queued_connection_value": int(runtime.Qt.QueuedConnection),
        "user_access_option": bool(hasattr(runtime.QLocalServer, "UserAccessOption")),
    }


def validate_socket_path(socket_path: str) -> str:
    """Validate an absent Unix socket path under an owned mode-0700 directory."""

    if not isinstance(socket_path, str) or not socket_path.startswith("/"):
        raise ValueError("socket_path must be an absolute Unix path")
    if len(os.fsencode(socket_path)) > MAX_UNIX_SOCKET_PATH_BYTES:
        raise ValueError("socket_path is too long for the portable Unix-domain socket bound")
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        raise RuntimeError("Qt Addon Unix socket is supported only on POSIX hosts")
    parent = Path(socket_path).parent
    metadata = os.lstat(parent)
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != getuid():
        raise ValueError("socket parent must be an owned non-symlink directory")
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise ValueError("socket parent must not grant group or other access")
    if os.path.lexists(socket_path):
        raise RuntimeError("refusing to replace an existing or stale endpoint path")
    return socket_path


def _remove_owned_socket(socket_path: str) -> bool:
    if not os.path.lexists(socket_path):
        return False
    getuid = getattr(os, "getuid", None)
    if getuid is None:
        raise RuntimeError("cannot verify Unix socket owner on this host")
    metadata = os.lstat(socket_path)
    if not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != getuid():
        raise RuntimeError("refusing to remove an endpoint path that is not an owned Unix socket")
    os.unlink(socket_path)
    return True


class _QtLocalEndpoint:
    """QLocalServer framing adapter whose handler runs through a queued Qt slot."""

    def __init__(
        self,
        socket_path: str,
        dispatcher: MainThreadDispatcher,
        *,
        runtime: _QtRuntime | None = None,
    ) -> None:
        self._runtime = _load_qt_runtime() if runtime is None else runtime
        self._application = self._runtime.QCoreApplication.instance()
        if self._application is None or self._runtime.QThread.currentThread() != self._application.thread():
            raise RuntimeError("Qt endpoint must be created from the ADS GUI thread")
        if dispatcher.gui_thread_id != threading.get_ident():
            raise RuntimeError("dispatcher GUI thread does not match endpoint creation thread")
        self.socket_path = validate_socket_path(socket_path)
        self._dispatcher = dispatcher
        self._connections: dict[int, _ConnectionState] = {}
        self._admission = _EndpointAdmission()
        self._request_cache = RequestCache()
        self._closed = False
        self._response_count = 0

        endpoint = self
        runtime_object = self._runtime

        class _QueuedReceiver(runtime_object.QObject):  # type: ignore[misc, name-defined]
            dispatch_requested = runtime_object.Signal(object)

            def __init__(self) -> None:
                super().__init__()
                self.dispatch_requested.connect(self._deliver, runtime_object.Qt.QueuedConnection)

            @runtime_object.Slot(object)  # type: ignore[untyped-decorator]
            def _deliver(self, pending: _PendingRequest) -> None:
                endpoint._execute_pending(pending)

        self._receiver = _QueuedReceiver()
        self._server = self._runtime.QLocalServer(self._receiver)
        if not hasattr(self._runtime.QLocalServer, "UserAccessOption"):
            raise RuntimeError("QLocalServer UserAccessOption is unavailable")
        self._server.setSocketOptions(self._runtime.QLocalServer.UserAccessOption)
        self._server.newConnection.connect(self._accept_connections)
        if not self._server.listen(self.socket_path):
            raise RuntimeError(f"QLocalServer listen failed: {str(self._server.errorString())[:256]}")
        try:
            os.chmod(self.socket_path, 0o600)
            metadata = os.lstat(self.socket_path)
            getuid = getattr(os, "getuid", None)
            if getuid is None or not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != getuid():
                raise RuntimeError("endpoint path is not an owned Unix socket")
            if stat.S_IMODE(metadata.st_mode) != 0o600:
                raise RuntimeError("endpoint Unix socket mode is not 0600")
        except BaseException:
            self._server.close()
            _remove_owned_socket(self.socket_path)
            raise
        self._application.aboutToQuit.connect(self._stop_on_application_quit)

    @property
    def running(self) -> bool:
        """Return whether the Qt server is listening."""

        return not self._closed and bool(self._server.isListening())

    def status(self) -> dict[str, JSONValue]:
        """Return non-secret endpoint lifecycle and dispatcher counters."""

        dispatcher = self._dispatcher.probe()
        return {
            "running": self.running,
            "backend": QT_BACKEND,
            "socket_path": self.socket_path,
            "gui_thread_id": self._dispatcher.gui_thread_id,
            "qt_thread_matches": self._runtime.QThread.currentThread() == self._application.thread(),
            "response_count": self._response_count,
            "dispatcher": dispatcher,
            **self._admission.status(),
            **self._request_cache.status(),
        }

    def _accept_connections(self) -> None:
        while self._server.hasPendingConnections():
            socket_object = self._server.nextPendingConnection()
            if socket_object is None:
                return
            if not self._admission.connection_opened():
                socket_object.abort()
                socket_object.deleteLater()
                continue
            socket_object.setParent(self._receiver)
            connection_key = id(socket_object)
            self._connections[connection_key] = _ConnectionState(socket=socket_object)
            socket_object.readyRead.connect(lambda connection_key=connection_key: self._read_connection(connection_key))
            socket_object.disconnected.connect(
                lambda connection_key=connection_key: self._forget_connection(connection_key)
            )
            if socket_object.bytesAvailable():
                self._read_connection(connection_key)

    def _read_connection(self, connection_key: int) -> None:
        state = self._connections.get(connection_key)
        if state is None or state.dispatched:
            return
        state.buffer.extend(bytes(state.socket.readAll()))
        if len(state.buffer) > MAX_REQUEST_BYTES + 1:
            state.dispatched = True
            self._write_protocol_error(
                state.socket,
                ProtocolError("REQUEST_TOO_LARGE", "Request exceeds the byte limit."),
            )
            return
        newline_index = state.buffer.find(b"\n")
        if newline_index < 0:
            return
        raw = bytes(state.buffer[:newline_index])
        trailing = bytes(state.buffer[newline_index + 1 :])
        state.dispatched = True
        if trailing:
            self._write_protocol_error(
                state.socket,
                ProtocolError("INVALID_REQUEST", "Only one request frame is allowed per connection."),
            )
            return
        try:
            request = decode_request(raw, registry=self._dispatcher.registry)
        except ProtocolError as exc:
            self._write_protocol_error(state.socket, exc)
            return
        immediate_result = self._request_cache.begin(request)
        if immediate_result is not None:
            self._write_result(state.socket, immediate_result)
            return
        if not self._admission.request_enqueued():
            self._request_cache.abandon(request)
            self._write_protocol_error(
                state.socket,
                ProtocolError(
                    "QUEUE_FULL",
                    "Endpoint pending request capacity is exhausted.",
                    request_id=request.request_id,
                    operation=request.operation,
                ),
            )
            return
        self._receiver.dispatch_requested.emit(
            _PendingRequest(request=request, connection_key=connection_key, received_at=time.monotonic())
        )

    def _write_protocol_error(self, socket_object: Any, error: ProtocolError) -> None:
        result = ExecutionResult.failure(
            request_id=error.request_id,
            operation=error.operation,
            error=BridgeError.from_code(error.code, error.safe_message),
            execution_state=ExecutionState.NOT_STARTED,
            metadata={"timing_ms": {"queue": 0, "execution": 0, "total": 0}, "replayed": False},
        )
        self._write_result(socket_object, result)

    def _execute_pending(self, pending: _PendingRequest) -> None:
        self._admission.request_dequeued()
        state = self._connections.get(pending.connection_key)
        if state is None:
            self._request_cache.abandon(pending.request)
            return
        result = self._dispatcher.dispatch(pending.request, received_at=pending.received_at)
        result = self._request_cache.complete(pending.request, result)
        self._write_result(state.socket, result)

    def _write_result(self, socket_object: Any, result: ExecutionResult) -> None:
        if socket_object.state() != self._runtime.QLocalSocket.ConnectedState:
            return
        try:
            frame = encode_result(result)
        except ResultValidationError:
            fallback = ExecutionResult.failure(
                request_id=result.request_id,
                operation=result.operation,
                error=BridgeError.from_code(
                    "RESPONSE_TOO_LARGE",
                    "Structured operation result exceeds the response byte limit.",
                ),
                execution_state=ExecutionState.COMPLETED,
                metadata={"replayed": result.metadata.get("replayed") is True},
            )
            frame = encode_result(fallback)
        socket_object.write(frame)
        socket_object.flush()
        socket_object.disconnectFromServer()
        self._response_count += 1

    def _forget_connection(self, connection_key: int) -> None:
        state = self._connections.pop(connection_key, None)
        if state is not None:
            self._admission.connection_closed()
            state.socket.deleteLater()

    def _stop_on_application_quit(self) -> None:
        self.stop()

    def replace_handlers(
        self,
        handlers: Mapping[str, OperationHandler],
        *,
        runtime_identity: Mapping[str, JSONValue] | None,
        from_current_handler: bool,
    ) -> None:
        """Swap handlers only when no other decoded request is pending."""

        if self._closed or not self.running:
            raise RuntimeError("Addon endpoint is not running")
        if self._admission.pending_request_count != 0:
            raise RuntimeError("Addon endpoint has pending requests")
        self._dispatcher.replace_handlers(
            handlers,
            runtime_identity=runtime_identity,
            from_current_handler=from_current_handler,
        )

    def stop(self) -> dict[str, JSONValue]:
        """Close connections, stop listening, and remove only the owned socket."""

        if self._closed:
            return {"running": False, "already_stopped": True, "socket_path": self.socket_path}
        connection_states = tuple(self._connections.values())
        self._connections.clear()
        for state in connection_states:
            state.socket.abort()
            state.socket.deleteLater()
            self._admission.connection_closed()
        self._server.close()
        _remove_owned_socket(self.socket_path)
        self._request_cache.clear()
        with suppress(RuntimeError, TypeError):
            self._application.aboutToQuit.disconnect(self._stop_on_application_quit)
        self._closed = True
        return {
            "running": False,
            "already_stopped": False,
            "socket_path": self.socket_path,
            "response_count": self._response_count,
        }


class _QueuedGuiCallback:
    """Keep a queued Qt receiver alive until one callback runs or is canceled."""

    def __init__(self, callback: Callable[[], None], *, runtime: _QtRuntime | None = None) -> None:
        if not callable(callback):
            raise TypeError("GUI callback must be callable")
        self._callback = callback
        self._runtime = _load_qt_runtime() if runtime is None else runtime
        self._lock = threading.Lock()
        self._cancelled = False
        self._started = False
        application = self._runtime.QCoreApplication.instance()
        if application is None:
            raise RuntimeError("Qt application is unavailable")

        queued_call = self
        runtime_object = self._runtime

        class _Receiver(runtime_object.QObject):  # type: ignore[misc, name-defined]
            requested = runtime_object.Signal()

            def __init__(self) -> None:
                super().__init__()
                self.requested.connect(self._deliver, runtime_object.Qt.QueuedConnection)

            @runtime_object.Slot()  # type: ignore[untyped-decorator]
            def _deliver(self) -> None:
                queued_call._deliver()

        receiver = _Receiver()
        receiver.moveToThread(application.thread())
        self._receiver: Any | None = receiver
        receiver.requested.emit()

    def cancel(self) -> bool:
        """Prevent delivery when the queued callback has not started."""

        with self._lock:
            if self._started or self._cancelled:
                return False
            self._cancelled = True
            return True

    def _deliver(self) -> None:
        with self._lock:
            if self._cancelled:
                callback: Callable[[], None] | None = None
            else:
                self._started = True
                callback = self._callback
        try:
            if callback is not None:
                callback()
        finally:
            receiver = self._receiver
            self._receiver = None
            if receiver is not None:
                receiver.deleteLater()


class AddonLifecycle:
    """Own exactly one endpoint and make start/stop idempotence explicit."""

    def __init__(self, endpoint_factory: EndpointFactory | None = None) -> None:
        """Create a stopped lifecycle with an injectable endpoint factory."""

        self._endpoint_factory = _QtLocalEndpoint if endpoint_factory is None else endpoint_factory
        self._endpoint: AddonEndpoint | None = None
        self._handler_fingerprint: tuple[tuple[str, int], ...] | None = None

    def start(
        self,
        socket_path: str,
        handlers: Mapping[str, OperationHandler],
        *,
        runtime_identity: Mapping[str, JSONValue] | None = None,
    ) -> dict[str, JSONValue]:
        """Start once, allow exact duplicate starts, and reject replacement."""

        fingerprint = tuple(sorted((name, id(handler)) for name, handler in handlers.items()))
        if self._endpoint is not None and self._endpoint.running:
            if self._endpoint.socket_path != socket_path or self._handler_fingerprint != fingerprint:
                raise RuntimeError("another Addon endpoint configuration is already running")
            status = self._endpoint.status()
            status["already_running"] = True
            return status
        dispatcher = MainThreadDispatcher(handlers, runtime_identity=runtime_identity)
        endpoint = self._endpoint_factory(socket_path, dispatcher)
        if not endpoint.running:
            raise RuntimeError("Addon endpoint factory returned a stopped endpoint")
        self._endpoint = endpoint
        self._handler_fingerprint = fingerprint
        status = endpoint.status()
        status["already_running"] = False
        return status

    def status(self) -> dict[str, JSONValue]:
        """Return stopped state or the current endpoint status."""

        if self._endpoint is None:
            return {"running": False, "backend": QT_BACKEND}
        return self._endpoint.status()

    def replace_handlers(
        self,
        handlers: Mapping[str, OperationHandler],
        *,
        runtime_identity: Mapping[str, JSONValue] | None,
        from_current_handler: bool = True,
    ) -> None:
        """Replace the process endpoint mapping without replacing the endpoint."""

        if self._endpoint is None or not self._endpoint.running:
            raise RuntimeError("Addon endpoint is not running")
        replace_handlers = getattr(self._endpoint, "replace_handlers", None)
        if not callable(replace_handlers):
            raise RuntimeError("Addon endpoint does not support controlled handler replacement")
        replace_handlers(
            handlers,
            runtime_identity=runtime_identity,
            from_current_handler=from_current_handler,
        )
        self._handler_fingerprint = tuple(sorted((name, id(handler)) for name, handler in handlers.items()))

    def stop(self) -> dict[str, JSONValue]:
        """Stop the owned endpoint and clear lifecycle state after success."""

        if self._endpoint is None:
            return {"running": False, "already_stopped": True}
        endpoint = self._endpoint
        result = endpoint.stop()
        self._endpoint = None
        self._handler_fingerprint = None
        return result


_ADDON_LIFECYCLE = AddonLifecycle()


def start_addon(
    socket_path: str,
    handlers: Mapping[str, OperationHandler],
    *,
    runtime_identity: Mapping[str, JSONValue] | None = None,
) -> dict[str, JSONValue]:
    """Start the process-wide Qt Addon endpoint from the ADS GUI thread."""

    return _ADDON_LIFECYCLE.start(socket_path, handlers, runtime_identity=runtime_identity)


def queue_gui_callback(callback: Callable[[], None]) -> GuiCallbackHandle:
    """Queue one bounded callback to the ADS Qt application thread."""

    return _QueuedGuiCallback(callback)


def replace_addon_handlers(
    handlers: Mapping[str, OperationHandler],
    *,
    runtime_identity: Mapping[str, JSONValue] | None,
    from_current_handler: bool = True,
) -> None:
    """Atomically replace the process endpoint handler mapping."""

    _ADDON_LIFECYCLE.replace_handlers(
        handlers,
        runtime_identity=runtime_identity,
        from_current_handler=from_current_handler,
    )


def addon_status() -> dict[str, JSONValue]:
    """Return process-wide Addon state without starting it."""

    return _ADDON_LIFECYCLE.status()


def stop_addon() -> dict[str, JSONValue]:
    """Stop the process-wide Qt Addon endpoint."""

    return _ADDON_LIFECYCLE.stop()


__all__ = [
    "MAX_ENDPOINT_CONNECTIONS",
    "MAX_PENDING_REQUESTS",
    "MAX_UNIX_SOCKET_PATH_BYTES",
    "QT_BACKEND",
    "AddonEndpoint",
    "AddonLifecycle",
    "EndpointFactory",
    "GuiCallbackHandle",
    "addon_status",
    "probe_qt_capability",
    "queue_gui_callback",
    "replace_addon_handlers",
    "start_addon",
    "stop_addon",
    "validate_socket_path",
]
