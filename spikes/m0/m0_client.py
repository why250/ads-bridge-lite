"""Minimal loopback RPC client and SSH tunnel for the M0 ADS bridge spike.

The client deliberately accepts only the literal IPv4 loopback address.  A
remote ADS listener therefore remains unreachable unless the caller creates
the explicit SSH local forwarding defined in this module.
"""

from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import os
import re
import socket
import subprocess
import time
from typing import Any, Final, Mapping, Sequence
from uuid import UUID, uuid4


PROTOCOL: Final = "ads-bridge/1"
LOOPBACK_HOST: Final = "127.0.0.1"
DEFAULT_SSH_TARGET: Final = "IC_Server_Local"
MAX_RESPONSE_BYTES: Final = 524_288
MIN_DEADLINE_MS: Final = 100
MAX_DEADLINE_MS: Final = 30_000
TOKEN_ENVIRONMENT_VARIABLE: Final = "ADS_BRIDGE_M0_TOKEN"

_TOKEN_RE: Final = re.compile(r"^[A-Za-z0-9_-]{43,128}$")
_OPERATIONS: Final = {
    "health",
    "capabilities",
    "session.inspect",
    "schematic.inspect_active",
}


class M0ClientError(RuntimeError):
    """Base exception for local client failures."""


class M0TransportError(M0ClientError):
    """The loopback HTTP exchange failed before a valid response arrived."""


class M0ResponseProtocolError(M0ClientError):
    """The endpoint returned a response outside the frozen M0 contract."""


class SshTunnelError(M0ClientError):
    """The explicit SSH local forwarding could not be established."""


@dataclass(frozen=True)
class M0Response:
    http_status: int
    envelope: dict[str, Any]

    @property
    def ok(self) -> bool:
        return self.envelope["ok"] is True


def _validate_port(port: int, *, field: str) -> None:
    if type(port) is not int or not 1_024 <= port <= 65_535:
        raise ValueError(f"{field} must be an integer in 1024..65535")


def _validate_token(token: str) -> None:
    if not isinstance(token, str) or _TOKEN_RE.fullmatch(token) is None:
        raise ValueError(
            "token must be a 43..128 character base64url secret supplied out of band"
        )


def _validate_uuid(value: str, *, field: str) -> None:
    try:
        parsed = UUID(value)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{field} must be a canonical UUID") from exc
    if str(parsed) != value.lower():
        raise ValueError(f"{field} must be a canonical UUID")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate response key: {key}")
        result[key] = value
    return result


def _reject_non_finite(value: str) -> None:
    raise ValueError(f"non-finite response number: {value}")


