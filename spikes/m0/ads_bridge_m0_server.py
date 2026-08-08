"""Minimal, read-only ADS bridge server for the M0 lifecycle spike.

This module deliberately imports no Keysight package.  It proves the safe
listener, authentication, strict JSON envelope, fixed operation registry, and
clean lifecycle needed before M0-03 adds the ADS GUI main-thread dispatcher.

It is a spike, not the production package planned for M1.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import hmac
import json
import os
import re
import secrets
import socket
import threading
import time
from typing import Any, Callable, Final, Mapping, NoReturn
from uuid import UUID, uuid4

from .main_thread_dispatcher import (
    DispatcherClosedError,
    DispatcherDeadlineExceededError,
    DispatcherQueueFullError,
    DispatcherTaskError,
    DispatcherThreadViolationError,
    DispatcherUnavailableError,
    MainThreadDispatcher,
)


PROTOCOL: Final = "ads-bridge/1"
BRIDGE_VERSION: Final = "0.0.0+m0"
BIND_HOST: Final = "127.0.0.1"

MAX_REQUEST_LINE_BYTES: Final = 2_048
MAX_HEADER_BYTES: Final = 16_384
MAX_REQUEST_BYTES: Final = 65_536
MAX_RESPONSE_BYTES: Final = 524_288
MAX_JSON_DEPTH: Final = 12
MAX_INPUT_STRING_CODEPOINTS: Final = 16_384
MIN_DEADLINE_MS: Final = 100
MAX_DEADLINE_MS: Final = 30_000
MAX_SCHEMATIC_ITEMS: Final = 500
SOCKET_READ_TIMEOUT_SECONDS: Final = 2.0

_UUID_RE: Final = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_TOKEN_RE: Final = re.compile(r"^[A-Za-z0-9_-]{43,128}$")


class M0ServerError(RuntimeError):
    """Base exception for lifecycle failures."""


class ServerAlreadyRunningError(M0ServerError):
    """Raised when a different configuration tries to replace a live server."""


class ServerStopTimeoutError(M0ServerError):
    """Raised when the listener thread does not stop in the allowed time."""


class RequestValidationError(ValueError):
    """A request is invalid and must not reach an operation handler."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 400,
        layer: str = "protocol",
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.layer = layer
        self.details = dict(details or {})


class _DuplicateJsonKeyError(ValueError):
    pass


@dataclass(frozen=True)
class OperationDefinition:
    name: str
    risk: str
    default_deadline_ms: int
    dispatcher_required: bool


_OPERATIONS: Final[dict[str, OperationDefinition]] = {
    "health": OperationDefinition("health", "read", 3_000, True),
    "capabilities": OperationDefinition("capabilities", "read", 3_000, False),
    "session.inspect": OperationDefinition("session.inspect", "read", 5_000, True),
    "schematic.inspect_active": OperationDefinition(
        "schematic.inspect_active", "read", 15_000, True
    ),
}


@dataclass
class _Runtime:
    httpd: "_LoopbackHTTPServer"
    thread: threading.Thread
    token: str
    instance_id: str
    started_at: str


@dataclass(frozen=True)
class OperationFailure:
    """Internal non-raising failure returned by an ADS GUI callback."""

    code: str


_LIFECYCLE_LOCK: Final = threading.RLock()
_RUNTIME: _Runtime | None = None

HealthHandler = Callable[[], Mapping[str, Any]]
SessionHandler = Callable[[], Mapping[str, Any]]
SchematicHandler = Callable[[Mapping[str, Any]], Mapping[str, Any]]


def generate_token() -> str:
    """Return a base64url bearer token backed by 256 random bits."""

    return secrets.token_urlsafe(32)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _uid() -> int | None:
    try:
        return os.getuid()
    except AttributeError:
        return None


def _public_status(runtime: _Runtime, *, already_running: bool) -> dict[str, Any]:
    host, port = runtime.httpd.server_address[:2]
    return {
        "running": runtime.thread.is_alive(),
        "already_running": already_running,
        "host": host,
        "port": port,
        "server_instance_id": runtime.instance_id,
        "started_at": runtime.started_at,
        "thread_name": runtime.thread.name,
    }


