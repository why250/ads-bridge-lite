"""GUI-thread QLocalServer endpoint for the disposable M1-00 spike."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import stat
import threading
import time
from typing import Any

from PySide2.QtCore import QCoreApplication, QObject, QThread, Qt, Signal, Slot
from PySide2.QtNetwork import QLocalServer, QLocalSocket

from spikes.m1_00.protocol import (
    MAX_REQUEST_BYTES,
    ProbeRequest,
    ProtocolError,
    decode_request,
    encode_response,
    error_response,
    success_response,
)


_WINDOW_TYPE_NAMES = {
    0: "MAIN_WINDOW",
    1: "SCHEMATIC_WINDOW",
    2: "LAYOUT_WINDOW",
    3: "SYMBOL_WINDOW",
    4: "TEXT_WINDOW",
    5: "PYTHON_CONSOLE",
}


@dataclass(slots=True)
class _ConnectionState:
    socket: QLocalSocket
    buffer: bytearray = field(default_factory=bytearray)
    dispatched: bool = False


@dataclass(slots=True)
class _PendingRequest:
    request: ProbeRequest
    connection_key: int
    received_at: float


class QtLocalProbeEndpoint(QObject):
    """Accept bounded local requests and dispatch them through a queued Qt slot."""

    _dispatch_requested = Signal(object)

    def __init__(self, socket_path: str) -> None:
        """Create and listen on a user-only Unix socket from the GUI thread."""

        super().__init__()
        application = QCoreApplication.instance()
        if application is None or QThread.currentThread() != application.thread():
            raise RuntimeError("Qt endpoint must be created from the ADS GUI thread")

        self.socket_path = self._validate_socket_path(socket_path)
        self.gui_thread_id = threading.get_ident()
        self._application = application
        self._connections: dict[int, _ConnectionState] = {}
        self._active_handlers = 0
        self._max_active_handlers = 0
        self._request_count = 0
        self._closed = False

        if os.path.lexists(self.socket_path):
            raise RuntimeError("refusing to replace an existing or stale endpoint path")
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.UserAccessOption)
        self._server.newConnection.connect(self._accept_connections)
        self._dispatch_requested.connect(self._execute_request, Qt.QueuedConnection)
        if not self._server.listen(self.socket_path):
            raise RuntimeError(f"QLocalServer listen failed: {self._server.errorString()[:256]}")
        try:
            os.chmod(self.socket_path, 0o600)
            metadata = os.stat(self.socket_path, follow_symlinks=False)
            if not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != os.getuid():
                raise RuntimeError("endpoint path is not an owned Unix socket")
            if stat.S_IMODE(metadata.st_mode) != 0o600:
                raise RuntimeError("endpoint Unix socket mode is not 0600")
        except BaseException:
            self._server.close()
            QLocalServer.removeServer(self.socket_path)
            raise
        self._application.aboutToQuit.connect(self._stop_on_application_quit)

    @staticmethod
    def _validate_socket_path(socket_path: str) -> str:
        if not isinstance(socket_path, str) or not socket_path.startswith("/"):
            raise ValueError("socket_path must be an absolute Unix path")
        if len(os.fsencode(socket_path)) > 100:
            raise ValueError("socket_path is too long for a portable Unix-domain socket")
        parent = Path(socket_path).parent
        metadata = parent.stat()
        if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
            raise ValueError("socket parent must be an owned directory")
        if stat.S_IMODE(metadata.st_mode) & 0o077:
            raise ValueError("socket parent must not grant group or other access")
        return socket_path

    def status(self) -> dict[str, Any]:
        """Return non-secret endpoint lifecycle and thread identity state."""

        return {
            "running": self.running,
            "backend": "PySide2.QLocalServer+Qt.QueuedConnection",
            "socket_path": self.socket_path,
            "gui_thread_id": self.gui_thread_id,
            "qt_thread_matches": QThread.currentThread() == self._application.thread(),
            "active_handlers": self._active_handlers,
            "max_active_handlers": self._max_active_handlers,
            "request_count": self._request_count,
            "connection_count": len(self._connections),
        }

    @property
    def running(self) -> bool:
        """Return whether the endpoint is listening and not closed."""

        return not self._closed and self._server.isListening()

    @Slot()
    def _accept_connections(self) -> None:
        while self._server.hasPendingConnections():
            socket_object = self._server.nextPendingConnection()
            if socket_object is None:
                return
            socket_object.setParent(self)
            connection_key = id(socket_object)
            self._connections[connection_key] = _ConnectionState(socket=socket_object)
            socket_object.readyRead.connect(
                lambda connection_key=connection_key: self._read_connection(connection_key)
            )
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
            error = ProtocolError("REQUEST_TOO_LARGE", "request exceeds the byte limit.")
            self._write_protocol_error(state.socket, error)
            state.dispatched = True
            return
        newline_index = state.buffer.find(b"\n")
        if newline_index < 0:
            return
        raw = bytes(state.buffer[:newline_index])
        trailing = bytes(state.buffer[newline_index + 1 :])
        state.dispatched = True
        if trailing:
            error = ProtocolError("INVALID_REQUEST", "only one request frame is allowed per connection.")
            self._write_protocol_error(state.socket, error)
            return
        try:
            request = decode_request(raw)
        except ProtocolError as exc:
            self._write_protocol_error(state.socket, exc)
            return
        self._dispatch_requested.emit(
            _PendingRequest(
                request=request,
                connection_key=connection_key,
                received_at=time.monotonic(),
            )
        )

    def _write_protocol_error(self, socket_object: QLocalSocket, error: ProtocolError) -> None:
        response = error_response(
            request_id=error.request_id,
            operation=error.operation,
            code=error.code,
            message=error.safe_message,
            execution_state="not_started",
            meta=self._base_meta(timing_ms={"queue": 0, "execution": 0, "total": 0}),
        )
        self._write_response(socket_object, response)

    @Slot(object)
    def _execute_request(self, pending: _PendingRequest) -> None:
        state = self._connections.get(pending.connection_key)
        if state is None:
            return
        request = pending.request
        started_at = time.monotonic()
        queue_ms = self._milliseconds(started_at - pending.received_at)
        if threading.get_ident() != self.gui_thread_id or QThread.currentThread() != self._application.thread():
            response = error_response(
                request_id=request.request_id,
                operation=request.operation,
                code="GUI_CAPABILITY_UNAVAILABLE",
                message="queued slot did not execute on the ADS GUI thread.",
                execution_state="not_started",
                meta=self._base_meta(timing_ms={"queue": queue_ms, "execution": 0, "total": queue_ms}),
            )
            self._write_response(state.socket, response)
            return
        if queue_ms > request.deadline_ms:
            response = error_response(
                request_id=request.request_id,
                operation=request.operation,
                code="DEADLINE_EXCEEDED",
                message="request deadline elapsed before the GUI handler started.",
                execution_state="not_started",
                meta=self._base_meta(timing_ms={"queue": queue_ms, "execution": 0, "total": queue_ms}),
            )
            self._write_response(state.socket, response)
            return

        self._active_handlers += 1
        self._max_active_handlers = max(self._max_active_handlers, self._active_handlers)
        self._request_count += 1
        try:
            data = self._run_fixed_handler(request)
        except BaseException as exc:
            completed_at = time.monotonic()
            timing = self._timing(pending.received_at, started_at, completed_at)
            response = error_response(
                request_id=request.request_id,
                operation=request.operation,
                code="HANDLER_ERROR",
                message=f"{type(exc).__name__}: {str(exc)[:256]}",
                execution_state="failed",
                meta=self._base_meta(timing_ms=timing),
            )
        else:
            completed_at = time.monotonic()
            timing = self._timing(pending.received_at, started_at, completed_at)
            if timing["total"] > request.deadline_ms:
                response = error_response(
                    request_id=request.request_id,
                    operation=request.operation,
                    code="DEADLINE_EXCEEDED",
                    message="GUI handler completed after the request deadline.",
                    execution_state="completion_unknown",
                    meta=self._base_meta(timing_ms=timing),
                )
            else:
                response = success_response(
                    request,
                    data=data,
                    meta=self._base_meta(timing_ms=timing),
                )
        finally:
            self._active_handlers -= 1
        self._write_response(state.socket, response)

    def _run_fixed_handler(self, request: ProbeRequest) -> dict[str, Any]:
        if request.operation == "probe.raise":
            raise ValueError("m1-00-intentional")
        if request.operation == "probe.sleep":
            time.sleep(request.payload["sleep_ms"] / 1_000.0)

        from keysight.ads import de
        from keysight.ads.de import app

        window = app.current_window()
        current_window: dict[str, Any] | None = None
        if window is not None:
            type_code = int(window.window_type)
            current_window = {
                "type_code": type_code,
                "type_name": _WINDOW_TYPE_NAMES.get(type_code, f"UNKNOWN_{type_code}"),
            }
        return {
            "is_pde_app": bool(de.is_pde_app()),
            "workspace_is_open": bool(de.workspace_is_open()),
            "current_window": current_window,
            "slot_thread_id": threading.get_ident(),
            "endpoint_gui_thread_id": self.gui_thread_id,
            "qt_thread_matches": QThread.currentThread() == self._application.thread(),
            "slept_ms": request.payload.get("sleep_ms", 0),
        }

    def _base_meta(self, *, timing_ms: dict[str, int]) -> dict[str, Any]:
        return {
            "timing_ms": timing_ms,
            "endpoint_gui_thread_id": self.gui_thread_id,
            "slot_thread_id": threading.get_ident(),
            "qt_thread_matches": QThread.currentThread() == self._application.thread(),
            "active_handlers": self._active_handlers,
            "max_active_handlers": self._max_active_handlers,
            "gui_concurrency": 1,
        }

    @staticmethod
    def _milliseconds(seconds: float) -> int:
        return max(0, int(round(seconds * 1_000)))

    @classmethod
    def _timing(cls, received_at: float, started_at: float, completed_at: float) -> dict[str, int]:
        return {
            "queue": cls._milliseconds(started_at - received_at),
            "execution": cls._milliseconds(completed_at - started_at),
            "total": cls._milliseconds(completed_at - received_at),
        }

    @staticmethod
    def _write_response(socket_object: QLocalSocket, response: dict[str, Any]) -> None:
        if socket_object.state() != QLocalSocket.ConnectedState:
            return
        socket_object.write(encode_response(response))
        socket_object.flush()
        socket_object.disconnectFromServer()

    def _forget_connection(self, connection_key: int) -> None:
        state = self._connections.pop(connection_key, None)
        if state is not None:
            state.socket.deleteLater()

    @Slot()
    def _stop_on_application_quit(self) -> None:
        self.stop()

    def stop(self) -> dict[str, Any]:
        """Stop listening, close owned connections, and remove the socket path."""

        if self._closed:
            return {"running": False, "already_stopped": True, "socket_path": self.socket_path}
        for state in tuple(self._connections.values()):
            state.socket.abort()
            state.socket.deleteLater()
        self._connections.clear()
        self._server.close()
        QLocalServer.removeServer(self.socket_path)
        try:
            self._application.aboutToQuit.disconnect(self._stop_on_application_quit)
        except (RuntimeError, TypeError):
            pass
        self._closed = True
        return {
            "running": False,
            "already_stopped": False,
            "socket_path": self.socket_path,
            "request_count": self._request_count,
            "max_active_handlers": self._max_active_handlers,
        }


_ENDPOINT: QtLocalProbeEndpoint | None = None


def start_endpoint(socket_path: str) -> dict[str, Any]:
    """Start one process-wide M1-00 endpoint from the ADS GUI thread."""

    global _ENDPOINT
    if _ENDPOINT is not None and _ENDPOINT.running:
        if _ENDPOINT.socket_path != socket_path:
            raise RuntimeError("another M1-00 endpoint is already running")
        status = _ENDPOINT.status()
        status["already_running"] = True
        return status
    _ENDPOINT = QtLocalProbeEndpoint(socket_path)
    status = _ENDPOINT.status()
    status["already_running"] = False
    return status


def endpoint_status() -> dict[str, Any]:
    """Return current endpoint state without starting it."""

    if _ENDPOINT is None:
        return {"running": False, "backend": "PySide2.QLocalServer+Qt.QueuedConnection"}
    return _ENDPOINT.status()


def stop_endpoint() -> dict[str, Any]:
    """Stop and release the process-wide M1-00 endpoint."""

    global _ENDPOINT
    if _ENDPOINT is None:
        return {"running": False, "already_stopped": True}
    endpoint = _ENDPOINT
    _ENDPOINT = None
    return endpoint.stop()


__all__ = [
    "QtLocalProbeEndpoint",
    "endpoint_status",
    "start_endpoint",
    "stop_endpoint",
]
