"""Structured health and capability reports independent of ADS adapters."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final
from uuid import UUID

from ads_bridge._json import JSONValue
from ads_bridge.operations import (
    DEFAULT_OPERATION_REGISTRY,
    MAX_DEADLINE_MS,
    MIN_DEADLINE_MS,
    OperationRegistry,
    RiskLevel,
)
from ads_bridge.protocol import MAX_REQUEST_BYTES, MAX_RESPONSE_BYTES, PROTOCOL

MAX_REPORT_TEXT_CODEPOINTS: Final = 4_096
MAX_REPORT_REASONS: Final = 16
_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")


def _require_bounded_text(value: object, *, field: str, maximum: int = MAX_REPORT_TEXT_CODEPOINTS) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum:
        raise ValueError(f"{field} must be a non-empty bounded string")
    return value


def _optional_bounded_text(value: object, *, field: str, maximum: int = MAX_REPORT_TEXT_CODEPOINTS) -> str | None:
    if value is None:
        return None
    return _require_bounded_text(value, field=field, maximum=maximum)


def _require_bool(value: object, *, field: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean")
    return bool(value)


def _require_int(value: object, *, field: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{field} must be an integer greater than or equal to {minimum}")
    return int(value)


def _canonical_uuid(value: object, *, field: str) -> str:
    text = _require_bounded_text(value, field=field, maximum=36)
    try:
        parsed = UUID(text)
    except (AttributeError, ValueError):
        raise ValueError(f"{field} must be a canonical lowercase UUID") from None
    if str(parsed) != text:
        raise ValueError(f"{field} must be a canonical lowercase UUID")
    return text


def _aware_timestamp(value: object, *, field: str) -> str:
    text = _require_bounded_text(value, field=field, maximum=64)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return text


class HealthState(StrEnum):
    """Overall bridge and host readiness."""

    READY = "ready"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class HealthReport:
    """Allowlisted health identity for the bridge process and ADS host."""

    state: HealthState
    server_instance_id: str
    started_at: str
    process_id: int
    user_id: int | None
    username: str
    is_pde_app: bool
    ads_version: str | None
    pde_version: str | None
    workspace_name: str | None
    workspace_path: str | None
    dispatcher_available: bool
    dispatcher_backend: str | None
    reasons: tuple[str, ...] = ()
    runtime_loader_version: str | None = None
    runtime_release_sha256: str | None = None
    runtime_profile_scope: str | None = None
    runtime_client_id: str | None = None
    runtime_generation: int | None = None

    def __post_init__(self) -> None:
        """Enforce identity, readiness, and bounded public-text invariants."""

        if not isinstance(self.state, HealthState):
            raise TypeError("health state must be a HealthState")
        object.__setattr__(
            self,
            "server_instance_id",
            _canonical_uuid(self.server_instance_id, field="health.server_instance_id"),
        )
        object.__setattr__(self, "started_at", _aware_timestamp(self.started_at, field="health.started_at"))
        if type(self.process_id) is not int or self.process_id <= 0:
            raise ValueError("health process_id must be a positive integer")
        if self.user_id is not None and (type(self.user_id) is not int or self.user_id < 0):
            raise ValueError("health user_id must be a non-negative integer or None")
        object.__setattr__(self, "username", _require_bounded_text(self.username, field="health.username", maximum=256))
        if type(self.is_pde_app) is not bool or type(self.dispatcher_available) is not bool:
            raise TypeError("health PDE and dispatcher flags must be booleans")
        object.__setattr__(
            self,
            "ads_version",
            _optional_bounded_text(self.ads_version, field="health.ads_version", maximum=128),
        )
        object.__setattr__(
            self,
            "pde_version",
            _optional_bounded_text(self.pde_version, field="health.pde_version", maximum=128),
        )
        workspace_name = _optional_bounded_text(self.workspace_name, field="health.workspace_name", maximum=512)
        workspace_path = _optional_bounded_text(self.workspace_path, field="health.workspace_path")
        if (workspace_name is None) is not (workspace_path is None):
            raise ValueError("health workspace name and path must be present or absent together")
        object.__setattr__(self, "workspace_name", workspace_name)
        object.__setattr__(self, "workspace_path", workspace_path)
        backend = _optional_bounded_text(self.dispatcher_backend, field="health.dispatcher_backend", maximum=256)
        if self.dispatcher_available and backend is None:
            raise ValueError("available health dispatcher requires a backend")
        object.__setattr__(self, "dispatcher_backend", backend)
        reasons = tuple(self.reasons)
        if len(reasons) > MAX_REPORT_REASONS:
            raise ValueError("health report has too many reasons")
        for reason in reasons:
            _require_bounded_text(reason, field="health.reason", maximum=1_024)
        object.__setattr__(self, "reasons", reasons)
        if self.state is HealthState.READY and (not self.is_pde_app or not self.dispatcher_available):
            raise ValueError("ready health requires PDE and dispatcher availability")
        runtime_values = (
            self.runtime_loader_version,
            self.runtime_release_sha256,
            self.runtime_profile_scope,
            self.runtime_client_id,
            self.runtime_generation,
        )
        if any(value is not None for value in runtime_values):
            if any(value is None for value in runtime_values):
                raise ValueError("health runtime identity must be wholly present or absent")
            _require_bounded_text(self.runtime_loader_version, field="health.runtime.loader_version", maximum=64)
            release_sha256 = _require_bounded_text(
                self.runtime_release_sha256,
                field="health.runtime.release_sha256",
                maximum=64,
            )
            if len(release_sha256) != 64 or any(character not in "0123456789abcdef" for character in release_sha256):
                raise ValueError("health runtime release_sha256 must be a lowercase SHA-256 digest")
            _require_bounded_text(self.runtime_profile_scope, field="health.runtime.profile_scope", maximum=64)
            _require_bounded_text(self.runtime_client_id, field="health.runtime.client_id", maximum=64)
            if type(self.runtime_generation) is not int or self.runtime_generation < 1:
                raise ValueError("health runtime generation must be a positive integer")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> HealthReport:
        """Parse an exact health report object."""

        expected = {"state", "is_pde_app", "process", "ads", "workspace", "server", "dispatcher", "reasons"}
        actual_fields = set(value)
        if actual_fields != expected and actual_fields != expected | {"runtime"}:
            raise ValueError("health report fields do not match the schema")
        process = value["process"]
        ads = value["ads"]
        workspace = value["workspace"]
        server = value["server"]
        dispatcher = value["dispatcher"]
        reasons = value["reasons"]
        runtime = value.get("runtime")
        if not isinstance(process, Mapping):
            raise ValueError("health process must be an object")
        if not isinstance(ads, Mapping):
            raise ValueError("health ADS field must be an object")
        if not isinstance(server, Mapping):
            raise ValueError("health server must be an object")
        if not isinstance(dispatcher, Mapping):
            raise ValueError("health dispatcher must be an object")
        if set(process) != {"pid", "uid", "username"} or set(ads) != {"version", "pde_version"}:
            raise ValueError("health process or ADS fields do not match the schema")
        if set(server) != {"instance_id", "started_at"} or set(dispatcher) != {"available", "backend"}:
            raise ValueError("health server or dispatcher fields do not match the schema")
        workspace_name: str | None = None
        workspace_path: str | None = None
        if workspace is not None:
            if not isinstance(workspace, Mapping) or set(workspace) != {"name", "path"}:
                raise ValueError("health workspace must be null or an exact object")
            workspace_name = _require_bounded_text(
                workspace["name"],
                field="health.workspace_name",
                maximum=512,
            )
            workspace_path = _require_bounded_text(workspace["path"], field="health.workspace_path")
        if not isinstance(reasons, list):
            raise ValueError("health reasons must be a string list")
        parsed_reasons = tuple(_require_bounded_text(item, field="health.reason", maximum=1_024) for item in reasons)
        state_value = value["state"]
        if not isinstance(state_value, str):
            raise ValueError("health state is invalid")
        try:
            state = HealthState(state_value)
        except (TypeError, ValueError) as exc:
            raise ValueError("health state is invalid") from exc
        is_pde_app = _require_bool(value["is_pde_app"], field="health.is_pde_app")
        dispatcher_available = _require_bool(
            dispatcher["available"],
            field="health.dispatcher.available",
        )
        user_id_value = process["uid"]
        user_id = None if user_id_value is None else _require_int(user_id_value, field="health.process.uid")
        runtime_loader_version: str | None = None
        runtime_release_sha256: str | None = None
        runtime_profile_scope: str | None = None
        runtime_client_id: str | None = None
        runtime_generation: int | None = None
        if runtime is not None:
            if not isinstance(runtime, Mapping) or set(runtime) != {
                "loader_version",
                "release_sha256",
                "profile_scope",
                "client_id",
                "generation",
            }:
                raise ValueError("health runtime must be an exact object")
            runtime_loader_version = _require_bounded_text(
                runtime["loader_version"], field="health.runtime.loader_version", maximum=64
            )
            runtime_release_sha256 = _require_bounded_text(
                runtime["release_sha256"], field="health.runtime.release_sha256", maximum=64
            )
            runtime_profile_scope = _require_bounded_text(
                runtime["profile_scope"], field="health.runtime.profile_scope", maximum=64
            )
            runtime_client_id = _require_bounded_text(
                runtime["client_id"], field="health.runtime.client_id", maximum=64
            )
            runtime_generation = _require_int(runtime["generation"], field="health.runtime.generation", minimum=1)
        return cls(
            state=state,
            server_instance_id=_canonical_uuid(server["instance_id"], field="health.server_instance_id"),
            started_at=_aware_timestamp(server["started_at"], field="health.started_at"),
            process_id=_require_int(process["pid"], field="health.process.pid", minimum=1),
            user_id=user_id,
            username=_require_bounded_text(process["username"], field="health.username", maximum=256),
            is_pde_app=is_pde_app,
            ads_version=_optional_bounded_text(ads["version"], field="health.ads_version", maximum=128),
            pde_version=_optional_bounded_text(ads["pde_version"], field="health.pde_version", maximum=128),
            workspace_name=workspace_name,
            workspace_path=workspace_path,
            dispatcher_available=dispatcher_available,
            dispatcher_backend=_optional_bounded_text(
                dispatcher["backend"],
                field="health.dispatcher.backend",
                maximum=256,
            ),
            reasons=parsed_reasons,
            runtime_loader_version=runtime_loader_version,
            runtime_release_sha256=runtime_release_sha256,
            runtime_profile_scope=runtime_profile_scope,
            runtime_client_id=runtime_client_id,
            runtime_generation=runtime_generation,
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object matching the stable health schema."""

        workspace: dict[str, JSONValue] | None = None
        if self.workspace_name is not None and self.workspace_path is not None:
            workspace = {"name": self.workspace_name, "path": self.workspace_path}
        result: dict[str, JSONValue] = {
            "state": self.state.value,
            "is_pde_app": self.is_pde_app,
            "process": {"pid": self.process_id, "uid": self.user_id, "username": self.username},
            "ads": {"version": self.ads_version, "pde_version": self.pde_version},
            "workspace": workspace,
            "server": {"instance_id": self.server_instance_id, "started_at": self.started_at},
            "dispatcher": {"available": self.dispatcher_available, "backend": self.dispatcher_backend},
            "reasons": list(self.reasons),
        }
        if self.runtime_release_sha256 is not None:
            result["runtime"] = {
                "loader_version": self.runtime_loader_version,
                "release_sha256": self.runtime_release_sha256,
                "profile_scope": self.runtime_profile_scope,
                "client_id": self.runtime_client_id,
                "generation": self.runtime_generation,
            }
        return result


