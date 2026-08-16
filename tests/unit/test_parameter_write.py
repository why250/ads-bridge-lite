"""Unit tests for the offline one-parameter write orchestrator."""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.change_preview import ChangePreviewService  # noqa: E402
from ads_bridge.parameter_validation import (  # noqa: E402
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValidator,
    ParameterValueKind,
    UnitConversion,
)
from ads_bridge.parameter_write import (  # noqa: E402
    PARAMETER_WRITE_RESULT_SCHEMA,
    HostCallReceipt,
    InMemoryParameterWriteReconciliationGate,
    ParameterWriteCallFailed,
    ParameterWriteCompletionUnknown,
    ParameterWriteErrorCode,
    ParameterWriteExecutor,
    ParameterWriteRequest,
    ServerOwnedParameterPreviewVerifier,
    SnapshotReadReceipt,
)
from ads_bridge.policy import DEFAULT_DESIGN_POLICY  # noqa: E402
from ads_bridge.schematic import (  # noqa: E402
    InstanceSnapshot,
    ParameterOwnerKind,
    ParameterSnapshot,
    SchematicSnapshot,
)
from ads_bridge.write_boundary import WriteOutcome, WriteStage, WriteStageStatus  # noqa: E402

REQUEST_ID = "5e6f063f-626c-4b8b-b8e2-8ec9aec54ef8"
SECOND_REQUEST_ID = "c19b67e9-ed3d-4c2a-a855-54245851835b"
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


def _digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _snapshot(value: str) -> SchematicSnapshot:
    return SchematicSnapshot(
        target=VIEW,
        include_parameter_values=True,
        instances=(InstanceSnapshot("SRC1", DEFINITION, 1, 0),),
        nets=(),
        pins=(),
        parameters=(ParameterSnapshot(ParameterOwnerKind.INSTANCE, "SRC1", "Vdc", value),),
    )


def _read_receipt(value: str, label: str) -> SnapshotReadReceipt:
    return SnapshotReadReceipt(_snapshot(value), _digest([label, "evidence"]), _digest([label, "identity"]))


class _Adapter:
    def __init__(self, current: str = "1000 mV", after: str = "2 V") -> None:
        self.current = current
        self.after = after
        self.calls: list[str] = []
        self.failures: dict[str, Exception] = {}

    def _return(self, call: str, receipt: HostCallReceipt) -> HostCallReceipt:
        self.calls.append(call)
        failure = self.failures.get(call)
        if failure is not None:
            raise failure
        return receipt

    def read_fresh_snapshot(self, target: ParameterTarget) -> SnapshotReadReceipt:
        self.calls.append("read_fresh")
        failure = self.failures.get("read_fresh")
        if failure is not None:
            raise failure
        if target != TARGET:
            raise AssertionError("executor read an unexpected target")
        return _read_receipt(self.current, "fresh")

    def open_transaction(self, view: CatalogReference) -> HostCallReceipt:
        return self._return("open", HostCallReceipt(_digest("open")))

    def mutate_parameter(self, target: ParameterTarget, proposed: object) -> HostCallReceipt:
        if target != TARGET:
            raise AssertionError("executor mutated an unexpected target")
        if getattr(proposed, "value", None) != "2":
            raise AssertionError("executor mutated with an unexpected normalized value")
        return self._return("mutate", HostCallReceipt(_digest("mutate")))

    def apply_parameter_update(self, view: CatalogReference) -> HostCallReceipt:
        return self._return("update", HostCallReceipt(_digest("update")))

    def rollback_transaction(self, view: CatalogReference) -> HostCallReceipt:
        if view != VIEW:
            raise AssertionError("executor rolled back an unexpected view")
        receipt = self._return("rollback", HostCallReceipt(_digest("rollback")))
        self.after = "1000 mV"
        return receipt

    def commit_transaction(self, view: CatalogReference) -> HostCallReceipt:
        return self._return("commit", HostCallReceipt(_digest("commit")))

    def save_design(self, view: CatalogReference) -> HostCallReceipt:
        return self._return("save", HostCallReceipt(_digest("save"), _digest("save_result")))

    def read_back_independently(self, target: ParameterTarget) -> SnapshotReadReceipt:
        self.calls.append("read_back")
        failure = self.failures.get("read_back")
        if failure is not None:
            raise failure
        return _read_receipt(self.after, "read_back")


def _current_fingerprint(value: str = "1000 mV") -> str:
    return ParameterValidator(REGISTRY).inspect(_snapshot(value), CONSTRAINT.name).fingerprint


