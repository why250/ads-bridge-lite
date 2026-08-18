"""Strict local Unix-socket client for one ADS bridge endpoint."""

from __future__ import annotations

import json
import math
import os
import socket
import stat
import struct
from collections.abc import Mapping
from pathlib import Path
from typing import Final, NoReturn, cast

from ads_bridge._json import JSONValue
from ads_bridge.operations import DEFAULT_OPERATION_REGISTRY, RAW_DEMO_OPERATION_REGISTRY, OperationRegistry
from ads_bridge.protocol import MAX_RESPONSE_BYTES, RequestEnvelope, encode_request
from ads_bridge.results import ExecutionResult, ResultValidationError
from ads_bridge.ssh import LOOPBACK_IPV4

DEFAULT_LOCAL_TIMEOUT_SECONDS: Final = 30.0
MAX_LOCAL_TIMEOUT_SECONDS: Final = 300.0
MAX_LOCAL_SOCKET_PATH_BYTES: Final = 100
_RECEIVE_CHUNK_BYTES: Final = 65_536


class EndpointUnavailableError(ConnectionError):
    """The configured ADS-local endpoint is absent, stale, unsafe, or unreachable."""


class ResponseProtocolError(RuntimeError):
    """The endpoint returned bytes outside the formal response contract."""


class _DuplicateResponseKeyError(ValueError):
    pass


def _reject_non_finite(_value: str) -> NoReturn:
    raise ValueError("non-finite JSON number")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateResponseKeyError("duplicate JSON object key")
        result[key] = value
    return result


def _validate_socket_path_syntax(socket_path: str) -> str:
    if not isinstance(socket_path, str) or not socket_path.startswith("/"):
        raise ValueError("socket_path must be an absolute Unix path")
    if len(os.fsencode(socket_path)) > MAX_LOCAL_SOCKET_PATH_BYTES:
        raise ValueError("socket_path is too long for the portable Unix-domain socket bound")
    return socket_path


def _validate_local_endpoint(socket_path: str) -> tuple[int, int]:
    """Validate the endpoint and return the current UID and Unix address family."""

    getuid = getattr(os, "getuid", None)
    address_family_value: object = getattr(socket, "AF_UNIX", None)
    if getuid is None or not isinstance(address_family_value, int) or isinstance(address_family_value, bool):
        raise EndpointUnavailableError("ADS local Unix sockets are unsupported on this host")
    current_uid_value: object = getuid()
    if type(current_uid_value) is not int or current_uid_value < 0:
        raise EndpointUnavailableError("ADS local endpoint user identity is unavailable")
    current_uid = current_uid_value
    parent = Path(socket_path).parent
    try:
        parent_metadata = os.lstat(parent)
        socket_metadata = os.lstat(socket_path)
    except OSError as exc:
        raise EndpointUnavailableError("ADS local endpoint is unavailable or stale") from exc
    parent_is_private = (
        stat.S_ISDIR(parent_metadata.st_mode)
        and parent_metadata.st_uid == current_uid
        and stat.S_IMODE(parent_metadata.st_mode) & 0o077 == 0
    )
    socket_is_private = (
        stat.S_ISSOCK(socket_metadata.st_mode)
        and socket_metadata.st_uid == current_uid
        and stat.S_IMODE(socket_metadata.st_mode) == 0o600
    )
    if not parent_is_private or not socket_is_private:
        raise EndpointUnavailableError("ADS local endpoint ownership, type, or permissions are unsafe")
    return current_uid, int(address_family_value)


def _validate_peer_credentials(connection: socket.socket, expected_uid: int) -> None:
    peer_credentials = getattr(socket, "SO_PEERCRED", None)
    if peer_credentials is None:
        return
    credential_size = struct.calcsize("3i")
    raw_credentials = connection.getsockopt(socket.SOL_SOCKET, peer_credentials, credential_size)
    if not isinstance(raw_credentials, bytes) or len(raw_credentials) != credential_size:
        raise EndpointUnavailableError("ADS local endpoint peer credentials are unavailable")
    _pid, peer_uid, _gid = struct.unpack("3i", raw_credentials)
    if peer_uid != expected_uid:
        raise EndpointUnavailableError("ADS local endpoint belongs to another user")


