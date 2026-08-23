"""Public Python SDK for core ADS execution and the frozen typed proofs."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar, cast

from ads_bridge._json import JSONValue
from ads_bridge.catalog import CatalogReference
from ads_bridge.change_preview import ChangePreview
from ads_bridge.client import AdsClient, ForwardedAdsClient
from ads_bridge.facade import AdsReadClient
from ads_bridge.m4_myworkspace_target import M5_SIMULATION_OPERATION, M5_SIMULATION_RESULT_SCHEMA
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
    WriteOutcome,
)
from ads_bridge.results import ExecutionResult

_CONSTRAINT_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")


class SdkResponseError(RuntimeError):
    """A successful transport response violated a typed SDK result schema."""


def _finite_float(value: object, *, field: str) -> float:
    if type(value) not in {int, float}:
        raise ValueError(f"{field} must be a finite number")
    parsed = float(cast(int | float, value))
    if not math.isfinite(parsed):
        raise ValueError(f"{field} must be a finite number")
    return parsed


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

    def execute_python(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute Python through the existing script execution operation."""


@dataclass(frozen=True)
class ParameterStateView:
    """Client-side current state without server-owned constraint construction data."""

    constraint_name: str
    constraint_provenance: str
    target: ParameterTarget
    current: NormalizedParameterValue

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

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ParameterStateView:
        """Parse one exact ``ads-bridge-parameter-state/1`` object."""

        expected = {
            "schema",
            "constraint_name",
            "constraint_provenance",
            "target",
            "current",
        }
        if set(value) != expected or value["schema"] != PARAMETER_STATE_SCHEMA:
            raise ValueError("parameter state fields do not match the fixed schema")
        constraint_name = value["constraint_name"]
        provenance = value["constraint_provenance"]
        target = value["target"]
        current = value["current"]
        if not all(isinstance(item, str) for item in (constraint_name, provenance)):
            raise ValueError("parameter state string field has an invalid type")
        if not isinstance(target, Mapping) or not isinstance(current, Mapping):
            raise ValueError("parameter state nested model must be an object")
        return cls(
            constraint_name=cast(str, constraint_name),
            constraint_provenance=cast(str, provenance),
            target=ParameterTarget.from_dict(cast(Mapping[str, object], target)),
            current=NormalizedParameterValue.from_dict(cast(Mapping[str, object], current)),
        )


