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
from ads_bridge.change_preview import ChangePreview, ChangePreviewService  # noqa: E402
from ads_bridge.errors import BridgeError, ErrorLayer  # noqa: E402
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
from ads_bridge.policy import DEFAULT_DESIGN_POLICY  # noqa: E402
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


def _preview() -> dict[str, JSONValue]:
    validator = ParameterValidator(REGISTRY)
    snapshot = _snapshot("1000 mV")
    state = validator.inspect(snapshot, CONSTRAINT.name)
    change = validator.validate_change(
        snapshot,
        CONSTRAINT.name,
        "2 V",
        expected_current_fingerprint=state.fingerprint,
    )
    return (
        ChangePreviewService(REGISTRY, DEFAULT_DESIGN_POLICY)
        .create(
            change,
            operation=PARAMETER_WRITE_OPERATION,
        )
        .to_dict()
    )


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
        "save_result_identity_sha256": "a" * 64 if succeeded else None,
        "re_read_result_identity_sha256": "b" * 64 if succeeded else None,
        "audit_trace_sha256": "c" * 64,
        "write_boundary": {
            "outcome": outcome,
            "succeeded": succeeded,
            "recovery_requirements": [],
        },
    }


def _request(operation: str) -> RequestEnvelope:
    risk = RiskLevel.WRITE if operation == PARAMETER_WRITE_OPERATION else RiskLevel.READ
    return RequestEnvelope(PROTOCOL, REQUEST_ID, operation, risk, 30_000, {}, {})


def _success(operation: str, data: Mapping[str, JSONValue]) -> ExecutionResult:
    request = _request(operation)
    return ExecutionResult.success(request, data=data)


class _Caller:
    def __init__(self, responses: Mapping[str, ExecutionResult]) -> None:
        self.responses = dict(responses)
        self.calls: list[tuple[str, Mapping[str, JSONValue] | None]] = []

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


if TYPE_CHECKING:

    def _typing_contract(sdk: AdsSdk, preview: ChangePreview) -> None:
        assert_type(sdk.parameters.inspect(CONSTRAINT.name), ParameterCallResult[ParameterStateView])
        assert_type(sdk.parameters.apply(preview), ParameterCallResult[ParameterApplyResult])


class AdsSdkTests(unittest.TestCase):
    """Verify the curated API, typed parsing, and preview-bound request construction."""

    def test_sdk_module_has_one_small_explicit_public_surface(self) -> None:
        self.assertEqual(
            sdk_module.__all__,
            [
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
            ],
        )

    def test_inspect_preview_apply_builds_requests_from_typed_models(self) -> None:
        caller = _Caller(
            {
                PARAMETER_INSPECT_OPERATION: _success(PARAMETER_INSPECT_OPERATION, _state()),
                PARAMETER_PREVIEW_OPERATION: _success(PARAMETER_PREVIEW_OPERATION, _preview()),
                PARAMETER_WRITE_OPERATION: _success(PARAMETER_WRITE_OPERATION, _apply_result()),
            }
        )
        sdk = AdsSdk(caller)

        inspected = sdk.parameters.inspect(CONSTRAINT.name)
        assert inspected.value is not None
        previewed = sdk.parameters.preview(inspected.value, "2 V")
        assert previewed.value is not None
        applied = sdk.parameters.apply(previewed.value)

        self.assertTrue(applied.ok)
        self.assertIsNotNone(applied.value)
        self.assertEqual(
            [operation for operation, _payload in caller.calls],
            [
                PARAMETER_INSPECT_OPERATION,
                PARAMETER_PREVIEW_OPERATION,
                PARAMETER_WRITE_OPERATION,
            ],
        )
        apply_payload = caller.calls[-1][1]
        assert apply_payload is not None
        self.assertEqual(apply_payload["proposed"], "2 V")
        self.assertEqual(apply_payload["expected_preview_fingerprint"], previewed.value.preview_sha256)

    def test_failed_apply_preserves_typed_attempt_details(self) -> None:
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
        caller = _Caller({PARAMETER_WRITE_OPERATION: failed})
        preview = ChangePreviewService(REGISTRY, DEFAULT_DESIGN_POLICY).create(
            ParameterValidator(REGISTRY).validate_change(
                _snapshot("1000 mV"),
                CONSTRAINT.name,
                "2 V",
                expected_current_fingerprint=ParameterValidator(REGISTRY)
                .inspect(_snapshot("1000 mV"), CONSTRAINT.name)
                .fingerprint,
            ),
            operation=PARAMETER_WRITE_OPERATION,
        )

        result = AdsSdk(caller).parameters.apply(preview)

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
        preview = ChangePreviewService(REGISTRY, DEFAULT_DESIGN_POLICY).create(
            ParameterValidator(REGISTRY).validate_change(
                _snapshot("1000 mV"),
                CONSTRAINT.name,
                "2 V",
                expected_current_fingerprint=ParameterValidator(REGISTRY)
                .inspect(_snapshot("1000 mV"), CONSTRAINT.name)
                .fingerprint,
            ),
            operation=PARAMETER_WRITE_OPERATION,
        )
        with self.assertRaises(SdkResponseError):
            AdsSdk(_Caller({PARAMETER_WRITE_OPERATION: malformed_failure})).parameters.apply(preview)


if __name__ == "__main__":
    unittest.main()