def _validate_start_arguments(host: str, port: int, token: str) -> None:
    if host != BIND_HOST:
        raise ValueError("M0 server host must be the literal IPv4 loopback 127.0.0.1")
    if type(port) is not int or not 1_024 <= port <= 65_535:
        raise ValueError("M0 server port must be an integer in 1024..65535")
    if not isinstance(token, str) or _TOKEN_RE.fullmatch(token) is None:
        raise ValueError(
            "token must be a 43..128 character base64url secret; use generate_token()"
        )


def start_server(
    *,
    port: int,
    token: str,
    host: str = BIND_HOST,
    dispatcher: MainThreadDispatcher | None = None,
    health_handler: HealthHandler | None = None,
    session_handler: SessionHandler | None = None,
    schematic_handler: SchematicHandler | None = None,
) -> dict[str, Any]:
    """Start the single process-wide M0 listener.

    A second call with the exact same host, port, and token is idempotent.  A
    different configuration is rejected rather than replacing the live server.
    The token is never included in the returned status or in ``repr`` output.
    """

    _validate_start_arguments(host, port, token)
    installed_handlers = (health_handler, session_handler, schematic_handler)
    if dispatcher is None and any(item is not None for item in installed_handlers):
        raise ValueError("operation handlers require a dispatcher")
    if dispatcher is not None and health_handler is None:
        raise ValueError("a dispatcher installation requires the health_handler")
    for name, handler in (
        ("health_handler", health_handler),
        ("session_handler", session_handler),
        ("schematic_handler", schematic_handler),
    ):
        if handler is not None and not callable(handler):
            raise TypeError(f"{name} must be callable")

    global _RUNTIME
    with _LIFECYCLE_LOCK:
        if _RUNTIME is not None and _RUNTIME.thread.is_alive():
            running_host, running_port = _RUNTIME.httpd.server_address[:2]
            same_config = (
                running_host == host
                and running_port == port
                and hmac.compare_digest(_RUNTIME.token, token)
                and _RUNTIME.httpd.bridge_dispatcher is dispatcher
                and _RUNTIME.httpd.bridge_health_handler is health_handler
                and _RUNTIME.httpd.bridge_session_handler is session_handler
                and _RUNTIME.httpd.bridge_schematic_handler is schematic_handler
            )
            if not same_config:
                raise ServerAlreadyRunningError(
                    "an M0 server is already running with a different configuration"
                )
            return _public_status(_RUNTIME, already_running=True)

        if _RUNTIME is not None:
            _RUNTIME.httpd.server_close()
            _RUNTIME = None

        instance_id = str(uuid4())
        started_at = _utc_now()
        httpd = _LoopbackHTTPServer(
            (host, port),
            _M0RequestHandler,
            token=token,
            instance_id=instance_id,
            started_at=started_at,
            dispatcher=dispatcher,
            health_handler=health_handler,
            session_handler=session_handler,
            schematic_handler=schematic_handler,
        )
        thread = threading.Thread(
            target=httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            name="ads-bridge-m0-server",
            daemon=True,
        )
        runtime = _Runtime(
            httpd=httpd,
            thread=thread,
            token=token,
            instance_id=instance_id,
            started_at=started_at,
        )
        _RUNTIME = runtime
        thread.start()
        return _public_status(runtime, already_running=False)


def server_status() -> dict[str, Any]:
    """Return listener metadata without exposing the bearer token."""

    with _LIFECYCLE_LOCK:
        if _RUNTIME is None:
            return {"running": False}
        return _public_status(_RUNTIME, already_running=False)


def stop_server(*, timeout: float = 5.0) -> dict[str, Any]:
    """Stop the listener and wait for its background thread to exit."""

    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ValueError("timeout must be a positive number")

    global _RUNTIME
    with _LIFECYCLE_LOCK:
        runtime = _RUNTIME
        if runtime is None:
            return {"running": False, "already_stopped": True}

    runtime.httpd.shutdown()
    runtime.httpd.server_close()
    runtime.thread.join(float(timeout))
    if runtime.thread.is_alive():
        raise ServerStopTimeoutError("M0 server thread did not stop before timeout")

    with _LIFECYCLE_LOCK:
        if _RUNTIME is runtime:
            _RUNTIME = None
    return {
        "running": False,
        "already_stopped": False,
        "server_instance_id": runtime.instance_id,
    }