@dataclass(frozen=True)
class OperationCapability:
    """Availability and policy metadata for one operation."""

    name: str
    risk: RiskLevel
    available: bool
    default_deadline_ms: int
    dispatcher_required: bool

    def __post_init__(self) -> None:
        """Validate capability metadata."""

        name = _require_bounded_text(self.name, field="capability.operation.name", maximum=128)
        if _OPERATION_NAME_PATTERN.fullmatch(name) is None:
            raise ValueError("operation capability name must use lowercase dotted identifier form")
        if not isinstance(self.risk, RiskLevel):
            raise TypeError("operation capability risk must be a RiskLevel")
        if type(self.available) is not bool or type(self.dispatcher_required) is not bool:
            raise TypeError("operation capability flags must be booleans")
        if (
            type(self.default_deadline_ms) is not int
            or not MIN_DEADLINE_MS <= self.default_deadline_ms <= MAX_DEADLINE_MS
        ):
            raise ValueError("operation capability deadline is outside protocol bounds")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> OperationCapability:
        """Parse one exact operation capability object."""

        expected = {"name", "risk", "available", "default_deadline_ms", "dispatcher_required"}
        if set(value) != expected:
            raise ValueError("operation capability fields do not match the schema")
        risk_value = value["risk"]
        if not isinstance(risk_value, str):
            raise ValueError("operation capability risk is invalid")
        try:
            risk = RiskLevel(risk_value)
        except (TypeError, ValueError) as exc:
            raise ValueError("operation capability risk is invalid") from exc
        return cls(
            name=_require_bounded_text(value["name"], field="capability.operation.name", maximum=128),
            risk=risk,
            available=_require_bool(value["available"], field="capability.operation.available"),
            default_deadline_ms=_require_int(
                value["default_deadline_ms"],
                field="capability.operation.default_deadline_ms",
                minimum=1,
            ),
            dispatcher_required=_require_bool(
                value["dispatcher_required"],
                field="capability.operation.dispatcher_required",
            ),
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the JSON representation of this operation capability."""

        return {
            "name": self.name,
            "risk": self.risk.value,
            "available": self.available,
            "default_deadline_ms": self.default_deadline_ms,
            "dispatcher_required": self.dispatcher_required,
        }


@dataclass(frozen=True)
class CapabilityLimits:
    """Advertised protocol, queue, and GUI concurrency limits."""

    max_request_bytes: int
    max_response_bytes: int
    min_deadline_ms: int
    max_deadline_ms: int
    max_pending_requests: int
    gui_concurrency: int

    def __post_init__(self) -> None:
        """Validate positive limits and the deadline interval."""

        values = (
            self.max_request_bytes,
            self.max_response_bytes,
            self.min_deadline_ms,
            self.max_deadline_ms,
            self.max_pending_requests,
            self.gui_concurrency,
        )
        if any(type(value) is not int or value < 0 for value in values):
            raise ValueError("capability limits must be non-negative integers")
        if self.max_request_bytes == 0 or self.max_response_bytes == 0:
            raise ValueError("capability byte limits must be positive")
        if not 0 < self.min_deadline_ms <= self.max_deadline_ms:
            raise ValueError("capability deadline limits are invalid")
        if self.gui_concurrency not in {0, 1}:
            raise ValueError("ADS GUI concurrency must be zero or one")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CapabilityLimits:
        """Parse an exact limits object."""

        expected = {
            "max_request_bytes",
            "max_response_bytes",
            "min_deadline_ms",
            "max_deadline_ms",
            "max_pending_requests",
            "gui_concurrency",
        }
        if set(value) != expected:
            raise ValueError("capability limit fields do not match the schema")
        return cls(
            max_request_bytes=_require_int(
                value["max_request_bytes"],
                field="capability.limits.max_request_bytes",
                minimum=1,
            ),
            max_response_bytes=_require_int(
                value["max_response_bytes"],
                field="capability.limits.max_response_bytes",
                minimum=1,
            ),
            min_deadline_ms=_require_int(
                value["min_deadline_ms"],
                field="capability.limits.min_deadline_ms",
                minimum=1,
            ),
            max_deadline_ms=_require_int(
                value["max_deadline_ms"],
                field="capability.limits.max_deadline_ms",
                minimum=1,
            ),
            max_pending_requests=_require_int(
                value["max_pending_requests"],
                field="capability.limits.max_pending_requests",
            ),
            gui_concurrency=_require_int(
                value["gui_concurrency"],
                field="capability.limits.gui_concurrency",
            ),
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the JSON representation of protocol limits."""

        return {
            "max_request_bytes": self.max_request_bytes,
            "max_response_bytes": self.max_response_bytes,
            "min_deadline_ms": self.min_deadline_ms,
            "max_deadline_ms": self.max_deadline_ms,
            "max_pending_requests": self.max_pending_requests,
            "gui_concurrency": self.gui_concurrency,
        }


@dataclass(frozen=True)
class SecurityCapabilities:
    """Security features and explicitly disabled execution channels."""

    loopback_only: bool
    bearer_token_required: bool
    raw_python: bool
    raw_ael: bool
    write_operations: bool

    def __post_init__(self) -> None:
        """Require every security capability to be an exact boolean."""

        if any(type(value) is not bool for value in self.__dict__.values()):
            raise TypeError("security capabilities must be booleans")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> SecurityCapabilities:
        """Parse an exact security capability object."""

        expected = {"loopback_only", "bearer_token_required", "raw_python", "raw_ael", "write_operations"}
        if set(value) != expected:
            raise ValueError("security capability fields do not match the schema")
        return cls(
            loopback_only=_require_bool(value["loopback_only"], field="capability.security.loopback_only"),
            bearer_token_required=_require_bool(
                value["bearer_token_required"],
                field="capability.security.bearer_token_required",
            ),
            raw_python=_require_bool(value["raw_python"], field="capability.security.raw_python"),
            raw_ael=_require_bool(value["raw_ael"], field="capability.security.raw_ael"),
            write_operations=_require_bool(
                value["write_operations"],
                field="capability.security.write_operations",
            ),
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the JSON representation of security capabilities."""

        return {
            "loopback_only": self.loopback_only,
            "bearer_token_required": self.bearer_token_required,
            "raw_python": self.raw_python,
            "raw_ael": self.raw_ael,
            "write_operations": self.write_operations,
        }


@dataclass(frozen=True)
class DispatcherCapability:
    """Availability and implementation identity of the GUI dispatcher."""

    available: bool
    backend: str | None
    private_api: bool | None

    def __post_init__(self) -> None:
        """Validate dispatcher state without exposing implementation objects."""

        if type(self.available) is not bool:
            raise TypeError("dispatcher availability must be a boolean")
        if self.private_api is not None and type(self.private_api) is not bool:
            raise TypeError("dispatcher private_api must be a boolean or None")
        backend = _optional_bounded_text(self.backend, field="capability.dispatcher.backend", maximum=256)
        if self.available and backend is None:
            raise ValueError("available dispatcher capability requires a backend")
        object.__setattr__(self, "backend", backend)

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> DispatcherCapability:
        """Parse an exact dispatcher capability object."""

        if set(value) != {"available", "backend", "private_api"}:
            raise ValueError("dispatcher capability fields do not match the schema")
        private_api_value = value["private_api"]
        private_api = (
            None
            if private_api_value is None
            else _require_bool(private_api_value, field="capability.dispatcher.private_api")
        )
        return cls(
            available=_require_bool(value["available"], field="capability.dispatcher.available"),
            backend=_optional_bounded_text(
                value["backend"],
                field="capability.dispatcher.backend",
                maximum=256,
            ),
            private_api=private_api,
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the JSON representation of dispatcher capability."""

        return {"available": self.available, "backend": self.backend, "private_api": self.private_api}


@dataclass(frozen=True)
class CapabilityReport:
    """Discoverable operations, limits, security, and dispatcher state."""

    protocols: tuple[str, ...]
    operations: tuple[OperationCapability, ...]
    limits: CapabilityLimits
    security: SecurityCapabilities
    dispatcher: DispatcherCapability

    def __post_init__(self) -> None:
        """Validate uniqueness and cross-field capability invariants."""

        protocols = tuple(self.protocols)
        if not protocols or len(protocols) != len(set(protocols)):
            raise ValueError("capability protocols must be a non-empty unique tuple")
        for protocol in protocols:
            _require_bounded_text(protocol, field="capability.protocol", maximum=128)
        operations = tuple(self.operations)
        names = tuple(operation.name for operation in operations)
        if len(names) != len(set(names)):
            raise ValueError("capability operation names must be unique")
        if any(
            operation.available and operation.dispatcher_required and not self.dispatcher.available
            for operation in operations
        ):
            raise ValueError("dispatcher-required operation cannot be available without a dispatcher")
        write_available = any(operation.available and operation.risk is RiskLevel.WRITE for operation in operations)
        if self.security.write_operations is not write_available:
            raise ValueError("write operation security flag is inconsistent with operation availability")
        object.__setattr__(self, "protocols", protocols)
        object.__setattr__(self, "operations", operations)

    @classmethod
    def from_registry(
        cls,
        *,
        available_operations: Iterable[str],
        dispatcher: DispatcherCapability,
        max_pending_requests: int,
        gui_concurrency: int,
        registry: OperationRegistry = DEFAULT_OPERATION_REGISTRY,
    ) -> CapabilityReport:
        """Build a safe capability report from fixed registry and runtime probes."""

        available = frozenset(available_operations)
        unknown = available.difference(registry)
        if unknown:
            raise ValueError("available operations contain names outside the fixed registry")
        operations = tuple(
            OperationCapability(
                name=spec.name,
                risk=spec.risk,
                available=spec.name in available,
                default_deadline_ms=spec.default_deadline_ms,
                dispatcher_required=spec.dispatcher_required,
            )
            for spec in registry.values()
        )
        return cls(
            protocols=(PROTOCOL,),
            operations=operations,
            limits=CapabilityLimits(
                max_request_bytes=MAX_REQUEST_BYTES,
                max_response_bytes=MAX_RESPONSE_BYTES,
                min_deadline_ms=MIN_DEADLINE_MS,
                max_deadline_ms=MAX_DEADLINE_MS,
                max_pending_requests=max_pending_requests,
                gui_concurrency=gui_concurrency,
            ),
            security=SecurityCapabilities(
                loopback_only=True,
                bearer_token_required=True,
                raw_python=False,
                raw_ael=False,
                write_operations=any(
                    operation.available and operation.risk is RiskLevel.WRITE for operation in operations
                ),
            ),
            dispatcher=dispatcher,
        )

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> CapabilityReport:
        """Parse an exact capability report object."""

        if set(value) != {"protocols", "operations", "limits", "security", "dispatcher"}:
            raise ValueError("capability report fields do not match the schema")
        protocols = value["protocols"]
        operations = value["operations"]
        limits = value["limits"]
        security = value["security"]
        dispatcher = value["dispatcher"]
        if not isinstance(protocols, list):
            raise ValueError("capability protocols must be a string list")
        parsed_protocols = tuple(
            _require_bounded_text(item, field="capability.protocol", maximum=128) for item in protocols
        )
        if not isinstance(operations, list):
            raise ValueError("capability operations must be an object list")
        parsed_operations: list[OperationCapability] = []
        for item in operations:
            if not isinstance(item, Mapping):
                raise ValueError("capability operations must be an object list")
            parsed_operations.append(OperationCapability.from_dict(item))
        if not isinstance(limits, Mapping):
            raise ValueError("capability limits must be an object")
        if not isinstance(security, Mapping):
            raise ValueError("capability security must be an object")
        if not isinstance(dispatcher, Mapping):
            raise ValueError("capability dispatcher must be an object")
        return cls(
            protocols=parsed_protocols,
            operations=tuple(parsed_operations),
            limits=CapabilityLimits.from_dict(limits),
            security=SecurityCapabilities.from_dict(security),
            dispatcher=DispatcherCapability.from_dict(dispatcher),
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object matching the stable capability schema."""

        return {
            "protocols": list(self.protocols),
            "operations": [operation.to_dict() for operation in self.operations],
            "limits": self.limits.to_dict(),
            "security": self.security.to_dict(),
            "dispatcher": self.dispatcher.to_dict(),
        }


__all__ = [
    "MAX_REPORT_REASONS",
    "MAX_REPORT_TEXT_CODEPOINTS",
    "CapabilityLimits",
    "CapabilityReport",
    "DispatcherCapability",
    "HealthReport",
    "HealthState",
    "OperationCapability",
    "SecurityCapabilities",
]