def _request(
    verifier: ServerOwnedParameterPreviewVerifier,
    *,
    request_id: str = REQUEST_ID,
    current_value: str = "1000 mV",
    constraint_name: str = CONSTRAINT.name,
) -> ParameterWriteRequest:
    validator = ParameterValidator(REGISTRY)
    state = validator.inspect(_snapshot(current_value), CONSTRAINT.name)
    change = validator.validate_change(
        _snapshot(current_value),
        CONSTRAINT.name,
        "2 V",
        expected_current_fingerprint=state.fingerprint,
    )
    return ParameterWriteRequest(
        request_id=request_id,
        constraint_name=constraint_name,
        proposed="2 V",
        expected_current_fingerprint=state.fingerprint,
        expected_preview_fingerprint=ChangePreviewService(REGISTRY, DEFAULT_DESIGN_POLICY)
        .create(change, operation="schematic.parameter.set")
        .preview_sha256,
    )


def _executor(
    adapter: _Adapter,
    verifier: ServerOwnedParameterPreviewVerifier,
    gate: InMemoryParameterWriteReconciliationGate | None = None,
) -> ParameterWriteExecutor:
    return ParameterWriteExecutor(
        REGISTRY,
        CONSTRAINT.name,
        adapter,
        verifier,
        gate or InMemoryParameterWriteReconciliationGate(),
    )


def _verifier() -> ServerOwnedParameterPreviewVerifier:
    return ServerOwnedParameterPreviewVerifier(ChangePreviewService(REGISTRY, DEFAULT_DESIGN_POLICY))


