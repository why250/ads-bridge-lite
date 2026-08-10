"""Loopback-only local forwarding through an explicit SSH ControlMaster."""

from __future__ import annotations

import errno
import math
import socket
import time
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Final

from ads_bridge.ssh import LOOPBACK_IPV4, SSHCommandResult, SSHRunner, SSHTransportError

DEFAULT_FORWARDING_TIMEOUT_SECONDS: Final = 10.0
MAX_FORWARDING_TIMEOUT_SECONDS: Final = 120.0
_POLL_INTERVAL_SECONDS: Final = 0.02
_CONNECT_SLICE_SECONDS: Final = 0.1
_CLEANUP_TIMEOUT_SECONDS: Final = 5.0
_WINDOWS_ADDRESS_IN_USE: Final = 10048


class ForwardingErrorCode(StrEnum):
    """Stable local-forwarding failure categories without SSH diagnostics."""

    LOCAL_PORT_IN_USE = "local_port_in_use"
    LOCAL_PORT_UNAVAILABLE = "local_port_unavailable"
    CONTROL_MASTER_FAILED = "control_master_failed"
    FORWARD_REQUEST_FAILED = "forward_request_failed"
    FORWARD_NOT_READY = "forward_not_ready"
    FORWARD_CANCEL_FAILED = "forward_cancel_failed"


class ForwardingError(RuntimeError):
    """A local forwarding transition failed with a bounded safe message."""

    def __init__(self, code: ForwardingErrorCode, message: str) -> None:
        """Initialize a stable error without retaining command output or targets."""

        if not isinstance(code, ForwardingErrorCode):
            raise TypeError("code must be a ForwardingErrorCode")
        safe_message = message[:256]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class _PortProbe(StrEnum):
    AVAILABLE = "available"
    IN_USE = "in_use"
    UNAVAILABLE = "unavailable"


