"""Stable local endpoint status model and read-only health probe."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol, TypeAlias

from ads_bridge._json import JSONValue
from ads_bridge.client import AdsClient, EndpointUnavailableError, ResponseProtocolError
from ads_bridge.results import ExecutionResult

LOCAL_STATUS_SCHEMA: Final = "ads-bridge-local-status/1"
DEFAULT_STATUS_TIMEOUT_SECONDS: Final = 5.0


class LocalStatusState(StrEnum):
    """Outcome of one side-effect-free local endpoint health probe."""

    READY = "ready"
    OPERATION_FAILED = "operation_failed"
    ENDPOINT_UNAVAILABLE = "endpoint_unavailable"
    INVALID_RESPONSE = "invalid_response"
    INVALID_CONFIGURATION = "invalid_configuration"


class _StatusClient(Protocol):
    def call(self, operation: str) -> ExecutionResult:
        """Call one fixed operation."""


_ClientFactory: TypeAlias = Callable[[str, float], _StatusClient]


def _default_client_factory(socket_path: str, timeout_seconds: float) -> AdsClient:
    return AdsClient.local(socket_path, timeout_seconds=timeout_seconds)


@dataclass(frozen=True)
class LocalStatusReport:
    """Exact JSON-ready result of one local status probe."""

    state: LocalStatusState
    socket_path: str
    health: ExecutionResult | None = None
    error_code: str | None = None
    error_message: str | None = None

    def __post_init__(self) -> None:
        """Enforce one unambiguous ready, operation-failure, or probe-failure shape."""

        if not isinstance(self.state, LocalStatusState):
            raise TypeError("local status state must be a LocalStatusState")
        if not isinstance(self.socket_path, str) or not self.socket_path:
            raise ValueError("local status socket_path must be a non-empty string")
        if self.state is LocalStatusState.READY:
            if (
                self.health is None
                or not self.health.ok
                or self.error_code is not None
                or self.error_message is not None
            ):
                raise ValueError("ready local status requires successful health and forbids error")
        elif self.state is LocalStatusState.OPERATION_FAILED:
            if self.health is None or self.health.ok or self.health.error is None:
                raise ValueError("operation-failed local status requires failed health")
            if self.error_code is not None or self.error_message is not None:
                raise ValueError("operation-failed local status derives its error from health")
        elif self.health is not None or not self.error_code or not self.error_message:
            raise ValueError("probe-failed local status requires only a stable error")

    @property
    def ok(self) -> bool:
        """Return whether the endpoint returned a successful health result."""

        return self.state is LocalStatusState.READY

    @property
    def exit_code(self) -> int:
        """Return 0 for ready, 2 for invalid configuration, or 1 otherwise."""

        if self.ok:
            return 0
        if self.state is LocalStatusState.INVALID_CONFIGURATION:
            return 2
        return 1

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the exact versioned local status JSON object."""

        error: dict[str, JSONValue] | None = None
        if self.state is LocalStatusState.OPERATION_FAILED:
            if self.health is None or self.health.error is None:  # pragma: no cover - constructor invariant
                raise RuntimeError("operation-failed status lost its health error")
            error = {
                "code": self.health.error.code,
                "message": self.health.error.message,
            }
        elif self.error_code is not None and self.error_message is not None:
            error = {"code": self.error_code, "message": self.error_message}
        return {
            "schema": LOCAL_STATUS_SCHEMA,
            "ok": self.ok,
            "state": self.state.value,
            "socket_path": self.socket_path,
            "health": None if self.health is None else self.health.to_dict(),
            "error": error,
        }


def probe_local_status(
    socket_path: str,
    *,
    timeout_seconds: float = DEFAULT_STATUS_TIMEOUT_SECONDS,
    client_factory: _ClientFactory | None = None,
) -> LocalStatusReport:
    """Validate and call one explicit ADS-local Unix socket without fallback."""

    factory = _default_client_factory if client_factory is None else client_factory
    try:
        client = factory(socket_path, timeout_seconds)
    except (TypeError, ValueError):
        return LocalStatusReport(
            state=LocalStatusState.INVALID_CONFIGURATION,
            socket_path=socket_path if isinstance(socket_path, str) and socket_path else "(invalid)",
            error_code="INVALID_CONFIGURATION",
            error_message="Local status requires a valid absolute socket path and timeout.",
        )
    try:
        health = client.call("health")
    except EndpointUnavailableError:
        return LocalStatusReport(
            state=LocalStatusState.ENDPOINT_UNAVAILABLE,
            socket_path=socket_path,
            error_code="ENDPOINT_UNAVAILABLE",
            error_message="ADS local endpoint is unavailable, stale, or unsafe.",
        )
    except ResponseProtocolError:
        return LocalStatusReport(
            state=LocalStatusState.INVALID_RESPONSE,
            socket_path=socket_path,
            error_code="INVALID_RESPONSE",
            error_message="ADS local endpoint returned an invalid response.",
        )
    if health.ok:
        return LocalStatusReport(
            state=LocalStatusState.READY,
            socket_path=socket_path,
            health=health,
        )
    return LocalStatusReport(
        state=LocalStatusState.OPERATION_FAILED,
        socket_path=socket_path,
        health=health,
    )


__all__ = [
    "DEFAULT_STATUS_TIMEOUT_SECONDS",
    "LOCAL_STATUS_SCHEMA",
    "LocalStatusReport",
    "LocalStatusState",
    "probe_local_status",
]