class ParameterWriteExecutorTests(unittest.TestCase):
    """Verify fresh CAS, exact order, conservative failures, and retry blocking."""

    def test_success_uses_fresh_server_validation_and_explicit_host_boundaries(self) -> None:
        adapter = _Adapter()
        verifier = _verifier()
        result = _executor(adapter, verifier).execute(_request(verifier))

        self.assertIs(result.boundary.outcome, WriteOutcome.SUCCEEDED)
        self.assertTrue(result.boundary.succeeded)
        self.assertEqual(adapter.calls, ["read_fresh", "open", "mutate", "update", "commit", "save", "read_back"])
        self.assertEqual(result.before.current.value if result.before is not None else None, "1")
        self.assertIsNotNone(result.after)
        self.assertEqual(result.after.current.value if result.after is not None else None, "2")
        self.assertEqual(result.save_result_identity_sha256, _digest("save_result"))
        self.assertEqual(result.re_read_result_identity_sha256, _digest(["read_back", "identity"]))
        self.assertFalse(result.automatic_retry_allowed)
        self.assertEqual(result.to_dict()["schema"], PARAMETER_WRITE_RESULT_SCHEMA)
        self.assertEqual(
            [stage.stage for stage in result.boundary.stages if stage.status is WriteStageStatus.COMPLETED],
            [
                WriteStage.VALIDATED,
                WriteStage.PREPARED,
                WriteStage.MEMORY_MODIFIED,
                WriteStage.UPDATED,
                WriteStage.SAVE_RETURNED,
                WriteStage.RE_READ_VERIFIED,
            ],
        )

    def test_stale_fresh_snapshot_fails_before_preview_or_transaction(self) -> None:
        adapter = _Adapter(current="2 V")
        verifier = _verifier()
        result = _executor(adapter, verifier).execute(_request(verifier))

        self.assertIs(result.error_code, ParameterWriteErrorCode.VALIDATION_FAILED)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, ["read_fresh"])

    def test_concrete_verifier_uses_real_m4_preview_token_and_rejects_change_hash(self) -> None:
        adapter = _Adapter()
        verifier = _verifier()
        request = _request(verifier)
        validator = ParameterValidator(REGISTRY)
        state = validator.inspect(_snapshot("1000 mV"), CONSTRAINT.name)
        change = validator.validate_change(
            _snapshot("1000 mV"),
            CONSTRAINT.name,
            "2 V",
            expected_current_fingerprint=state.fingerprint,
        )
        preview = ChangePreviewService(REGISTRY, DEFAULT_DESIGN_POLICY).create(
            change, operation="schematic.parameter.set"
        )

        self.assertEqual(request.expected_preview_fingerprint, preview.preview_sha256)
        self.assertNotEqual(request.expected_preview_fingerprint, _digest(change.to_dict()))
        stale = ParameterWriteRequest(
            request.request_id,
            request.constraint_name,
            request.proposed,
            request.expected_current_fingerprint,
            _digest(change.to_dict()),
        )
        result = _executor(adapter, verifier).execute(stale)
        self.assertIs(result.error_code, ParameterWriteErrorCode.PREVIEW_REJECTED)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, ["read_fresh"])

    def test_request_cannot_select_another_constraint_or_supply_validated_objects(self) -> None:
        adapter = _Adapter()
        verifier = _verifier()
        result = _executor(adapter, verifier).execute(_request(verifier, constraint_name="client.supplied.rule"))

        self.assertIs(result.error_code, ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, [])
        with self.assertRaises(TypeError):
            ParameterWriteRequest(
                REQUEST_ID,
                CONSTRAINT.name,
                object(),  # type: ignore[arg-type]
                _current_fingerprint(),
                _digest("preview"),
            )

    def test_returned_mutation_failure_rolls_back_and_verifies_old_value(self) -> None:
        adapter = _Adapter()
        adapter.failures["mutate"] = ParameterWriteCallFailed("SETTER_REJECTED", _digest("setter_failed"))
        verifier = _verifier()
        gate = InMemoryParameterWriteReconciliationGate()
        result = _executor(adapter, verifier, gate).execute(_request(verifier))

        self.assertIs(result.error_code, ParameterWriteErrorCode.MUTATION_FAILED)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, ["read_fresh", "open", "mutate", "rollback", "read_back"])
        self.assertEqual(result.boundary.recovery_requirements, ())
        self.assertIsNone(gate.blocked_by(TARGET))
        self.assertFalse(result.automatic_retry_allowed)

    def test_unexpected_mutation_exception_is_unknown_and_latches_target(self) -> None:
        adapter = _Adapter()
        adapter.failures["mutate"] = RuntimeError("setter may have changed state before raising")
        verifier = _verifier()
        gate = InMemoryParameterWriteReconciliationGate()
        result = _executor(adapter, verifier, gate).execute(_request(verifier))

        self.assertIs(result.error_code, ParameterWriteErrorCode.MUTATION_COMPLETION_UNKNOWN)
        self.assertIs(result.boundary.outcome, WriteOutcome.COMPLETION_UNKNOWN)
        self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)
        self.assertEqual(adapter.calls, ["read_fresh", "open", "mutate"])

    def test_completion_unknown_latches_target_and_blocks_new_request_before_read(self) -> None:
        adapter = _Adapter()
        adapter.failures["save"] = ParameterWriteCompletionUnknown("SAVE_TIMEOUT")
        verifier = _verifier()
        gate = InMemoryParameterWriteReconciliationGate()
        executor = _executor(adapter, verifier, gate)
        first = executor.execute(_request(verifier))
        calls_after_first = list(adapter.calls)
        second = executor.execute(_request(verifier, request_id=SECOND_REQUEST_ID))

        self.assertIs(first.error_code, ParameterWriteErrorCode.SAVE_COMPLETION_UNKNOWN)
        self.assertIs(first.boundary.outcome, WriteOutcome.COMPLETION_UNKNOWN)
        self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)
        self.assertIs(second.error_code, ParameterWriteErrorCode.RECONCILIATION_REQUIRED)
        self.assertIs(second.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, calls_after_first)
        self.assertFalse(first.automatic_retry_allowed)
        self.assertFalse(second.automatic_retry_allowed)

    def test_save_return_does_not_succeed_without_matching_independent_re_read(self) -> None:
        adapter = _Adapter(after="3 V")
        verifier = _verifier()
        gate = InMemoryParameterWriteReconciliationGate()
        result = _executor(adapter, verifier, gate).execute(_request(verifier))

        self.assertIs(result.error_code, ParameterWriteErrorCode.RE_READ_MISMATCH)
        self.assertIs(result.boundary.outcome, WriteOutcome.PARTIAL)
        self.assertFalse(result.boundary.succeeded)
        self.assertEqual(adapter.calls[-2:], ["save", "read_back"])
        self.assertEqual(result.after.current.value if result.after is not None else None, "3")
        self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)

    def test_transaction_open_failure_records_no_mutation_and_returned_failure(self) -> None:
        adapter = _Adapter()
        adapter.failures["open"] = ParameterWriteCallFailed("TX_OPEN_REJECTED", _digest("tx_open_failed"))
        verifier = _verifier()
        result = _executor(adapter, verifier).execute(_request(verifier))

        self.assertIs(result.error_code, ParameterWriteErrorCode.TRANSACTION_OPEN_FAILED)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, ["read_fresh", "open"])
        self.assertTrue(result.boundary.transaction.open_call.returned)
        self.assertFalse(result.boundary.mutation_started)


if __name__ == "__main__":
    unittest.main()