class LocalPortForward:
    """Own one in-process loopback forward registered on an SSH master."""

    def __init__(
        self,
        runner: SSHRunner,
        *,
        local_port: int,
        remote_port: int | None = None,
        remote_socket: PurePosixPath | None = None,
    ) -> None:
        """Validate forwarding identity without opening sockets or starting SSH."""

        if not isinstance(runner, SSHRunner):
            raise TypeError("runner must be an SSHRunner")
        self._runner = runner
        self._local_port = _validate_port(local_port, field="local_port")
        if (remote_port is None) is (remote_socket is None):
            raise ValueError("exactly one remote_port or remote_socket is required for forwarding")
        self._remote_port = None if remote_port is None else _validate_port(remote_port, field="remote_port")
        self._remote_socket = None if remote_socket is None else _validate_remote_socket(remote_socket)
        self._active = False

    @classmethod
    def from_profile(cls, runner: SSHRunner) -> LocalPortForward:
        """Resolve both required ports from the runner's validated profile."""

        if not isinstance(runner, SSHRunner):
            raise TypeError("runner must be an SSHRunner")
        profile = runner.profile
        if profile.local_port is None or (profile.remote_socket is None and profile.remote_port is None):
            raise ValueError("profile local_port and one remote destination are required for forwarding")
        if profile.remote_socket is not None:
            return cls(runner, local_port=profile.local_port, remote_socket=profile.remote_socket)
        return cls(runner, local_port=profile.local_port, remote_port=profile.remote_port)

    @property
    def local_port(self) -> int:
        """Return the fixed loopback port exposed on this client."""

        return self._local_port

    @property
    def remote_port(self) -> int | None:
        """Return the legacy remote loopback port, if selected."""

        return self._remote_port

    @property
    def remote_socket(self) -> PurePosixPath | None:
        """Return the formal remote Addon Unix socket, if selected."""

        return self._remote_socket

    @property
    def local_endpoint(self) -> tuple[str, int]:
        """Return the only local bind address permitted by this abstraction."""

        return (LOOPBACK_IPV4, self._local_port)

    @property
    def remote_endpoint(self) -> tuple[str, int] | PurePosixPath:
        """Return the only remote destination address permitted by this abstraction."""

        if self._remote_socket is not None:
            return self._remote_socket
        if self._remote_port is None:  # pragma: no cover - constructor invariant
            raise RuntimeError("forwarding lost its remote destination")
        return (LOOPBACK_IPV4, self._remote_port)

    @property
    def active(self) -> bool:
        """Return the in-process lifecycle state; M2-05 adds persisted identity checks."""

        return self._active

    def start(self, *, timeout_seconds: float = DEFAULT_FORWARDING_TIMEOUT_SECONDS) -> LocalPortForward:
        """Create the master if needed, add the forward, and wait for its listener."""

        timeout = _validate_timeout(timeout_seconds)
        if self._active:
            return self
        _require_available_port(self._local_port)
        deadline = time.monotonic() + timeout
        try:
            master = self._runner.ensure_master(timeout_seconds=_remaining_seconds(deadline))
        except SSHTransportError:
            raise ForwardingError(
                ForwardingErrorCode.CONTROL_MASTER_FAILED,
                "The SSH ControlMaster could not be established for local forwarding.",
            ) from None
        if not master.succeeded:
            raise ForwardingError(
                ForwardingErrorCode.CONTROL_MASTER_FAILED,
                "The SSH ControlMaster could not be established for local forwarding.",
            )
        try:
            requested = self._request_forward(timeout_seconds=_remaining_seconds(deadline))
        except SSHTransportError:
            raise ForwardingError(
                ForwardingErrorCode.CONTROL_MASTER_FAILED,
                "The SSH ControlMaster became unavailable while starting local forwarding.",
            ) from None
        if not requested.succeeded:
            probe = _probe_local_port(self._local_port)
            if probe is _PortProbe.IN_USE:
                raise ForwardingError(
                    ForwardingErrorCode.LOCAL_PORT_IN_USE,
                    "The configured local forwarding port is already in use.",
                )
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_REQUEST_FAILED,
                "The SSH master rejected the local forwarding request.",
            )
        self._active = True
        if not _wait_for_listener(self._local_port, deadline=deadline):
            self._cancel_after_failed_start()
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_NOT_READY,
                "The local forwarding listener did not become ready before its deadline.",
            )
        return self

    def stop(self, *, timeout_seconds: float = DEFAULT_FORWARDING_TIMEOUT_SECONDS) -> None:
        """Cancel this exact forwarding specification and wait for local release."""

        timeout = _validate_timeout(timeout_seconds)
        if not self._active:
            return
        deadline = time.monotonic() + timeout
        try:
            cancelled = self._cancel_forward(timeout_seconds=_remaining_seconds(deadline))
        except (SSHTransportError, ForwardingError):
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_CANCEL_FAILED,
                "The local forwarding request could not be cancelled before its deadline.",
            ) from None
        if not cancelled.succeeded or not _wait_for_available_port(self._local_port, deadline=deadline):
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_CANCEL_FAILED,
                "The local forwarding listener could not be cancelled cleanly.",
            )
        self._active = False

    def cancel_registered(self, *, timeout_seconds: float = DEFAULT_FORWARDING_TIMEOUT_SECONDS) -> None:
        """Cancel an exact persisted forward after an external identity check."""

        if self._active:
            self.stop(timeout_seconds=timeout_seconds)
            return
        timeout = _validate_timeout(timeout_seconds)
        deadline = time.monotonic() + timeout
        try:
            cancelled = self._cancel_forward(timeout_seconds=_remaining_seconds(deadline))
        except (SSHTransportError, ForwardingError):
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_CANCEL_FAILED,
                "The persisted local forwarding request could not be cancelled before its deadline.",
            ) from None
        if not cancelled.succeeded or not _wait_for_available_port(self._local_port, deadline=deadline):
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_CANCEL_FAILED,
                "The persisted local forwarding listener could not be cancelled cleanly.",
            )

    def _cancel_after_failed_start(self) -> None:
        try:
            cancelled = self._cancel_forward(timeout_seconds=_CLEANUP_TIMEOUT_SECONDS)
        except SSHTransportError:
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_CANCEL_FAILED,
                "An unready local forwarding request could not be cancelled cleanly.",
            ) from None
        if not cancelled.succeeded:
            raise ForwardingError(
                ForwardingErrorCode.FORWARD_CANCEL_FAILED,
                "An unready local forwarding request could not be cancelled cleanly.",
            )
        self._active = False

    def _request_forward(self, *, timeout_seconds: float) -> SSHCommandResult:
        if self._remote_socket is not None:
            return self._runner.request_local_socket_forward(
                local_port=self._local_port,
                remote_socket=self._remote_socket,
                timeout_seconds=timeout_seconds,
            )
        if self._remote_port is None:  # pragma: no cover - constructor invariant
            raise RuntimeError("forwarding lost its remote destination")
        return self._runner.request_local_forward(
            local_port=self._local_port,
            remote_port=self._remote_port,
            timeout_seconds=timeout_seconds,
        )

    def _cancel_forward(self, *, timeout_seconds: float) -> SSHCommandResult:
        if self._remote_socket is not None:
            return self._runner.cancel_local_socket_forward(
                local_port=self._local_port,
                remote_socket=self._remote_socket,
                timeout_seconds=timeout_seconds,
            )
        if self._remote_port is None:  # pragma: no cover - constructor invariant
            raise RuntimeError("forwarding lost its remote destination")
        return self._runner.cancel_local_forward(
            local_port=self._local_port,
            remote_port=self._remote_port,
            timeout_seconds=timeout_seconds,
        )

    def __enter__(self) -> LocalPortForward:
        """Start forwarding for a context manager."""

        return self.start()

    def __exit__(self, *_exception: object) -> None:
        """Cancel forwarding when leaving a context manager."""

        self.stop()