def _read_response_frame(connection: socket.socket) -> bytes:
    buffer = bytearray()
    while True:
        chunk = connection.recv(min(_RECEIVE_CHUNK_BYTES, MAX_RESPONSE_BYTES + 1 - len(buffer)))
        if not chunk:
            raise ResponseProtocolError("endpoint closed before returning a complete response frame")
        buffer.extend(chunk)
        newline_index = buffer.find(b"\n")
        if newline_index < 0:
            if len(buffer) > MAX_RESPONSE_BYTES:
                raise ResponseProtocolError("endpoint response exceeds the byte limit")
            continue
        if newline_index > MAX_RESPONSE_BYTES:
            raise ResponseProtocolError("endpoint response exceeds the byte limit")
        if buffer[newline_index + 1 :]:
            raise ResponseProtocolError("endpoint returned more than one response frame")
        return bytes(buffer[:newline_index])


def _decode_response_frame(raw: bytes) -> ExecutionResult:
    try:
        text = raw.decode("utf-8", errors="strict")
        value: object = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, _DuplicateResponseKeyError, ValueError) as exc:
        raise ResponseProtocolError("endpoint response is not strict UTF-8 JSON") from exc
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ResponseProtocolError("endpoint response must be a JSON object")
    try:
        return ExecutionResult.from_dict(cast(Mapping[str, object], value))
    except (ResultValidationError, TypeError, ValueError) as exc:
        raise ResponseProtocolError("endpoint response violates the formal result schema") from exc


def _validate_response_identity(response: ExecutionResult, request: RequestEnvelope) -> None:
    if response.request_id != request.request_id or response.operation != request.operation:
        raise ResponseProtocolError("endpoint response identity does not match the request")