class _LoopbackHTTPServer(HTTPServer):
    allow_reuse_address = False
    request_queue_size = 8

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[BaseHTTPRequestHandler],
        *,
        token: str,
        instance_id: str,
        started_at: str,
        dispatcher: MainThreadDispatcher | None,
        health_handler: HealthHandler | None,
        session_handler: SessionHandler | None,
        schematic_handler: SchematicHandler | None,
    ) -> None:
        if server_address[0] != BIND_HOST:
            raise ValueError("refusing to bind an M0 server outside IPv4 loopback")
        self.bridge_token = token
        self.bridge_instance_id = instance_id
        self.bridge_started_at = started_at
        self.bridge_dispatcher = dispatcher
        self.bridge_health_handler = health_handler
        self.bridge_session_handler = session_handler
        self.bridge_schematic_handler = schematic_handler
        super().__init__(server_address, handler_class, bind_and_activate=True)
        bound_host = self.socket.getsockname()[0]
        if bound_host != BIND_HOST:
            self.server_close()
            raise M0ServerError(f"unexpected listener address: {bound_host}")


class _M0RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ads-bridge-m0"
    sys_version = ""

    @property
    def bridge_server(self) -> _LoopbackHTTPServer:
        return self.server  # type: ignore[return-value]

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(SOCKET_READ_TIMEOUT_SECONDS)

    def log_message(self, format: str, *args: object) -> None:
        # The spike intentionally avoids logging headers, payloads, data, or
        # exception strings.  Structured audit logging is deferred to M1.
        return

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._method_not_allowed()

    def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._method_not_allowed()

    def do_PUT(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._method_not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._method_not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._method_not_allowed()

    def do_OPTIONS(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self._method_not_allowed()

    def _method_not_allowed(self) -> None:
        self._write_error(
            405,
            code="INVALID_REQUEST",
            layer="protocol",
            message="Only POST /rpc is allowed.",
            authenticated=False,
            headers={"Allow": "POST"},
        )

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        received_wall = _utc_now()
        received_mono = time.monotonic()
        authenticated = False
        request: dict[str, Any] | None = None

        try:
            self._validate_http_shape()
            authenticated = self._authenticate()
            body = self._read_body()
            request = _parse_and_validate_request(body, self.bridge_server.bridge_instance_id)

            elapsed_ms = int((time.monotonic() - received_mono) * 1_000)
            if elapsed_ms >= request["deadline_ms"]:
                raise RequestValidationError(
                    "DEADLINE_EXCEEDED",
                    "The request deadline expired before operation execution.",
                    http_status=408,
                    layer="queue",
                    details={"phase": "validation"},
                )

            if request["operation"] == "capabilities":
                data = self._capabilities_data()
                envelope = self._response_envelope(
                    request=request,
                    ok=True,
                    data=data,
                    error=None,
                    received_at=received_wall,
                    started_mono=received_mono,
                    execution_state="completed",
                )
                self._write_json(200, envelope)
                return

            operation = request["operation"]
            handler: Callable[[], Mapping[str, Any]] | None
            if operation == "health":
                handler = self.bridge_server.bridge_health_handler
            elif operation == "session.inspect":
                handler = self.bridge_server.bridge_session_handler
            elif operation == "schematic.inspect_active":
                schematic_handler = self.bridge_server.bridge_schematic_handler
                handler = (
                    None
                    if schematic_handler is None
                    else lambda: schematic_handler(request["payload"])
                )
            else:
                handler = None
            if handler is not None:
                self._execute_dispatched(
                    request,
                    handler=handler,
                    received_at=received_wall,
                    started_mono=received_mono,
                )
                return

            self._write_operation_error(
                request,
                http_status=503,
                code="DISPATCHER_UNAVAILABLE",
                layer="dispatcher",
                message="The ADS GUI main-thread dispatcher is not installed in M0-02.",
                received_at=received_wall,
                started_mono=received_mono,
            )
        except RequestValidationError as exc:
            self._write_error(
                exc.http_status,
                code=exc.code,
                layer=exc.layer,
                message=exc.message,
                details=exc.details,
                authenticated=authenticated,
                request=request,
                received_at=received_wall,
                started_mono=received_mono,
            )
        except (ConnectionError, socket.timeout, UnicodeError):
            self.close_connection = True
        except Exception:
            self._write_error(
                500,
                code="INTERNAL_ERROR",
                layer="server",
                message="The M0 server encountered an internal error.",
                authenticated=authenticated,
                request=request,
                received_at=received_wall,
                started_mono=received_mono,
            )

    def _validate_http_shape(self) -> None:
        if len(self.raw_requestline) > MAX_REQUEST_LINE_BYTES:
            raise RequestValidationError(
                "INVALID_REQUEST", "HTTP request line exceeds the M0 limit."
            )
        if self.path != "/rpc":
            raise RequestValidationError(
                "INVALID_REQUEST", "Unknown RPC path.", http_status=404
            )

        header_bytes = sum(
            len(name.encode("utf-8")) + len(value.encode("utf-8")) + 4
            for name, value in self.headers.items()
        )
        if header_bytes > MAX_HEADER_BYTES:
            raise RequestValidationError(
                "INVALID_REQUEST", "HTTP headers exceed the M0 limit."
            )
        if self.headers.get("Transfer-Encoding") is not None:
            raise RequestValidationError(
                "INVALID_REQUEST", "Chunked transfer encoding is not accepted."
            )
        if self.headers.get("Content-Encoding") not in (None, ""):
            raise RequestValidationError(
                "UNSUPPORTED_MEDIA_TYPE",
                "Compressed request bodies are not accepted.",
                http_status=415,
            )

        content_type = self.headers.get("Content-Type", "")
        media_type, separator, parameters = content_type.partition(";")
        if media_type.strip().lower() != "application/json":
            raise RequestValidationError(
                "UNSUPPORTED_MEDIA_TYPE",
                "Content-Type must be application/json.",
                http_status=415,
            )
        if separator and parameters.strip().lower() not in ("charset=utf-8", "charset=\"utf-8\""):
            raise RequestValidationError(
                "UNSUPPORTED_MEDIA_TYPE",
                "Only UTF-8 JSON is accepted.",
                http_status=415,
            )

        content_length = self.headers.get("Content-Length")
        if content_length is None:
            raise RequestValidationError(
                "INVALID_REQUEST", "Content-Length is required."
            )
        try:
            length = int(content_length, 10)
        except ValueError as exc:
            raise RequestValidationError(
                "INVALID_REQUEST", "Content-Length must be a decimal integer."
            ) from exc
        if length < 0:
            raise RequestValidationError(
                "INVALID_REQUEST", "Content-Length must not be negative."
            )
        if length > MAX_REQUEST_BYTES:
            raise RequestValidationError(
                "PAYLOAD_TOO_LARGE",
                "Request body exceeds 65536 bytes.",
                http_status=413,
            )

    def _authenticate(self) -> bool:
        value = self.headers.get("Authorization", "")
        scheme, separator, supplied = value.partition(" ")
        valid = (
            separator == " "
            and scheme == "Bearer"
            and supplied != ""
            and " " not in supplied
            and _TOKEN_RE.fullmatch(supplied) is not None
            and hmac.compare_digest(supplied, self.bridge_server.bridge_token)
        )
        if not valid:
            raise RequestValidationError(
                "UNAUTHORIZED",
                "Authentication failed.",
                http_status=401,
                layer="auth",
            )
        return True

    def _read_body(self) -> bytes:
        length = int(self.headers["Content-Length"], 10)
        body = self.rfile.read(length)
        if len(body) != length:
            raise ConnectionError("request body ended before Content-Length")
        return body

    def _capabilities_data(self) -> dict[str, Any]:
        dispatcher_probe: dict[str, Any]
        if self.bridge_server.bridge_dispatcher is None:
            dispatcher_probe = {
                "available": False,
                "backend": None,
                "private_api": None,
                "max_pending_requests": 0,
                "gui_concurrency": 0,
            }
        else:
            dispatcher_probe = self.bridge_server.bridge_dispatcher.probe()
        handler_availability = {
            "health": self.bridge_server.bridge_health_handler is not None,
            "session.inspect": self.bridge_server.bridge_session_handler is not None,
            "schematic.inspect_active": (
                self.bridge_server.bridge_schematic_handler is not None
            ),
        }
        return {
            "protocols": [PROTOCOL],
            "operations": [
                {
                    "name": definition.name,
                    "risk": definition.risk,
                    "available": (
                        not definition.dispatcher_required
                        or (
                            dispatcher_probe["available"] is True
                            and handler_availability.get(definition.name, False)
                        )
                    ),
                    "default_deadline_ms": definition.default_deadline_ms,
                }
                for definition in _OPERATIONS.values()
            ],
            "limits": {
                "max_request_bytes": MAX_REQUEST_BYTES,
                "max_response_bytes": MAX_RESPONSE_BYTES,
                "min_deadline_ms": MIN_DEADLINE_MS,
                "max_deadline_ms": MAX_DEADLINE_MS,
                "max_pending_requests": dispatcher_probe["max_pending_requests"],
                "gui_concurrency": dispatcher_probe["gui_concurrency"],
            },
            "security": {
                "loopback_only": True,
                "bearer_token_required": True,
                "raw_python": False,
                "raw_ael": False,
                "write_operations": False,
            },
            "dispatcher": {
                "available": dispatcher_probe["available"],
                "backend": dispatcher_probe["backend"],
                "private_api": dispatcher_probe["private_api"],
            },
        }

    def _execute_dispatched(
        self,
        request: dict[str, Any],
        *,
        handler: Callable[[], Mapping[str, Any]],
        received_at: str,
        started_mono: float,
    ) -> None:
        dispatcher = self.bridge_server.bridge_dispatcher
        if dispatcher is None:
            self._write_operation_error(
                request,
                http_status=503,
                code="DISPATCHER_UNAVAILABLE",
                layer="dispatcher",
                message="The ADS GUI main-thread dispatcher is not installed.",
                received_at=received_at,
                started_mono=started_mono,
            )
            return

        elapsed_ms = max(0, int((time.monotonic() - started_mono) * 1_000))
        remaining_ms = request["deadline_ms"] - elapsed_ms
        if remaining_ms <= 0:
            self._write_operation_error(
                request,
                http_status=408,
                code="DEADLINE_EXCEEDED",
                layer="queue",
                message="The request deadline expired before dispatcher submission.",
                received_at=received_at,
                started_mono=started_mono,
                details={"phase": "queue"},
            )
            return
        try:
            outcome = dispatcher.dispatch(handler, deadline_ms=remaining_ms)
        except DispatcherQueueFullError:
            self._write_operation_error(
                request,
                http_status=429,
                code="QUEUE_FULL",
                layer="queue",
                message="The ADS GUI dispatcher queue is full.",
                received_at=received_at,
                started_mono=started_mono,
            )
            return
        except DispatcherDeadlineExceededError as exc:
            self._write_operation_error(
                request,
                http_status=408,
                code="DEADLINE_EXCEEDED",
                layer="queue" if exc.phase == "queue" else "dispatcher",
                message="The request deadline expired in the ADS GUI dispatcher.",
                received_at=received_at,
                started_mono=started_mono,
                details={"phase": exc.phase},
                execution_state=exc.execution_state,
            )
            return
        except DispatcherTaskError as exc:
            if (
                request["operation"] == "schematic.inspect_active"
                and exc.exception_type == "NoActiveSchematicError"
            ):
                self._write_operation_error(
                    request,
                    http_status=409,
                    code="NO_ACTIVE_SCHEMATIC",
                    layer="ads",
                    message="The current ADS window is not an active schematic.",
                    received_at=received_at,
                    started_mono=started_mono,
                    execution_state="completed",
                )
                return
            self._write_operation_error(
                request,
                http_status=500,
                code="ADS_API_ERROR",
                layer="ads",
                message="The fixed read-only ADS operation failed.",
                received_at=received_at,
                started_mono=started_mono,
                details={
                    "exception_type": exc.exception_type,
                    "safe_message": exc.safe_message,
                },
                execution_state="completed",
            )
            return
        except (
            DispatcherClosedError,
            DispatcherThreadViolationError,
            DispatcherUnavailableError,
        ):
            self._write_operation_error(
                request,
                http_status=503,
                code="DISPATCHER_UNAVAILABLE",
                layer="dispatcher",
                message="The ADS GUI main-thread dispatcher is unavailable.",
                received_at=received_at,
                started_mono=started_mono,
            )
            return

        if isinstance(outcome.value, OperationFailure):
            if (
                request["operation"] == "schematic.inspect_active"
                and outcome.value.code == "NO_ACTIVE_SCHEMATIC"
            ):
                self._write_operation_error(
                    request,
                    http_status=409,
                    code="NO_ACTIVE_SCHEMATIC",
                    layer="ads",
                    message="The ADS session does not identify one active schematic.",
                    received_at=received_at,
                    started_mono=started_mono,
                    execution_state="completed",
                )
                return
            self._write_operation_error(
                request,
                http_status=500,
                code="INTERNAL_ERROR",
                layer="server",
                message="The read-only handler returned an unknown failure result.",
                received_at=received_at,
                started_mono=started_mono,
                execution_state="completed",
            )
            return
        if not isinstance(outcome.value, Mapping):
            self._write_operation_error(
                request,
                http_status=500,
                code="INTERNAL_ERROR",
                layer="server",
                message="The read-only handler returned an invalid result.",
                received_at=received_at,
                started_mono=started_mono,
                execution_state="completed",
            )
            return
        data = dict(outcome.value)
        ads_version: str | None = None
        if request["operation"] == "health":
            data["server"] = {
                "instance_id": self.bridge_server.bridge_instance_id,
                "started_at": self.bridge_server.bridge_started_at,
                "bind_host": self.bridge_server.server_address[0],
                "bind_port": self.bridge_server.server_address[1],
            }
            probe = dispatcher.probe()
            data["dispatcher"] = {
                "available": probe["available"],
                "backend": probe["backend"],
                "private_api": probe["private_api"],
            }
            ads = data.get("ads")
            if isinstance(ads, Mapping) and isinstance(ads.get("version"), str):
                ads_version = ads["version"]
        envelope = self._response_envelope(
            request=request,
            ok=True,
            data=data,
            error=None,
            received_at=received_at,
            started_mono=started_mono,
            execution_state="completed",
            queue_ms=outcome.queue_ms,
            execution_ms=outcome.execution_ms,
            ads_version=ads_version,
        )
        self._write_json(200, envelope)

    def _write_operation_error(
        self,
        request: dict[str, Any],
        *,
        http_status: int,
        code: str,
        layer: str,
        message: str,
        received_at: str,
        started_mono: float,
        details: Mapping[str, Any] | None = None,
        execution_state: str = "not_started",
    ) -> None:
        error = {
            "layer": layer,
            "code": code,
            "message": message,
            "retryable": code in {"DISPATCHER_UNAVAILABLE", "QUEUE_FULL"},
            "details": dict(details or {}),
        }
        envelope = self._response_envelope(
            request=request,
            ok=False,
            data=None,
            error=error,
            received_at=received_at,
            started_mono=started_mono,
            execution_state=execution_state,
        )
        self._write_json(http_status, envelope)

    def _write_error(
        self,
        http_status: int,
        *,
        code: str,
        layer: str,
        message: str,
        authenticated: bool,
        details: Mapping[str, Any] | None = None,
        request: dict[str, Any] | None = None,
        received_at: str | None = None,
        started_mono: float | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        if authenticated:
            error = {
                "layer": layer,
                "code": code,
                "message": message[:2_048],
                "retryable": code in {"QUEUE_FULL", "DISPATCHER_UNAVAILABLE"},
                "details": dict(details or {}),
            }
            envelope = self._response_envelope(
                request=request,
                ok=False,
                data=None,
                error=error,
                received_at=received_at or _utc_now(),
                started_mono=started_mono or time.monotonic(),
                execution_state="not_started",
            )
        else:
            # Do not expose PID, UID, version, instance ID, or operation parsing
            # results to an unauthenticated caller.
            envelope = {
                "protocol": PROTOCOL,
                "request_id": None,
                "operation": None,
                "ok": False,
                "status": "failed",
                "data": None,
                "error": {
                    "layer": layer,
                    "code": code,
                    "message": message[:2_048],
                    "retryable": False,
                    "details": {},
                },
                "warnings": [],
                "meta": {
                    "server_instance_id": None,
                    "bridge_version": None,
                    "ads_version": None,
                    "pid": None,
                    "uid": None,
                    "received_at": None,
                    "completed_at": _utc_now(),
                    "timing_ms": {"queue": 0, "execution": 0, "total": 0},
                    "execution_state": "not_started",
                    "replayed": False,
                },
            }
        self._write_json(http_status, envelope, headers=headers)

    def _response_envelope(
        self,
        *,
        request: dict[str, Any] | None,
        ok: bool,
        data: dict[str, Any] | None,
        error: dict[str, Any] | None,
        received_at: str,
        started_mono: float,
        execution_state: str,
        queue_ms: int = 0,
        execution_ms: int = 0,
        ads_version: str | None = None,
    ) -> dict[str, Any]:
        total_ms = max(0, int((time.monotonic() - started_mono) * 1_000))
        return {
            "protocol": PROTOCOL,
            "request_id": request.get("request_id") if request else None,
            "operation": request.get("operation") if request else None,
            "ok": ok,
            "status": "succeeded" if ok else "failed",
            "data": data,
            "error": error,
            "warnings": [],
            "meta": {
                "server_instance_id": self.bridge_server.bridge_instance_id,
                "bridge_version": BRIDGE_VERSION,
                "ads_version": ads_version,
                "pid": os.getpid(),
                "uid": _uid(),
                "received_at": received_at,
                "completed_at": _utc_now(),
                "timing_ms": {
                    "queue": queue_ms,
                    "execution": execution_ms,
                    "total": total_ms,
                },
                "execution_state": execution_state,
                "replayed": False,
            },
        }

    def _write_json(
        self,
        http_status: int,
        envelope: dict[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        body = json.dumps(
            envelope,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(body) > MAX_RESPONSE_BYTES:
            body = json.dumps(
                {
                    "protocol": PROTOCOL,
                    "request_id": envelope.get("request_id"),
                    "operation": envelope.get("operation"),
                    "ok": False,
                    "status": "failed",
                    "data": None,
                    "error": {
                        "layer": "server",
                        "code": "RESPONSE_TOO_LARGE",
                        "message": "Response body exceeds 524288 bytes.",
                        "retryable": False,
                        "details": {},
                    },
                    "warnings": [],
                    "meta": envelope.get("meta"),
                },
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
            http_status = 500

        self.send_response(http_status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.wfile.flush()
        self.close_connection = True


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJsonKeyError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> NoReturn:
    raise ValueError(f"non-finite JSON number: {value}")


def _validate_json_limits(value: Any, *, depth: int = 1) -> None:
    if depth > MAX_JSON_DEPTH:
        raise RequestValidationError(
            "INVALID_REQUEST", "JSON nesting exceeds 12 levels."
        )
    if isinstance(value, str):
        if len(value) > MAX_INPUT_STRING_CODEPOINTS:
            raise RequestValidationError(
                "INVALID_REQUEST", "An input string exceeds 16384 code points."
            )
        return
    if isinstance(value, dict):
        for key, child in value.items():
            _validate_json_limits(key, depth=depth + 1)
            _validate_json_limits(child, depth=depth + 1)
        return
    if isinstance(value, list):
        for child in value:
            _validate_json_limits(child, depth=depth + 1)


def _require_exact_keys(value: dict[str, Any], expected: set[str], *, field: str) -> None:
    actual = set(value)
    if actual != expected:
        raise RequestValidationError(
            "INVALID_REQUEST",
            f"{field} has invalid fields.",
            details={"field": field, "expected": sorted(expected)},
        )


def _is_canonical_uuid(value: Any) -> bool:
    if not isinstance(value, str) or _UUID_RE.fullmatch(value) is None:
        return False
    try:
        UUID(value)
    except ValueError:
        return False
    return True


def _parse_and_validate_request(body: bytes, server_instance_id: str) -> dict[str, Any]:
    try:
        text = body.decode("utf-8", errors="strict")
        value = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (UnicodeError, json.JSONDecodeError, _DuplicateJsonKeyError, ValueError) as exc:
        raise RequestValidationError(
            "INVALID_JSON", "Request body is not strict UTF-8 JSON."
        ) from exc

    _validate_json_limits(value)
    if not isinstance(value, dict):
        raise RequestValidationError("INVALID_REQUEST", "Request must be a JSON object.")

    _require_exact_keys(
        value,
        {"protocol", "request_id", "operation", "risk", "deadline_ms", "target", "payload"},
        field="request",
    )

    if value["protocol"] != PROTOCOL:
        raise RequestValidationError(
            "UNSUPPORTED_PROTOCOL", f"protocol must be {PROTOCOL}."
        )
    if not _is_canonical_uuid(value["request_id"]):
        raise RequestValidationError(
            "INVALID_REQUEST", "request_id must be a canonical UUID."
        )

    operation = value["operation"]
    if not isinstance(operation, str) or operation not in _OPERATIONS:
        raise RequestValidationError(
            "OPERATION_NOT_ALLOWED",
            "operation is not in the M0 read-only registry.",
            layer="policy",
        )
    if value["risk"] != _OPERATIONS[operation].risk:
        raise RequestValidationError(
            "RISK_MISMATCH",
            "risk does not match the server operation registry.",
            layer="policy",
        )

    deadline_ms = value["deadline_ms"]
    if type(deadline_ms) is not int or not MIN_DEADLINE_MS <= deadline_ms <= MAX_DEADLINE_MS:
        raise RequestValidationError(
            "DEADLINE_OUT_OF_RANGE", "deadline_ms must be an integer in 100..30000."
        )

    target = value["target"]
    if not isinstance(target, dict):
        raise RequestValidationError("INVALID_REQUEST", "target must be an object.")
    if not set(target).issubset({"server_instance_id"}):
        raise RequestValidationError("INVALID_REQUEST", "target has invalid fields.")
    expected_instance_id = target.get("server_instance_id")
    if expected_instance_id is not None:
        if not _is_canonical_uuid(expected_instance_id):
            raise RequestValidationError(
                "INVALID_REQUEST", "target.server_instance_id must be a canonical UUID."
            )
        if not hmac.compare_digest(expected_instance_id.lower(), server_instance_id.lower()):
            raise RequestValidationError(
                "TARGET_MISMATCH",
                "The target server instance is no longer active.",
                http_status=409,
                layer="policy",
            )

    payload = value["payload"]
    if not isinstance(payload, dict):
        raise RequestValidationError("INVALID_REQUEST", "payload must be an object.")
    if operation in {"health", "capabilities", "session.inspect"}:
        _require_exact_keys(payload, set(), field="payload")
    else:
        _require_exact_keys(
            payload,
            {"max_items_per_section", "include_parameter_values"},
            field="payload",
        )
        max_items = payload["max_items_per_section"]
        if type(max_items) is not int or not 1 <= max_items <= MAX_SCHEMATIC_ITEMS:
            raise RequestValidationError(
                "INVALID_REQUEST", "max_items_per_section must be an integer in 1..500."
            )
        if type(payload["include_parameter_values"]) is not bool:
            raise RequestValidationError(
                "INVALID_REQUEST", "include_parameter_values must be a boolean."
            )

    return value


__all__ = [
    "BIND_HOST",
    "BRIDGE_VERSION",
    "M0ServerError",
    "PROTOCOL",
    "ServerAlreadyRunningError",
    "ServerStopTimeoutError",
    "generate_token",
    "server_status",
    "start_server",
    "stop_server",
]
