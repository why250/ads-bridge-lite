"""Small typed Python SDK facade for read and one parameter-write slice."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar, cast

from ads_bridge._json import JSONValue
from ads_bridge.change_preview import ChangePreview
from ads_bridge.client import AdsClient, ForwardedAdsClient
from ads_bridge.facade import AdsReadClient
from ads_bridge.parameter_handler import PARAMETER_INSPECT_OPERATION, PARAMETER_PREVIEW_OPERATION
from ads_bridge.parameter_validation import (
    PARAMETER_STATE_SCHEMA,
    NormalizedParameterValue,
    ParameterTarget,
)
from ads_bridge.parameter_write import (
    PARAMETER_WRITE_OPERATION,
    PARAMETER_WRITE_RESULT_SCHEMA,
    ParameterWriteErrorCode,
)
from ads_bridge.results import ExecutionResult
from ads_bridge.write_boundary import RecoveryRequirement, WriteOutcome

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_CONSTRAINT_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")


class SdkResponseError(RuntimeError):
    """A successful transport response violated a typed SDK result schema."""


class SdkOperationCaller(Protocol):
    """Strict transport surface consumed by ``AdsSdk``."""

    def call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Call one default-registry operation."""

    def call_sdk_operation(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Call one operation registered for the typed SDK slice."""


@dataclass(frozen=True)
class ParameterStateView:
    """Client-side current state without server-owned constraint construction data."""

    constraint_name: str
    constraint_provenance: str
    target: ParameterTarget
    current: NormalizedParameterValue
    fingerprint: str

    def __post_init__(self) -> None:
        """Validate the bounded exact state returned by the Bridge."""

        if (
            not isinstance(self.constraint_name, str)
            or len(self.constraint_name) > 128
            or _CONSTRAINT_NAME_PATTERN.fullmatch(self.constraint_name) is None
        ):
            raise ValueError("parameter state constraint_name is invalid")
        if (
            not isinstance(self.constraint_provenance, str)
            or not 1 <= len(self.constraint_provenance) <= 512
            or any(ord(character) < 32 or ord(character) == 127 for character in self.constraint_provenance)
        ):
            raise ValueError("parameter state provenance is invalid")
        if not isinstance(self.target, ParameterTarget):
            raise TypeError("parameter state target must be a ParameterTarget")
        if not isinstance(self.current, NormalizedParameterValue):
            raise TypeError("parameter state current value must be normalized")
        _require_sha256(self.fingerprint, field="parameter state fingerprint")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ParameterStateView:
        """Parse one exact ``ads-bridge-parameter-state/1`` object."""

        expected = {
            "schema",
            "constraint_name",
            "constraint_provenance",
            "target",
            "current",
            "fingerprint",
        }
        if set(value) != expected or value["schema"] != PARAMETER_STATE_SCHEMA:
            raise ValueError("parameter state fields do not match the fixed schema")
        constraint_name = value["constraint_name"]
        provenance = value["constraint_provenance"]
        target = value["target"]
        current = value["current"]
        fingerprint = value["fingerprint"]
        if not all(isinstance(item, str) for item in (constraint_name, provenance, fingerprint)):
            raise ValueError("parameter state string field has an invalid type")
        if not isinstance(target, Mapping) or not isinstance(current, Mapping):
            raise ValueError("parameter state nested model must be an object")
        return cls(
            constraint_name=cast(str, constraint_name),
            constraint_provenance=cast(str, provenance),
            target=ParameterTarget.from_dict(cast(Mapping[str, object], target)),
            current=NormalizedParameterValue.from_dict(cast(Mapping[str, object], current)),
            fingerprint=cast(str, fingerprint),
        )


@dataclass(frozen=True)
class ParameterApplyResult:
    """Typed summary of a successful, failed, partial, or uncertain write attempt."""

    outcome: WriteOutcome
    succeeded: bool
    error_code: ParameterWriteErrorCode | None
    before: ParameterStateView | None
    after: ParameterStateView | None
    save_result_identity_sha256: str | None
    re_read_result_identity_sha256: str | None
    audit_trace_sha256: str
    recovery_requirements: tuple[RecoveryRequirement, ...]

    def __post_init__(self) -> None:
        """Keep public success and recovery claims internally consistent."""

        if not isinstance(self.outcome, WriteOutcome):
            raise TypeError("parameter apply outcome must be a WriteOutcome")
        if type(self.succeeded) is not bool or self.succeeded != (self.outcome is WriteOutcome.SUCCEEDED):
            raise ValueError("parameter apply succeeded flag does not match the outcome")
        if self.error_code is not None and not isinstance(self.error_code, ParameterWriteErrorCode):
            raise TypeError("parameter apply error_code is invalid")
        if self.succeeded != (self.error_code is None):
            raise ValueError("parameter apply error presence does not match success")
        for state in (self.before, self.after):
            if state is not None and not isinstance(state, ParameterStateView):
                raise TypeError("parameter apply state must be a ParameterStateView or None")
        for digest, field in (
            (self.save_result_identity_sha256, "save result identity"),
            (self.re_read_result_identity_sha256, "re-read result identity"),
        ):
            if digest is not None:
                _require_sha256(digest, field=field)
        _require_sha256(self.audit_trace_sha256, field="audit trace")
        if not isinstance(self.recovery_requirements, tuple) or not all(
            isinstance(item, RecoveryRequirement) for item in self.recovery_requirements
        ):
            raise TypeError("parameter apply recovery requirements are invalid")
        if len(set(self.recovery_requirements)) != len(self.recovery_requirements):
            raise ValueError("parameter apply recovery requirements must be unique")
        if self.succeeded and (
            self.before is None
            or self.after is None
            or self.save_result_identity_sha256 is None
            or self.re_read_result_identity_sha256 is None
            or self.recovery_requirements
        ):
            raise ValueError("successful parameter apply requires complete evidence without recovery")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ParameterApplyResult:
        """Parse one exact parameter-write result and its recovery summary."""

        expected = {
            "schema",
            "operation",
            "outcome",
            "succeeded",
            "automatic_retry_allowed",
            "error_code",
            "before",
            "after",
            "save_result_identity_sha256",
            "re_read_result_identity_sha256",
            "audit_trace_sha256",
            "write_boundary",
        }
        if (
            set(value) != expected
            or value["schema"] != PARAMETER_WRITE_RESULT_SCHEMA
            or value["operation"] != PARAMETER_WRITE_OPERATION
            or value["automatic_retry_allowed"] is not False
        ):
            raise ValueError("parameter apply fields do not match the fixed schema")
        outcome_value = value["outcome"]
        succeeded = value["succeeded"]
        error_code_value = value["error_code"]
        boundary = value["write_boundary"]
        if not isinstance(outcome_value, str) or type(succeeded) is not bool:
            raise ValueError("parameter apply outcome or success field is invalid")
        if error_code_value is not None and not isinstance(error_code_value, str):
            raise ValueError("parameter apply error_code is invalid")
        if not isinstance(boundary, Mapping):
            raise ValueError("parameter apply write boundary must be an object")
        if boundary.get("outcome") != outcome_value or boundary.get("succeeded") is not succeeded:
            raise ValueError("parameter apply boundary summary does not match")
        recovery_values = boundary.get("recovery_requirements")
        if not isinstance(recovery_values, list) or not all(isinstance(item, str) for item in recovery_values):
            raise ValueError("parameter apply recovery requirements are invalid")
        try:
            outcome = WriteOutcome(outcome_value)
            error_code = None if error_code_value is None else ParameterWriteErrorCode(error_code_value)
            recovery = tuple(RecoveryRequirement(item) for item in recovery_values)
        except ValueError as exc:
            raise ValueError("parameter apply enum field is unsupported") from exc
        return cls(
            outcome=outcome,
            succeeded=cast(bool, succeeded),
            error_code=error_code,
            before=_optional_state(value["before"], field="before"),
            after=_optional_state(value["after"], field="after"),
            save_result_identity_sha256=_optional_digest(
                value["save_result_identity_sha256"], field="save result identity"
            ),
            re_read_result_identity_sha256=_optional_digest(
                value["re_read_result_identity_sha256"], field="re-read result identity"
            ),
            audit_trace_sha256=_required_digest(value["audit_trace_sha256"], field="audit trace"),
            recovery_requirements=recovery,
        )


ParameterValue = TypeVar("ParameterValue")


@dataclass(frozen=True)
class ParameterCallResult(Generic[ParameterValue]):
    """Preserve the formal execution envelope beside a parsed typed value."""

    execution: ExecutionResult
    value: ParameterValue | None

    def __post_init__(self) -> None:
        """Require a typed value for every successful execution."""

        if not isinstance(self.execution, ExecutionResult):
            raise TypeError("parameter call result requires an ExecutionResult")
        if self.execution.ok and self.value is None:
            raise ValueError("successful parameter calls require a typed value")

    @property
    def ok(self) -> bool:
        """Return whether the formal execution succeeded."""

        return self.execution.ok


class AdsParameterClient:
    """Typed inspect, preview, and apply facade for one allowlisted parameter."""

    def __init__(self, caller: SdkOperationCaller) -> None:
        """Store a strict transport without performing I/O."""

        if not callable(getattr(caller, "call_sdk_operation", None)):
            raise TypeError("parameter client caller must provide call_sdk_operation")
        self._caller = caller

    def inspect(
        self,
        constraint_name: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ParameterCallResult[ParameterStateView]:
        """Read the current state of one server-owned allowlisted constraint."""

        result = self._caller.call_sdk_operation(
            PARAMETER_INSPECT_OPERATION,
            payload={"constraint_name": constraint_name},
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        return _parse_success(result, ParameterStateView.from_dict)

    def preview(
        self,
        state: ParameterStateView,
        proposed: bool | int | str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ParameterCallResult[ChangePreview]:
        """Create a non-authorizing preview bound to an inspected state."""

        if not isinstance(state, ParameterStateView):
            raise TypeError("parameter preview requires a ParameterStateView")
        result = self._caller.call_sdk_operation(
            PARAMETER_PREVIEW_OPERATION,
            payload={
                "constraint_name": state.constraint_name,
                "proposed": proposed,
                "expected_current_fingerprint": state.fingerprint,
            },
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        return _parse_success(result, ChangePreview.from_dict)

    def apply(
        self,
        preview: ChangePreview,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ParameterCallResult[ParameterApplyResult]:
        """Apply one preview after mandatory fresh server-side revalidation."""

        if not isinstance(preview, ChangePreview) or preview.operation != PARAMETER_WRITE_OPERATION:
            raise TypeError("parameter apply requires a parameter-write ChangePreview")
        result = self._caller.call_sdk_operation(
            PARAMETER_WRITE_OPERATION,
            payload={
                "constraint_name": preview.constraint_name,
                "proposed": _preview_proposed_input(preview),
                "expected_current_fingerprint": preview.expected_current_fingerprint,
                "expected_preview_fingerprint": preview.preview_sha256,
            },
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        if result.ok:
            return _parse_success(result, ParameterApplyResult.from_dict)
        details = None if result.error is None else result.error.details.get("parameter_write_result")
        if details is None:
            return ParameterCallResult(result, None)
        if not isinstance(details, Mapping):
            raise SdkResponseError("parameter apply error details violate the fixed schema")
        try:
            parsed = ParameterApplyResult.from_dict(details)
        except (TypeError, ValueError) as exc:
            raise SdkResponseError("parameter apply error details violate the fixed schema") from exc
        return ParameterCallResult(result, parsed)


class AdsSdk:
    """Single typed entry point for existing read APIs and parameter operations."""

    def __init__(self, caller: SdkOperationCaller) -> None:
        """Compose typed facades without opening a socket or starting a process."""

        if not callable(getattr(caller, "call", None)) or not callable(getattr(caller, "call_sdk_operation", None)):
            raise TypeError("AdsSdk caller does not implement the strict SDK transport")
        self._read = AdsReadClient(caller)
        self._parameters = AdsParameterClient(caller)

    @classmethod
    def local(cls, socket_path: str, *, timeout_seconds: float = 20.0) -> AdsSdk:
        """Create an SDK for an explicit ADS-local owner-only socket."""

        return cls(AdsClient.local(socket_path, timeout_seconds=timeout_seconds))

    @classmethod
    def forwarded(cls, local_port: int, *, timeout_seconds: float = 20.0) -> AdsSdk:
        """Create an SDK for an already-verified loopback SSH forwarding."""

        return cls(ForwardedAdsClient(local_port, timeout_seconds=timeout_seconds))

    @property
    def read(self) -> AdsReadClient:
        """Return the existing typed read facade."""

        return self._read

    @property
    def parameters(self) -> AdsParameterClient:
        """Return the typed allowlisted parameter facade."""

        return self._parameters


def _parse_success(
    result: ExecutionResult,
    parser: Callable[[Mapping[str, object]], ParameterValue],
) -> ParameterCallResult[ParameterValue]:
    if not result.ok:
        return ParameterCallResult(result, None)
    data = result.data
    if data is None:  # pragma: no cover - enforced by ExecutionResult
        raise SdkResponseError("successful parameter result did not contain data")
    try:
        parsed = parser(data)
    except (TypeError, ValueError) as exc:
        raise SdkResponseError("successful parameter result violates the typed schema") from exc
    return ParameterCallResult(result, parsed)


def _optional_state(value: object, *, field: str) -> ParameterStateView | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError(f"parameter apply {field} state must be an object or null")
    return ParameterStateView.from_dict(value)


def _preview_proposed_input(preview: ChangePreview) -> bool | int | str:
    value = preview.proposed.value
    unit = preview.proposed.unit
    if unit is not None:
        if not isinstance(value, str):  # pragma: no cover - normalized model owns this invariant
            raise RuntimeError("unit-bearing preview value is not a string")
        return f"{value} {unit}"
    return value


def _optional_digest(value: object, *, field: str) -> str | None:
    if value is None:
        return None
    return _required_digest(value, field=field)


def _required_digest(value: object, *, field: str) -> str:
    _require_sha256(value, field=field)
    return cast(str, value)


def _require_sha256(value: object, *, field: str) -> None:
    if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")


__all__ = [
    "AdsParameterClient",
    "AdsSdk",
    "ChangePreview",
    "NormalizedParameterValue",
    "ParameterApplyResult",
    "ParameterCallResult",
    "ParameterStateView",
    "ParameterTarget",
    "SdkResponseError",
    "WriteOutcome",
]