class M0Client:
    """A single-request HTTP client restricted to an SSH loopback endpoint."""

    def __init__(
        self,
        *,
        port: int,
        token: str,
        host: str = LOOPBACK_HOST,
        connect_timeout: float = 5.0,
    ) -> None:
        if host != LOOPBACK_HOST:
            raise ValueError("M0 client host must be the literal IPv4 loopback 127.0.0.1")
        _validate_port(port, field="port")
        _validate_token(token)
        if (
            not isinstance(connect_timeout, (int, float))
            or isinstance(connect_timeout, bool)
            or connect_timeout <= 0
        ):
            raise ValueError("connect_timeout must be a positive number")
        self._host = host
        self._port = port
        self._token = token
        self._connect_timeout = float(connect_timeout)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(host={self._host!r}, port={self._port!r}, "
            "token=<redacted>)"
        )

    def call(
        self,
        operation: str,
        *,
        payload: Mapping[str, Any] | None = None,
        deadline_ms: int = 5_000,
        server_instance_id: str | None = None,
        request_id: str | None = None,
    ) -> M0Response:
        if operation not in _OPERATIONS:
            raise ValueError("operation is not in the frozen M0 read-only registry")
        if type(deadline_ms) is not int or not MIN_DEADLINE_MS <= deadline_ms <= MAX_DEADLINE_MS:
            raise ValueError("deadline_ms must be an integer in 100..30000")
        if payload is None:
            payload_object: dict[str, Any] = {}
        elif isinstance(payload, Mapping):
            payload_object = dict(payload)
        else:
            raise ValueError("payload must be a mapping")

        actual_request_id = request_id or str(uuid4())
        _validate_uuid(actual_request_id, field="request_id")
        target: dict[str, str] = {}
        if server_instance_id is not None:
            _validate_uuid(server_instance_id, field="server_instance_id")
            target["server_instance_id"] = server_instance_id

        envelope = {
            "protocol": PROTOCOL,
            "request_id": actual_request_id,
            "operation": operation,
            "risk": "read",
            "deadline_ms": deadline_ms,
            "target": target,
            "payload": payload_object,
        }
        try:
            body = json.dumps(
                envelope,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError("payload must contain strict JSON values") from exc

        connection = http.client.HTTPConnection(
            self._host,
            self._port,
            timeout=max(self._connect_timeout, deadline_ms / 1_000 + 1.0),
        )
        try:
            connection.request(
                "POST",
                "/rpc",
                body=body,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Content-Type": "application/json; charset=utf-8",
                    "Connection": "close",
                },
            )
            response = connection.getresponse()
            content_type = response.getheader("Content-Type", "")
            response_body = response.read(MAX_RESPONSE_BYTES + 1)
            status = response.status
        except (OSError, http.client.HTTPException) as exc:
            raise M0TransportError(
                "loopback RPC failed; verify that the SSH tunnel and ADS listener are running"
            ) from exc
        finally:
            connection.close()

        if len(response_body) > MAX_RESPONSE_BYTES:
            raise M0ResponseProtocolError("response exceeds the M0 524288-byte limit")
        if content_type.partition(";")[0].strip().lower() != "application/json":
            raise M0ResponseProtocolError("response Content-Type is not application/json")
        try:
            decoded = response_body.decode("utf-8", errors="strict")
            parsed = json.loads(
                decoded,
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_non_finite,
            )
        except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise M0ResponseProtocolError("response is not strict UTF-8 JSON") from exc
        self._validate_response(
            parsed,
            request_id=actual_request_id,
            operation=operation,
            http_status=status,
        )
        return M0Response(http_status=status, envelope=parsed)

    @staticmethod
    def _validate_response(
        value: Any,
        *,
        request_id: str,
        operation: str,
        http_status: int,
    ) -> None:
        if not isinstance(value, dict):
            raise M0ResponseProtocolError("response must be a JSON object")
        required = {
            "protocol",
            "request_id",
            "operation",
            "ok",
            "status",
            "data",
            "error",
            "warnings",
            "meta",
        }
        if set(value) != required:
            raise M0ResponseProtocolError("response envelope has invalid fields")
        if value["protocol"] != PROTOCOL:
            raise M0ResponseProtocolError("response protocol mismatch")
        if type(value["ok"]) is not bool:
            raise M0ResponseProtocolError("response ok field must be boolean")
        expected_status = "succeeded" if value["ok"] else "failed"
        if value["status"] != expected_status:
            raise M0ResponseProtocolError("response status is inconsistent with ok")
        if not isinstance(value["meta"], dict) or not isinstance(value["warnings"], list):
            raise M0ResponseProtocolError("response meta or warnings has invalid type")
        unauthenticated = (
            http_status == 401
            and value["ok"] is False
            and isinstance(value["error"], dict)
            and value["error"].get("code") == "UNAUTHORIZED"
        )
        if unauthenticated:
            if value["request_id"] is not None or value["operation"] is not None:
                raise M0ResponseProtocolError(
                    "unauthenticated response leaked request identity"
                )
        elif value["request_id"] != request_id or value["operation"] != operation:
            raise M0ResponseProtocolError("response identity mismatch")
        if value["ok"]:
            if not isinstance(value["data"], dict) or value["error"] is not None:
                raise M0ResponseProtocolError("successful response has invalid data/error")
        elif value["data"] is not None or not isinstance(value["error"], dict):
            raise M0ResponseProtocolError("failed response has invalid data/error")


