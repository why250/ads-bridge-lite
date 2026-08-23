"""Unit tests for the small typed ``ads_bridge.sdk`` public surface."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, assert_type

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.sdk as sdk_module  # noqa: E402
from ads_bridge._json import JSONValue  # noqa: E402
from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.errors import BridgeError, ErrorLayer  # noqa: E402
from ads_bridge.m4_myworkspace_target import (  # noqa: E402
    M5_SIMULATION_OPERATION,
    M5_SIMULATION_RESULT_SCHEMA,
)
from ads_bridge.operations import RiskLevel  # noqa: E402
from ads_bridge.parameter_handler import (  # noqa: E402
    PARAMETER_INSPECT_OPERATION,
    PARAMETER_PREVIEW_OPERATION,
)
from ads_bridge.parameter_validation import (  # noqa: E402
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValidator,
    ParameterValueKind,
    UnitConversion,
)
from ads_bridge.parameter_write import PARAMETER_WRITE_OPERATION, ParameterWriteErrorCode  # noqa: E402
from ads_bridge.protocol import PROTOCOL, RequestEnvelope  # noqa: E402
from ads_bridge.results import ExecutionResult, ExecutionState  # noqa: E402
from ads_bridge.schematic import (  # noqa: E402
    InstanceSnapshot,
    ParameterOwnerKind,
    ParameterSnapshot,
    SchematicSnapshot,
)
from ads_bridge.sdk import (  # noqa: E402
    AdsSdk,
    ParameterApplyResult,
    ParameterCallResult,
    ParameterStateView,
    SdkResponseError,
    SimulationCallResult,
    SimulationResult,
)

REQUEST_ID = "5e6f063f-626c-4b8b-b8e2-8ec9aec54ef8"
VIEW = CatalogReference("/workspace", "Library", "Cell", "schematic")
DEFINITION = CatalogReference("/workspace", "ads_sources", "V_DC", "symbol")
TARGET = ParameterTarget(VIEW, "SRC1", "Vdc", DEFINITION)
CONSTRAINT = ParameterConstraint(
    name="fixture.src1.vdc",
    provenance="ads2025-test-fixture/1",
    target=TARGET,
    value_kind=ParameterValueKind.DECIMAL,
    writable=True,
    canonical_unit="V",
    units=(UnitConversion("V", "1"), UnitConversion("mV", "0.001")),
    minimum="0",
    maximum="5",
)
REGISTRY = ParameterConstraintRegistry((CONSTRAINT,))


def _snapshot(value: str) -> SchematicSnapshot:
    return SchematicSnapshot(
        target=VIEW,
        include_parameter_values=True,
        instances=(InstanceSnapshot("SRC1", DEFINITION, 1, 0),),
        nets=(),
        pins=(),
        parameters=(ParameterSnapshot(ParameterOwnerKind.INSTANCE, "SRC1", "Vdc", value),),
    )


def _state(value: str = "1000 mV") -> dict[str, JSONValue]:
    return ParameterValidator(REGISTRY).inspect(_snapshot(value), CONSTRAINT.name).to_dict()


def _apply_result(*, succeeded: bool = True) -> dict[str, JSONValue]:
    before = _state("1000 mV")
    after = _state("2 V") if succeeded else None
    outcome = "succeeded" if succeeded else "failed_no_change"
    error_code = None if succeeded else ParameterWriteErrorCode.VALIDATION_FAILED.value
    return {
        "schema": "ads-bridge-parameter-write-result/1",
        "operation": PARAMETER_WRITE_OPERATION,
        "outcome": outcome,
        "succeeded": succeeded,
        "automatic_retry_allowed": False,
        "error_code": error_code,
        "before": before,
        "after": after,
    }


def _request(operation: str) -> RequestEnvelope:
    if operation == PARAMETER_WRITE_OPERATION:
        risk = RiskLevel.WRITE
    elif operation in {M5_SIMULATION_OPERATION, "script.execute"}:
        risk = RiskLevel.RUN
    else:
        risk = RiskLevel.READ
    return RequestEnvelope(PROTOCOL, REQUEST_ID, operation, risk, 30_000, {}, {})


def _success(operation: str, data: Mapping[str, JSONValue]) -> ExecutionResult:
    request = _request(operation)
    return ExecutionResult.success(request, data=data)


class _Caller:
    def __init__(self, responses: Mapping[str, ExecutionResult]) -> None:
        self.responses = dict(responses)
        self.calls: list[tuple[str, Mapping[str, JSONValue] | None]] = []
        self.python_calls: list[tuple[str, int | None, str | None]] = []

    def call(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        raise AssertionError("read transport was not expected in this test")

    def call_sdk_operation(
        self,
        operation: str,
        *,
        payload: Mapping[str, JSONValue] | None = None,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        self.calls.append((operation, payload))
        return self.responses[operation]

    def execute_python(
        self,
        source: str,
        *,
        deadline_ms: int | None = None,
        request_id: str | None = None,
    ) -> ExecutionResult:
        self.python_calls.append((source, deadline_ms, request_id))
        return self.responses["script.execute"]


if TYPE_CHECKING:

    def _typing_contract(sdk: AdsSdk) -> None:
        assert_type(sdk.execute_python("bridge_result = None"), ExecutionResult)
        assert_type(sdk.parameters.inspect(CONSTRAINT.name), ParameterCallResult[ParameterStateView])
        assert_type(sdk.parameters.set(CONSTRAINT.name, "2 V"), ParameterCallResult[ParameterApplyResult])
        assert_type(sdk.simulation.run(), SimulationCallResult)


class AdsSdkTests(unittest.TestCase):
    """Verify the curated API and typed parsing."""

    def test_sdk_module_has_one_small_explicit_public_surface(self) -> None:
        self.assertEqual(
            sdk_module.__all__,
            [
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
            ],
        )

    def test_execute_python_delegates_to_the_existing_script_transport(self) -> None:
        source = "from keysight.ads import de\nbridge_result = {'ready': de.is_pde_app()}"
        response = _success("script.execute", {"result": {"ready": True}})
        caller = _Caller({"script.execute": response})

        result = AdsSdk(caller).execute_python(source, deadline_ms=12_000, request_id=REQUEST_ID)

        self.assertIs(result, response)
        self.assertEqual(caller.python_calls, [(source, 12_000, REQUEST_ID)])

    def test_inspect_preview_set_send_constraint_and_proposed_value(self) -> None:
        from ads_bridge.change_preview import ChangePreviewService

        preview = ChangePreviewService(REGISTRY).preview_proposal(
            _snapshot("1000 mV"),
            CONSTRAINT.name,
            "2 V",
            operation=PARAMETER_WRITE_OPERATION,
        )
        caller = _Caller(
            {
                PARAMETER_INSPECT_OPERATION: _success(PARAMETER_INSPECT_OPERATION, _state()),
                PARAMETER_PREVIEW_OPERATION: _success(PARAMETER_PREVIEW_OPERATION, preview.to_dict()),
                PARAMETER_WRITE_OPERATION: _success(PARAMETER_WRITE_OPERATION, _apply_result()),
            }
        )
        sdk = AdsSdk(caller)

        inspected = sdk.parameters.inspect(CONSTRAINT.name)
        assert inspected.value is not None
        previewed = sdk.parameters.preview(CONSTRAINT.name, "2 V")
        assert previewed.value is not None
        written = sdk.parameters.set(CONSTRAINT.name, "2 V")

        self.assertTrue(written.ok)
        self.assertIsNotNone(written.value)
        self.assertEqual(inspected.value.current.value, "1")
        self.assertEqual(previewed.value.proposed.value, "2")
        self.assertEqual(
            [operation for operation, _payload in caller.calls],
            [PARAMETER_INSPECT_OPERATION, PARAMETER_PREVIEW_OPERATION, PARAMETER_WRITE_OPERATION],
        )
        self.assertEqual(caller.calls[-1][1], {"constraint_name": CONSTRAINT.name, "proposed": "2 V"})

    def test_failed_set_preserves_typed_attempt_details(self) -> None:
        failure_data = _apply_result(succeeded=False)
        error = BridgeError.from_code(
            ParameterWriteErrorCode.VALIDATION_FAILED.value,
            "The parameter write failed.",
            details={"parameter_write_result": failure_data},
            layer=ErrorLayer.POLICY,
        )
        failed = ExecutionResult.failure(
            request_id=REQUEST_ID,
            operation=PARAMETER_WRITE_OPERATION,
            error=error,
            execution_state=ExecutionState.COMPLETED,
        )

        result = AdsSdk(_Caller({PARAMETER_WRITE_OPERATION: failed})).parameters.set(CONSTRAINT.name, "2 V")

        self.assertFalse(result.ok)
        self.assertIsNotNone(result.value)
        self.assertIs(result.value.error_code if result.value else None, ParameterWriteErrorCode.VALIDATION_FAILED)

    def test_malformed_success_and_failure_details_fail_closed(self) -> None:
        malformed_success = _success(PARAMETER_INSPECT_OPERATION, {"schema": "wrong"})
        with self.assertRaises(SdkResponseError):
            AdsSdk(_Caller({PARAMETER_INSPECT_OPERATION: malformed_success})).parameters.inspect(CONSTRAINT.name)

        error = BridgeError.from_code(
            "VALIDATION_FAILED",
            "failed",
            details={"parameter_write_result": {"schema": "wrong"}},
        )
        malformed_failure = ExecutionResult.failure(
            request_id=REQUEST_ID,
            operation=PARAMETER_WRITE_OPERATION,
            error=error,
            execution_state=ExecutionState.COMPLETED,
        )
        with self.assertRaises(SdkResponseError):
            AdsSdk(_Caller({PARAMETER_WRITE_OPERATION: malformed_failure})).parameters.set(CONSTRAINT.name, "2 V")

    def test_fixed_simulation_returns_one_typed_dc_value(self) -> None:
        data: dict[str, JSONValue] = {
            "schema": M5_SIMULATION_RESULT_SCHEMA,
            "operation": M5_SIMULATION_OPERATION,
            "target": VIEW.to_dict(),
            "simulation_completed": True,
            "dataset_name": "m5_minimal.ds",
            "varblock": "Sweep1.DC1.DC",
            "ibb_amperes": 20e-6,
            "vce_volts": 0.0,
            "variable": "IC.i",
            "value_amperes": -6.263984142660266e-05,
        }
        caller = _Caller({M5_SIMULATION_OPERATION: _success(M5_SIMULATION_OPERATION, data)})

        result = AdsSdk(caller).simulation.run(deadline_ms=30_000)

        self.assertTrue(result.ok)
        self.assertIsInstance(result.value, SimulationResult)
        assert result.value is not None
        self.assertEqual(result.value.target, VIEW)
        self.assertEqual(result.value.value_amperes, -6.263984142660266e-05)
        self.assertEqual(caller.calls, [(M5_SIMULATION_OPERATION, {})])

    def test_fixed_simulation_malformed_success_fails_closed(self) -> None:
        malformed = _success(M5_SIMULATION_OPERATION, {"schema": M5_SIMULATION_RESULT_SCHEMA})
        with self.assertRaises(SdkResponseError):
            AdsSdk(_Caller({M5_SIMULATION_OPERATION: malformed})).simulation.run()


if __name__ == "__main__":
    unittest.main()
