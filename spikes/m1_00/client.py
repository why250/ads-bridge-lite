"""External-process Unix socket client for the M1-00 Qt endpoint."""

from __future__ import annotations

import json
import socket
from typing import Any

from spikes.m1_00.protocol import (
    MAX_RESPONSE_BYTES,
    PROTOCOL,
    ProbeRequest,
    ProtocolError,
    encode_request,
)


class EndpointUnavailableError(ConnectionError):
    """The ADS-local Qt endpoint is absent, stale, or unreachable."""


class ResponseProtocolError(RuntimeError):
    """The Qt endpoint returned a response outside the M1-00 contract."""


class M100Client:
    """Perform one bounded request per Unix-domain socket connection."""

    def __init__(self, socket_path: str) -> None:
        """Initialize a client for an absolute ADS-local socket path."""

        if not isinstance(socket_path, str) or not socket_path.startswith("/"):
            raise ValueError("socket_path must be an absolute Unix path")
        self.socket_path = socket_path

    def call(
        self,
        operation: str,
        *,
        deadline_ms: int = 5_000,
        payload: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Send one request and return a validated response envelope."""

        request, frame = encode_request(
            operation,
            deadline_ms=deadline_ms,
            payload=payload,
            request_id=request_id,
        )
        address_family = getattr(socket, "AF_UNIX", None)
        if address_family is None:
            raise EndpointUnavailableError("Unix-domain sockets are unsupported on this host")
        timeout_seconds = max(2.0, deadline_ms / 1_000.0 + 2.0)
        try:
            with socket.socket(address_family, socket.SOCK_STREAM) as connection:
                connection.settimeout(timeout_seconds)
                connection.connect(self.socket_path)
                connection.sendall(frame)
                response = self._read_response(connection)
        except (FileNotFoundError, ConnectionRefusedError, socket.timeout, OSError) as exc:
            raise EndpointUnavailableError("ADS Qt endpoint is unavailable or stale") from exc
        self._validate_response(response, request)
        return response

    @staticmethod
    def _read_response(connection: socket.socket) -> dict[str, Any]:
        payload = bytearray()
        while b"\n" not in payload:
            chunk = connection.recv(min(65_536, MAX_RESPONSE_BYTES + 1 - len(payload)))
            if not chunk:
                raise ResponseProtocolError("endpoint closed before a complete response")
            payload.extend(chunk)
            if len(payload) > MAX_RESPONSE_BYTES:
                raise ResponseProtocolError("response exceeds the byte limit")
        line, trailing = bytes(payload).split(b"\n", 1)
        if trailing:
            raise ResponseProtocolError("endpoint returned multiple response frames")
        try:
            value = json.loads(line.decode("utf-8", errors="strict"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ResponseProtocolError("response is not strict UTF-8 JSON") from exc
        if not isinstance(value, dict):
            raise ResponseProtocolError("response must be a JSON object")
        return value

    @staticmethod
    def _validate_response(response: dict[str, Any], request: ProbeRequest) -> None:
        expected_fields = {
            "protocol",
            "request_id",
            "operation",
            "ok",
            "status",
            "data",
            "error",
            "meta",
        }
        if set(response) != expected_fields:
            raise ResponseProtocolError("response fields do not match the M1-00 schema")
        if response["protocol"] != PROTOCOL:
            raise ResponseProtocolError("response protocol mismatch")
        if response["request_id"] != request.request_id or response["operation"] != request.operation:
            raise ResponseProtocolError("response identity mismatch")
        if not isinstance(response["ok"], bool) or not isinstance(response["meta"], dict):
            raise ResponseProtocolError("response has invalid ok or meta fields")
        if response["ok"]:
            success_fields_are_valid = (
                response["status"] == "succeeded"
                and isinstance(response["data"], dict)
                and response["error"] is None
            )
            if not success_fields_are_valid:
                raise ResponseProtocolError("successful response fields are inconsistent")
        elif response["status"] not in {"failed", "timed_out"} or response["data"] is not None or not isinstance(
            response["error"], dict
        ):
            raise ResponseProtocolError("failed response fields are inconsistent")


__all__ = [
    "EndpointUnavailableError",
    "M100Client",
    "ProtocolError",
    "ResponseProtocolError",
]