class AdsClient:
    """Perform strict synchronous calls to one ADS-local Unix socket endpoint."""

    def __init__(self, socket_path: str, *, timeout_seconds: float = DEFAULT_LOCAL_TIMEOUT_SECONDS) -> None:
        """Initialize a local client without connecting or creating side effects."""

        self._socket_path = _validate_socket_path_syntax(socket_path)
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not math.isfinite(float(timeout_seconds))
            or not 0 < float(timeout_seconds) <= MAX_LOCAL_TIMEOUT_SECONDS
        ):
            raise ValueError(f"timeout_seconds must be in 0..{MAX_LOCAL_TIMEOUT_SECONDS}")
        self._timeout_seconds = float(timeout_seconds)

    @classmethod
    def local(
        cls,
        socket_path: str,
        *,
        timeout_seconds: float = DEFAULT_LOCAL_TIMEOUT_SECONDS,
    ) -> AdsClient:
        """Create a client for an explicit ADS-local user-only Unix socket."""

        return cls(socket_path, timeout_seconds=timeout_seconds)

    @property
    def socket_path(self) -> str:
        """Return the explicit local endpoint path without probing it."""

        return self._socket_path

    @property
    def timeout_seconds(self) -> float:
        """Return the transport timeout applied to connect, send, and receive."""

        return self._timeout_seconds

    def call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Send one fixed-registry operation with bounded inputs and optional identity."""

        return self._call(
            operation,
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=DEFAULT_OPERATION_REGISTRY,
        )

    def call_sdk_operation(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Transport one operation for the typed SDK facade.

        Application callers should prefer ``AdsSdk``; this method exists so typed
        facades can share the strict local transport without exposing a registry.
        """

        from ads_bridge.parameter_handler import TYPED_PARAMETER_OPERATION_REGISTRY

        return self._call(
            operation,
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=TYPED_PARAMETER_OPERATION_REGISTRY,
        )

    def execute_python_raw_demo(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Explicitly execute arbitrary Python on an opt-in D0 raw-demo endpoint."""

        return self.execute_python(source, deadline_ms=deadline_ms, request_id=request_id)

    def execute_python(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute Python through an explicitly enabled raw endpoint."""

        return self._call(
            "script.execute",
            payload={"language": "python", "source": source},
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=RAW_DEMO_OPERATION_REGISTRY,
        )

    def execute_ael(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute AEL in the fixed CmdOp context of an enabled raw endpoint."""

        return self.execute_script("ael", source, deadline_ms=deadline_ms, request_id=request_id)

    def execute_script(
        self,
        language: str,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute Python or AEL through an explicitly enabled raw endpoint."""

        return self._call(
            "script.execute",
            payload={"language": language, "source": source},
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=RAW_DEMO_OPERATION_REGISTRY,
        )

    def _call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None,
        deadline_ms: int | None,
        request_id: str | None,
        registry: OperationRegistry,
    ) -> ExecutionResult:
        request, frame = encode_request(
            operation,
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=registry,
        )
        expected_uid, address_family = _validate_local_endpoint(self._socket_path)
        try:
            with socket.socket(address_family, socket.SOCK_STREAM) as connection:
                connection.settimeout(self._timeout_seconds)
                connection.connect(self._socket_path)
                _validate_peer_credentials(connection, expected_uid)
                connection.sendall(frame)
                raw_response = _read_response_frame(connection)
        except EndpointUnavailableError:
            raise
        except OSError as exc:
            raise EndpointUnavailableError("ADS local endpoint is unavailable or stale") from exc
        response = _decode_response_frame(raw_response)
        _validate_response_identity(response, request)
        return response


class ForwardedAdsClient:
    """Strict protocol client for an already-verified loopback SSH forwarding."""

    def __init__(self, local_port: int, *, timeout_seconds: float = DEFAULT_LOCAL_TIMEOUT_SECONDS) -> None:
        """Validate a fixed loopback port without connecting or inspecting state."""

        if type(local_port) is not int or not 1 <= local_port <= 65535:
            raise ValueError("local_port must be an integer in 1..65535")
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not math.isfinite(float(timeout_seconds))
            or not 0 < float(timeout_seconds) <= MAX_LOCAL_TIMEOUT_SECONDS
        ):
            raise ValueError(f"timeout_seconds must be in 0..{MAX_LOCAL_TIMEOUT_SECONDS}")
        self._local_port = local_port
        self._timeout_seconds = float(timeout_seconds)

    @property
    def local_endpoint(self) -> tuple[str, int]:
        """Return the only TCP endpoint this client can contact."""

        return (LOOPBACK_IPV4, self._local_port)

    @property
    def timeout_seconds(self) -> float:
        """Return the transport timeout applied to connect, send, and receive."""

        return self._timeout_seconds

    def call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Send one formal request through an existing loopback-only forwarding."""

        return self._call(
            operation,
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=DEFAULT_OPERATION_REGISTRY,
        )

    def call_sdk_operation(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Transport one operation for the typed SDK facade over forwarding."""

        from ads_bridge.parameter_handler import TYPED_PARAMETER_OPERATION_REGISTRY

        return self._call(
            operation,
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=TYPED_PARAMETER_OPERATION_REGISTRY,
        )

    def execute_python_raw_demo(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Explicitly execute arbitrary Python through an opt-in D0 raw-demo forwarding."""

        return self.execute_python(source, deadline_ms=deadline_ms, request_id=request_id)

    def execute_python(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute Python through an explicitly enabled raw forwarding."""

        return self._call(
            "script.execute",
            payload={"language": "python", "source": source},
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=RAW_DEMO_OPERATION_REGISTRY,
        )

    def execute_ael(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute AEL in the fixed CmdOp context through an enabled raw forwarding."""

        return self.execute_script("ael", source, deadline_ms=deadline_ms, request_id=request_id)

    def execute_script(
        self,
        language: str,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute Python or AEL through an explicitly enabled raw forwarding."""

        return self._call(
            "script.execute",
            payload={"language": language, "source": source},
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=RAW_DEMO_OPERATION_REGISTRY,
        )

    def _call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None,
        deadline_ms: int | None,
        request_id: str | None,
        registry: OperationRegistry,
    ) -> ExecutionResult:
        request, frame = encode_request(
            operation,
            payload=payload,
            deadline_ms=deadline_ms,
            request_id=request_id,
            registry=registry,
        )
        try:
            with socket.create_connection(self.local_endpoint, timeout=self._timeout_seconds) as connection:
                connection.settimeout(self._timeout_seconds)
                connection.sendall(frame)
                raw_response = _read_response_frame(connection)
        except OSError as exc:
            raise EndpointUnavailableError("ADS forwarded endpoint is unavailable or stale") from exc
        response = _decode_response_frame(raw_response)
        _validate_response_identity(response, request)
        return response


__all__ = [
    "DEFAULT_LOCAL_TIMEOUT_SECONDS",
    "MAX_LOCAL_SOCKET_PATH_BYTES",
    "MAX_LOCAL_TIMEOUT_SECONDS",
    "AdsClient",
    "EndpointUnavailableError",
    "ForwardedAdsClient",
    "ResponseProtocolError",
]