def build_ssh_tunnel_command(
    *,
    local_port: int,
    remote_port: int,
    ssh_target: str = DEFAULT_SSH_TARGET,
    ssh_executable: str = "ssh",
) -> list[str]:
    """Build the only SSH forwarding shape allowed by the M0 spike."""

    _validate_port(local_port, field="local_port")
    _validate_port(remote_port, field="remote_port")
    if ssh_target != DEFAULT_SSH_TARGET:
        raise ValueError(f"M0 ssh_target must be {DEFAULT_SSH_TARGET}")
    if not isinstance(ssh_executable, str) or not ssh_executable.strip():
        raise ValueError("ssh_executable must be a non-empty string")
    forwarding = f"{LOOPBACK_HOST}:{local_port}:{LOOPBACK_HOST}:{remote_port}"
    return [
        ssh_executable,
        "-N",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "ConnectTimeout=15",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=2",
        "-L",
        forwarding,
        ssh_target,
    ]


class SshTunnel:
    """Lifecycle wrapper for one explicit loopback-only OpenSSH process."""

    def __init__(
        self,
        *,
        local_port: int,
        remote_port: int,
        ssh_target: str = DEFAULT_SSH_TARGET,
        ssh_executable: str = "ssh",
    ) -> None:
        self._command = build_ssh_tunnel_command(
            local_port=local_port,
            remote_port=remote_port,
            ssh_target=ssh_target,
            ssh_executable=ssh_executable,
        )
        self.local_port = local_port
        self.remote_port = remote_port
        self._process: subprocess.Popen[bytes] | None = None

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(local={LOOPBACK_HOST}:{self.local_port}, "
            f"remote={LOOPBACK_HOST}:{self.remote_port}, "
            f"target={DEFAULT_SSH_TARGET!r}, running={self.running})"
        )

    @property
    def command(self) -> tuple[str, ...]:
        return tuple(self._command)

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self, *, timeout: float = 10.0) -> "SshTunnel":
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError("timeout must be a positive number")
        if self.running:
            return self
        if self._process is not None:
            self._process = None

        popen_options: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.PIPE,
            "shell": False,
        }
        child_environment = os.environ.copy()
        child_environment.pop(TOKEN_ENVIRONMENT_VARIABLE, None)
        popen_options["env"] = child_environment
        if os.name == "nt":
            popen_options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._process = subprocess.Popen(self._command, **popen_options)
        except OSError as exc:
            self._process = None
            raise SshTunnelError("could not start the OpenSSH client") from exc

        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                error = self._read_startup_error()
                self._process = None
                suffix = f": {error}" if error else ""
                raise SshTunnelError(f"OpenSSH exited before forwarding was ready{suffix}")
            try:
                with socket.create_connection(
                    (LOOPBACK_HOST, self.local_port), timeout=0.1
                ):
                    return self
            except OSError:
                time.sleep(0.02)

        self.stop()
        raise SshTunnelError("timed out waiting for the local SSH forwarding socket")

    def _read_startup_error(self) -> str:
        if self._process is None or self._process.stderr is None:
            return ""
        raw = self._process.stderr.read(4_096)
        return raw.decode("utf-8", errors="replace").strip()[:2_048]

    def stop(self, *, timeout: float = 5.0) -> None:
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError("timeout must be a positive number")
        process = self._process
        self._process = None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=float(timeout))
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=float(timeout))

    def __enter__(self) -> "SshTunnel":
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()


__all__ = [
    "DEFAULT_SSH_TARGET",
    "LOOPBACK_HOST",
    "M0Client",
    "M0ClientError",
    "M0Response",
    "M0ResponseProtocolError",
    "M0TransportError",
    "SshTunnel",
    "SshTunnelError",
    "TOKEN_ENVIRONMENT_VARIABLE",
    "build_ssh_tunnel_command",
]