@dataclass(frozen=True)
class ParameterApplyResult:
    """Typed summary of a successful, failed, partial, or uncertain write attempt."""

    outcome: WriteOutcome
    succeeded: bool
    error_code: ParameterWriteErrorCode | None
    before: ParameterStateView | None
    after: ParameterStateView | None

    def __post_init__(self) -> None:
        """Keep public success claims internally consistent."""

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
        if self.succeeded and (self.before is None or self.after is None):
            raise ValueError("successful parameter apply requires before and after values")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ParameterApplyResult:
        """Parse one exact parameter-write result."""

        expected = {
            "schema",
            "operation",
            "outcome",
            "succeeded",
            "automatic_retry_allowed",
            "error_code",
            "before",
            "after",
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
        if not isinstance(outcome_value, str) or type(succeeded) is not bool:
            raise ValueError("parameter apply outcome or success field is invalid")
        if error_code_value is not None and not isinstance(error_code_value, str):
            raise ValueError("parameter apply error_code is invalid")
        try:
            outcome = WriteOutcome(outcome_value)
            error_code = None if error_code_value is None else ParameterWriteErrorCode(error_code_value)
        except ValueError as exc:
            raise ValueError("parameter apply enum field is unsupported") from exc
        return cls(
            outcome=outcome,
            succeeded=succeeded,
            error_code=error_code,
            before=_optional_state(value["before"], field="before"),
            after=_optional_state(value["after"], field="after"),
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


@dataclass(frozen=True)
class SimulationResult:
    """The one DC value returned by the fixed real M5 simulation."""

    target: CatalogReference
    dataset_name: str
    varblock: str
    ibb_amperes: float
    vce_volts: float
    variable: str
    value_amperes: float

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> SimulationResult:
        """Parse the exact fixed simulation result schema."""

        expected = {
            "schema",
            "operation",
            "target",
            "simulation_completed",
            "dataset_name",
            "varblock",
            "ibb_amperes",
            "vce_volts",
            "variable",
            "value_amperes",
        }
        if (
            set(value) != expected
            or value["schema"] != M5_SIMULATION_RESULT_SCHEMA
            or value["operation"] != M5_SIMULATION_OPERATION
            or value["simulation_completed"] is not True
        ):
            raise ValueError("simulation result fields do not match the fixed schema")
        target = value["target"]
        strings = (value["dataset_name"], value["varblock"], value["variable"])
        if not isinstance(target, Mapping) or not all(isinstance(item, str) and item for item in strings):
            raise ValueError("simulation result target or name field is invalid")
        ibb_amperes = _finite_float(value["ibb_amperes"], field="ibb_amperes")
        vce_volts = _finite_float(value["vce_volts"], field="vce_volts")
        value_amperes = _finite_float(value["value_amperes"], field="value_amperes")
        return cls(
            target=CatalogReference.from_dict(cast(Mapping[str, object], target)),
            dataset_name=cast(str, strings[0]),
            varblock=cast(str, strings[1]),
            ibb_amperes=ibb_amperes,
            vce_volts=vce_volts,
            variable=cast(str, strings[2]),
            value_amperes=value_amperes,
        )


@dataclass(frozen=True)
class SimulationCallResult:
    """Preserve transport completion beside the fixed typed simulation value."""

    execution: ExecutionResult
    value: SimulationResult | None

    def __post_init__(self) -> None:
        if not isinstance(self.execution, ExecutionResult):
            raise TypeError("simulation call result requires an ExecutionResult")
        if self.execution.ok and self.value is None:
            raise ValueError("successful simulation calls require a typed value")

    @property
    def ok(self) -> bool:
        return self.execution.ok


class AdsSimulationClient:
    """Run the single fixed real simulation exposed for M5."""

    def __init__(self, caller: SdkOperationCaller) -> None:
        if not callable(getattr(caller, "call_sdk_operation", None)):
            raise TypeError("simulation client caller must provide call_sdk_operation")
        self._caller = caller

    def run(
        self,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> SimulationCallResult:
        """Generate, run, and read the one approved MyWorkspace simulation."""

        result = self._caller.call_sdk_operation(
            M5_SIMULATION_OPERATION,
            payload={},
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        if not result.ok:
            return SimulationCallResult(result, None)
        data = result.data
        if data is None:  # pragma: no cover - enforced by ExecutionResult
            raise SdkResponseError("successful simulation result did not contain data")
        try:
            parsed = SimulationResult.from_dict(data)
        except (TypeError, ValueError) as exc:
            raise SdkResponseError("successful simulation result violates the typed schema") from exc
        return SimulationCallResult(result, parsed)


class AdsParameterClient:
    """Typed inspect, preview, and set facade for one allowlisted parameter."""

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
        constraint_name: str,
        proposed: bool | int | str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ParameterCallResult[ChangePreview]:
        """Show current and proposed values. This does not authorize a write."""

        result = self._caller.call_sdk_operation(
            PARAMETER_PREVIEW_OPERATION,
            payload={"constraint_name": constraint_name, "proposed": proposed},
            deadline_ms=deadline_ms,
            request_id=request_id,
        )
        return _parse_success(result, ChangePreview.from_dict)

    def set(
        self,
        constraint_name: str,
        proposed: bool | int | str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ParameterCallResult[ParameterApplyResult]:
        """Write, save, and re-read one allowlisted parameter."""

        result = self._caller.call_sdk_operation(
            PARAMETER_WRITE_OPERATION,
            payload={"constraint_name": constraint_name, "proposed": proposed},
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
            raise SdkResponseError("parameter apply error details violate the typed schema") from exc
        return ParameterCallResult(result, parsed)


class AdsSdk:
    """Single public entry point for ADS Python execution and typed conveniences."""

    def __init__(self, caller: SdkOperationCaller) -> None:
        """Compose typed facades without opening a socket or starting a process."""

        if (
            not callable(getattr(caller, "call", None))
            or not callable(getattr(caller, "call_sdk_operation", None))
            or not callable(getattr(caller, "execute_python", None))
        ):
            raise TypeError("AdsSdk caller does not implement the strict SDK transport")
        self._caller = caller
        self._read = AdsReadClient(caller)
        self._parameters = AdsParameterClient(caller)
        self._simulation = AdsSimulationClient(caller)

    @classmethod
    def local(cls, socket_path: str, *, timeout_seconds: float = 20.0) -> AdsSdk:
        """Create an SDK for an explicit ADS-local owner-only socket."""

        return cls(AdsClient.local(socket_path, timeout_seconds=timeout_seconds))

    @classmethod
    def forwarded(cls, local_port: int, *, timeout_seconds: float = 20.0) -> AdsSdk:
        """Create an SDK for an already-verified loopback SSH forwarding."""

        return cls(ForwardedAdsClient(local_port, timeout_seconds=timeout_seconds))

    def execute_python(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        """Execute self-contained Python in the running ADS GUI runtime.

        Each call receives a fresh namespace and must assign ``bridge_result``
        to a value supported by the bounded JSON model.
        """

        return self._caller.execute_python(
            source,
            deadline_ms=deadline_ms,
            request_id=request_id,
        )

    @property
    def read(self) -> AdsReadClient:
        """Return the existing typed read facade."""

        return self._read

    @property
    def parameters(self) -> AdsParameterClient:
        """Return the typed allowlisted parameter facade."""

        return self._parameters

    @property
    def simulation(self) -> AdsSimulationClient:
        """Return the one fixed M5 simulation operation."""

        return self._simulation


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


__all__ = [
    "AdsParameterClient",
    "AdsSimulationClient",
    "AdsSdk",
    "ChangePreview",
    "NormalizedParameterValue",
    "ParameterApplyResult",
    "ParameterCallResult",
    "ParameterStateView",
    "ParameterTarget",
    "SdkResponseError",
    "SimulationCallResult",
    "SimulationResult",
    "WriteOutcome",
]