def _validate_port(value: int, *, field: str) -> int:
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError(f"{field} must be an integer in 1..65535")
    return value


def _validate_remote_socket(value: PurePosixPath) -> PurePosixPath:
    if not isinstance(value, PurePosixPath):
        raise TypeError("remote_socket must be a PurePosixPath")
    if (
        not value.is_absolute()
        or value == PurePosixPath("/")
        or ".." in value.parts
        or len(str(value).encode("utf-8")) > 100
    ):
        raise ValueError("remote_socket must be a normalized bounded absolute POSIX path")
    return value


def _validate_timeout(value: float) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
        or not 0 < float(value) <= MAX_FORWARDING_TIMEOUT_SECONDS
    ):
        raise ValueError(f"timeout_seconds must be in 0..{MAX_FORWARDING_TIMEOUT_SECONDS}")
    return float(value)


def _remaining_seconds(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ForwardingError(
            ForwardingErrorCode.FORWARD_NOT_READY,
            "The local forwarding deadline expired before the next transition.",
        )
    return remaining


def _probe_local_port(port: int) -> _PortProbe:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                probe.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            probe.bind((LOOPBACK_IPV4, port))
    except OSError as error:
        if error.errno == errno.EADDRINUSE or getattr(error, "winerror", None) == _WINDOWS_ADDRESS_IN_USE:
            return _PortProbe.IN_USE
        return _PortProbe.UNAVAILABLE
    return _PortProbe.AVAILABLE


def _require_available_port(port: int) -> None:
    probe = _probe_local_port(port)
    if probe is _PortProbe.IN_USE:
        raise ForwardingError(
            ForwardingErrorCode.LOCAL_PORT_IN_USE,
            "The configured local forwarding port is already in use.",
        )
    if probe is _PortProbe.UNAVAILABLE:
        raise ForwardingError(
            ForwardingErrorCode.LOCAL_PORT_UNAVAILABLE,
            "The configured local forwarding port cannot be bound on loopback.",
        )


def _wait_for_listener(port: int, *, deadline: float) -> bool:
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            with socket.create_connection(
                (LOOPBACK_IPV4, port),
                timeout=min(_CONNECT_SLICE_SECONDS, remaining),
            ):
                return True
        except OSError:
            time.sleep(min(_POLL_INTERVAL_SECONDS, max(0.0, deadline - time.monotonic())))
    return False


def _wait_for_available_port(port: int, *, deadline: float) -> bool:
    while time.monotonic() < deadline:
        if _probe_local_port(port) is _PortProbe.AVAILABLE:
            return True
        time.sleep(min(_POLL_INTERVAL_SECONDS, max(0.0, deadline - time.monotonic())))
    return False


__all__ = [
    "DEFAULT_FORWARDING_TIMEOUT_SECONDS",
    "MAX_FORWARDING_TIMEOUT_SECONDS",
    "ForwardingError",
    "ForwardingErrorCode",
    "LocalPortForward",
]
