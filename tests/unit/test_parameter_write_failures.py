"""Failure and recovery matrix for the offline parameter-write slice."""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from dataclasses import dataclass, replace
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import parameter_write as parameter_write_module  # noqa: E402
from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.change_preview import ChangePreviewService  # noqa: E402
from ads_bridge.parameter_validation import (  # noqa: E402
    NormalizedParameterValue,
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValidator,
    ParameterValueKind,
    UnitConversion,
    ValidatedParameterChange,
)
from ads_bridge.parameter_write import (  # noqa: E402
    HostCallReceipt,
    InMemoryParameterWriteReconciliationGate,
    ParameterWriteCallFailed,
    ParameterWriteCompletionUnknown,
    ParameterWriteErrorCode,
    ParameterWriteExecutor,
    ParameterWriteRequest,
    ParameterWriteResult,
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
from ads_bridge.write_boundary import (  # noqa: E402
    OldValueReReadDisposition,
    RecoveryRequirement,
    RecoveryState,
    RollbackDisposition,
    WriteOutcome,
    WriteStage,
    WriteStageStatus,
)

REQUEST_ID = "a171264c-2fe4-4e38-b736-fddf6d5395ea"
SECOND_REQUEST_ID = "7a9ec5a0-d8f6-4fb4-ac55-e258d3b56342"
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
PREVIEW_SERVICE = ChangePreviewService(REGISTRY, DEFAULT_DESIGN_POLICY)


def _digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _snapshot(value: str, *, target_present: bool = True) -> SchematicSnapshot:
    instances = (InstanceSnapshot("SRC1", DEFINITION, 1, 0),) if target_present else ()
    parameters = (ParameterSnapshot(ParameterOwnerKind.INSTANCE, "SRC1", "Vdc", value),) if target_present else ()
    return SchematicSnapshot(
        target=VIEW,
        include_parameter_values=True,
        instances=instances,
        nets=(),
        pins=(),
        parameters=parameters,
    )


def _read_receipt(snapshot: SchematicSnapshot, label: str) -> SnapshotReadReceipt:
    return SnapshotReadReceipt(
        snapshot,
        _digest([label, "evidence"]),
        _digest([label, "identity"]),
    )


def _request(
    *,
    request_id: str = REQUEST_ID,
    constraint_name: str = CONSTRAINT.name,
    proposed: bool | int | str = "2 V",
    expected_current_fingerprint: str | None = None,
    expected_preview_fingerprint: str | None = None,
) -> ParameterWriteRequest:
    validator = ParameterValidator(REGISTRY)
    state = validator.inspect(_snapshot("1000 mV"), CONSTRAINT.name)
    change = validator.validate_change(
        _snapshot("1000 mV"),
        CONSTRAINT.name,
        "2 V",
        expected_current_fingerprint=state.fingerprint,
    )
    preview = PREVIEW_SERVICE.create(change, operation="schematic.parameter.set")
    return ParameterWriteRequest(
        request_id=request_id,
        constraint_name=constraint_name,
        proposed=proposed,
        expected_current_fingerprint=expected_current_fingerprint or state.fingerprint,
        expected_preview_fingerprint=expected_preview_fingerprint or preview.preview_sha256,
    )


@dataclass(frozen=True)
class _FailureCase:
    call: str
    error_code: ParameterWriteErrorCode
    completed_stages: tuple[WriteStage, ...]


FAILURE_CASES = (
    _FailureCase(
        "mutate",
        ParameterWriteErrorCode.MUTATION_FAILED,
        (WriteStage.VALIDATED, WriteStage.PREPARED),
    ),
    _FailureCase(
        "update",
        ParameterWriteErrorCode.UPDATE_FAILED,
        (WriteStage.VALIDATED, WriteStage.PREPARED, WriteStage.MEMORY_MODIFIED),
    ),
    _FailureCase(
        "commit",
        ParameterWriteErrorCode.COMMIT_FAILED,
        (
            WriteStage.VALIDATED,
            WriteStage.PREPARED,
            WriteStage.MEMORY_MODIFIED,
            WriteStage.UPDATED,
        ),
    ),
    _FailureCase(
        "save",
        ParameterWriteErrorCode.SAVE_FAILED,
        (
            WriteStage.VALIDATED,
            WriteStage.PREPARED,
            WriteStage.MEMORY_MODIFIED,
            WriteStage.UPDATED,
        ),
    ),
    _FailureCase(
        "read_back",
        ParameterWriteErrorCode.RE_READ_FAILED,
        (
            WriteStage.VALIDATED,
            WriteStage.PREPARED,
            WriteStage.MEMORY_MODIFIED,
            WriteStage.UPDATED,
            WriteStage.SAVE_RETURNED,
        ),
    ),
)

UNKNOWN_CODES = {
    "mutate": ParameterWriteErrorCode.MUTATION_COMPLETION_UNKNOWN,
    "update": ParameterWriteErrorCode.UPDATE_COMPLETION_UNKNOWN,
    "commit": ParameterWriteErrorCode.COMMIT_COMPLETION_UNKNOWN,
    "save": ParameterWriteErrorCode.SAVE_COMPLETION_UNKNOWN,
    "read_back": ParameterWriteErrorCode.RE_READ_COMPLETION_UNKNOWN,
}

EXPECTED_CALLS = {
    "mutate": ["read_fresh", "open", "mutate"],
    "update": ["read_fresh", "open", "mutate", "update"],
    "commit": ["read_fresh", "open", "mutate", "update", "commit"],
    "save": ["read_fresh", "open", "mutate", "update", "commit", "save"],
    "read_back": ["read_fresh", "open", "mutate", "update", "commit", "save", "read_back"],
}

ROLLBACK_ELIGIBLE_CALLS = frozenset({"mutate", "update", "commit"})


class _Adapter:
    def __init__(
        self,
        *,
        fresh_snapshot: SchematicSnapshot | None = None,
        after: str = "2 V",
        rollback_after: str = "1000 mV",
    ) -> None:
        self.fresh_snapshot = fresh_snapshot or _snapshot("1000 mV")
        self.after = after
        self.rollback_after = rollback_after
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
        return _read_receipt(self.fresh_snapshot, "fresh")

    def open_transaction(self, view: CatalogReference) -> HostCallReceipt:
        if view != VIEW:
            raise AssertionError("executor opened an unexpected view")
        return self._return("open", HostCallReceipt(_digest("open")))

    def mutate_parameter(
        self,
        target: ParameterTarget,
        proposed: NormalizedParameterValue,
    ) -> HostCallReceipt:
        if target != TARGET or proposed.value != "2" or proposed.unit != "V":
            raise AssertionError("executor attempted an unexpected normalized mutation")
        return self._return("mutate", HostCallReceipt(_digest("mutate")))

    def apply_parameter_update(self, view: CatalogReference) -> HostCallReceipt:
        if view != VIEW:
            raise AssertionError("executor updated an unexpected view")
        return self._return("update", HostCallReceipt(_digest("update")))

    def rollback_transaction(self, view: CatalogReference) -> HostCallReceipt:
        if view != VIEW:
            raise AssertionError("executor rolled back an unexpected view")
        receipt = self._return("rollback", HostCallReceipt(_digest("rollback")))
        self.after = self.rollback_after
        return receipt

    def commit_transaction(self, view: CatalogReference) -> HostCallReceipt:
        if view != VIEW:
            raise AssertionError("executor committed an unexpected view")
        return self._return("commit", HostCallReceipt(_digest("commit")))

    def save_design(self, view: CatalogReference) -> HostCallReceipt:
        if view != VIEW:
            raise AssertionError("executor saved an unexpected view")
        return self._return("save", HostCallReceipt(_digest("save"), _digest("save_result")))

    def read_back_independently(self, target: ParameterTarget) -> SnapshotReadReceipt:
        self.calls.append("read_back")
        failure = self.failures.get("read_back")
        if failure is not None:
            raise failure
        if target != TARGET:
            raise AssertionError("executor re-read an unexpected target")
        return _read_receipt(_snapshot(self.after), "read_back")


class _FaultingPreviewVerifier(ServerOwnedParameterPreviewVerifier):
    def __init__(self, fault: Exception) -> None:
        super().__init__(PREVIEW_SERVICE)
        self.fault = fault
        self.calls = 0

    def verify(
        self,
        change: ValidatedParameterChange,
        expected_preview_fingerprint: str,
    ) -> HostCallReceipt:
        self.calls += 1
        raise self.fault


class _RecordingReconciliationStore:
    def __init__(
        self,
        *,
        reserve_failure: Exception | None = None,
        finalize_no_change_failure: Exception | None = None,
        finalize_succeeded_failure: Exception | None = None,
    ) -> None:
        self.reserve_failure = reserve_failure
        self.finalize_no_change_failure = finalize_no_change_failure
        self.finalize_succeeded_failure = finalize_succeeded_failure
        self.reservation: tuple[str, str] | None = None
        self.reserve_calls: list[tuple[ParameterTarget, str, str]] = []
        self.finalize_no_change_calls: list[tuple[ParameterTarget, str, str]] = []
        self.finalize_succeeded_calls: list[tuple[ParameterTarget, str, str]] = []

    def blocked_by(self, target: ParameterTarget) -> str | None:
        if target != TARGET:
            raise AssertionError("store received an unexpected target")
        return None if self.reservation is None else self.reservation[0]

    def reserve(self, target: ParameterTarget, request_id: str, request_sha256: str) -> str | None:
        self.reserve_calls.append((target, request_id, request_sha256))
        if self.reserve_failure is not None:
            raise self.reserve_failure
        if self.reservation is not None:
            return self.reservation[0]
        self.reservation = (request_id, request_sha256)
        return None

    def finalize_no_change(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        self.finalize_no_change_calls.append((target, request_id, request_sha256))
        if self.finalize_no_change_failure is not None:
            raise self.finalize_no_change_failure
        self._clear(target, request_id, request_sha256)

    def finalize_succeeded(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        self.finalize_succeeded_calls.append((target, request_id, request_sha256))
        if self.finalize_succeeded_failure is not None:
            raise self.finalize_succeeded_failure
        self._clear(target, request_id, request_sha256)

    def _clear(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        if target != TARGET or self.reservation != (request_id, request_sha256):
            raise AssertionError("store finalize identity did not match the reservation")
        self.reservation = None


def _executor(
    adapter: _Adapter,
    gate: InMemoryParameterWriteReconciliationGate | _RecordingReconciliationStore,
    preview_verifier: ServerOwnedParameterPreviewVerifier | None = None,
) -> ParameterWriteExecutor:
    return ParameterWriteExecutor(
        REGISTRY,
        CONSTRAINT.name,
        adapter,
        preview_verifier or ServerOwnedParameterPreviewVerifier(PREVIEW_SERVICE),
        gate,
    )


def _completed_stages(result: ParameterWriteResult) -> tuple[WriteStage, ...]:
    return tuple(stage.stage for stage in result.boundary.stages if stage.status is WriteStageStatus.COMPLETED)


class ParameterWritePreMutationFailureTests(unittest.TestCase):
    """Verify invalid requests stop before the first design-write boundary."""

    def test_invalid_target_value_unit_range_and_cas_do_not_mutate(self) -> None:
        cases: tuple[tuple[str, _Adapter, ParameterWriteRequest], ...] = (
            ("target", _Adapter(fresh_snapshot=_snapshot("1000 mV", target_present=False)), _request()),
            ("type", _Adapter(), _request(proposed=True)),
            ("unit", _Adapter(), _request(proposed="2 A")),
            ("range", _Adapter(), _request(proposed="6 V")),
            ("stale", _Adapter(), _request(expected_current_fingerprint=_digest("stale"))),
        )
        for label, adapter, request in cases:
            with self.subTest(label=label):
                gate = InMemoryParameterWriteReconciliationGate()
                result = _executor(adapter, gate).execute(request)

                self.assertIs(result.error_code, ParameterWriteErrorCode.VALIDATION_FAILED)
                self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
                self.assertFalse(result.boundary.mutation_started)
                self.assertEqual(adapter.calls, ["read_fresh"])
                self.assertIsNone(gate.blocked_by(TARGET))
                self.assertFalse(result.automatic_retry_allowed)

    def test_unknown_constraint_and_stale_preview_stop_before_transaction(self) -> None:
        cases: tuple[tuple[str, ParameterWriteRequest, ParameterWriteErrorCode, list[str]], ...] = (
            (
                "constraint",
                _request(constraint_name="client.supplied.constraint"),
                ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED,
                [],
            ),
            (
                "preview",
                _request(expected_preview_fingerprint=_digest("stale_preview")),
                ParameterWriteErrorCode.PREVIEW_REJECTED,
                ["read_fresh"],
            ),
        )
        for label, request, expected_code, expected_calls in cases:
            with self.subTest(label=label):
                adapter = _Adapter()
                gate = InMemoryParameterWriteReconciliationGate()
                result = _executor(adapter, gate).execute(request)

                self.assertIs(result.error_code, expected_code)
                self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
                self.assertFalse(result.boundary.mutation_started)
                self.assertEqual(adapter.calls, expected_calls)
                self.assertIsNone(gate.blocked_by(TARGET))
                self.assertFalse(result.automatic_retry_allowed)

    def test_fresh_read_and_transaction_open_faults_never_reach_mutation(self) -> None:
        cases: tuple[
            tuple[str, str, Exception, ParameterWriteErrorCode, WriteOutcome],
            ...,
        ] = (
            (
                "fresh_returned_failure",
                "read_fresh",
                ParameterWriteCallFailed("READ_REJECTED", _digest("read_returned_failure")),
                ParameterWriteErrorCode.FRESH_READ_FAILED,
                WriteOutcome.FAILED_NO_CHANGE,
            ),
            (
                "fresh_completion_unknown",
                "read_fresh",
                ParameterWriteCompletionUnknown("READ_TIMEOUT", _digest("read_unknown")),
                ParameterWriteErrorCode.FRESH_READ_COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
            (
                "fresh_unexpected",
                "read_fresh",
                RuntimeError("fresh raw diagnostic"),
                ParameterWriteErrorCode.FRESH_READ_COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
            (
                "open_returned_failure",
                "open",
                ParameterWriteCallFailed("OPEN_REJECTED", _digest("open_returned_failure")),
                ParameterWriteErrorCode.TRANSACTION_OPEN_FAILED,
                WriteOutcome.FAILED_NO_CHANGE,
            ),
            (
                "open_completion_unknown",
                "open",
                ParameterWriteCompletionUnknown("OPEN_TIMEOUT", _digest("open_unknown")),
                ParameterWriteErrorCode.TRANSACTION_OPEN_COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
            (
                "open_unexpected",
                "open",
                RuntimeError("open raw diagnostic"),
                ParameterWriteErrorCode.TRANSACTION_OPEN_COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
        )
        for label, call, fault, expected_code, expected_outcome in cases:
            with self.subTest(label=label):
                adapter = _Adapter()
                adapter.failures[call] = fault
                gate = InMemoryParameterWriteReconciliationGate()

                result = _executor(adapter, gate).execute(_request())

                self.assertIs(result.error_code, expected_code)
                self.assertIs(result.boundary.outcome, expected_outcome)
                self.assertFalse(result.boundary.succeeded)
                self.assertFalse(result.boundary.mutation_started)
                self.assertNotIn("mutate", adapter.calls)
                expected_blocker = (
                    REQUEST_ID if call == "open" and expected_outcome is WriteOutcome.COMPLETION_UNKNOWN else None
                )
                self.assertEqual(gate.blocked_by(TARGET), expected_blocker)
                self.assertFalse(result.automatic_retry_allowed)

    def test_preview_verifier_unknown_is_structured_without_reconciliation_latch(self) -> None:
        faults = (
            ParameterWriteCompletionUnknown("PREVIEW_TIMEOUT", _digest("preview_unknown")),
            RuntimeError("preview raw diagnostic"),
        )
        for fault in faults:
            with self.subTest(fault=type(fault).__name__):
                adapter = _Adapter()
                gate = InMemoryParameterWriteReconciliationGate()
                preview_verifier = _FaultingPreviewVerifier(fault)

                result = _executor(adapter, gate, preview_verifier).execute(_request())

                self.assertIs(result.error_code, ParameterWriteErrorCode.PREVIEW_REJECTED)
                self.assertIs(result.boundary.outcome, WriteOutcome.COMPLETION_UNKNOWN)
                self.assertFalse(result.boundary.succeeded)
                self.assertFalse(result.boundary.mutation_started)
                self.assertEqual(adapter.calls, ["read_fresh"])
                self.assertEqual(preview_verifier.calls, 1)
                self.assertIsNone(gate.blocked_by(TARGET))
                self.assertFalse(result.automatic_retry_allowed)

    def test_reservation_failure_stops_before_transaction_and_mutation(self) -> None:
        adapter = _Adapter()
        store = _RecordingReconciliationStore(reserve_failure=RuntimeError("journal unavailable"))

        result = _executor(adapter, store).execute(_request())

        self.assertIs(result.error_code, ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertFalse(result.boundary.mutation_started)
        self.assertEqual(adapter.calls, ["read_fresh"])
        self.assertEqual(len(store.reserve_calls), 1)
        self.assertEqual(store.finalize_no_change_calls, [])
        self.assertEqual(store.finalize_succeeded_calls, [])

    def test_blocker_lookup_failure_stops_before_fresh_read_and_mutation(self) -> None:
        class _UnavailableStore(InMemoryParameterWriteReconciliationGate):
            def blocked_by(self, target: ParameterTarget) -> str | None:
                raise RuntimeError("journal unavailable")

        adapter = _Adapter()
        result = _executor(adapter, _UnavailableStore()).execute(_request())

        self.assertIs(result.error_code, ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, [])
        self.assertFalse(result.boundary.mutation_started)

    def test_transaction_open_returned_failure_and_finalize_failure_preserve_latch(self) -> None:
        adapter = _Adapter()
        adapter.failures["open"] = ParameterWriteCallFailed(
            "OPEN_REJECTED",
            _digest("open_returned_failure"),
        )
        store = _RecordingReconciliationStore(finalize_no_change_failure=RuntimeError("journal finalize unavailable"))
        request = _request()

        result = _executor(adapter, store).execute(request)

        self.assertIs(result.error_code, ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertFalse(result.boundary.succeeded)
        self.assertFalse(result.boundary.mutation_started)
        self.assertEqual(adapter.calls, ["read_fresh", "open"])
        self.assertEqual(len(store.finalize_no_change_calls), 1)
        self.assertEqual(store.blocked_by(TARGET), REQUEST_ID)


class ParameterWriteIntentBindingTests(unittest.TestCase):
    """Require the write-ahead identity to cover every request intent field."""

    def test_reservation_receives_canonical_digest_of_complete_request(self) -> None:
        adapter = _Adapter()
        store = _RecordingReconciliationStore()
        request = _request()
        expected = _digest(
            (
                "parameter_write_request",
                request.request_id,
                request.constraint_name,
                request.proposed,
                request.expected_current_fingerprint,
                request.expected_preview_fingerprint,
            )
        )

        result = _executor(adapter, store).execute(request)

        self.assertTrue(result.boundary.succeeded)
        self.assertEqual(store.reserve_calls, [(TARGET, REQUEST_ID, expected)])
        self.assertEqual(store.finalize_succeeded_calls, [(TARGET, REQUEST_ID, expected)])

    def test_each_request_identity_field_changes_request_digest(self) -> None:
        request = _request()
        variants = (
            replace(request, request_id=SECOND_REQUEST_ID),
            replace(request, constraint_name="fixture.other.constraint"),
            replace(request, proposed="3 V"),
            replace(request, expected_current_fingerprint=_digest("other_current")),
            replace(request, expected_preview_fingerprint=_digest("other_preview")),
        )
        baseline = parameter_write_module._request_sha256(request)

        self.assertEqual(len({baseline, *(parameter_write_module._request_sha256(item) for item in variants)}), 6)


class ParameterWriteHostFailureMatrixTests(unittest.TestCase):
    """Exercise each started write call under all conservative failure modes."""

    def test_each_returned_failure_rolls_back_when_safe_or_remains_partial(self) -> None:
        for case in FAILURE_CASES:
            with self.subTest(call=case.call):
                adapter = _Adapter()
                adapter.failures[case.call] = ParameterWriteCallFailed(
                    "ADAPTER_REJECTED",
                    _digest([case.call, "returned_failure"]),
                )
                gate = InMemoryParameterWriteReconciliationGate()
                executor = _executor(adapter, gate)

                first = executor.execute(_request())
                calls_after_first = list(adapter.calls)

                self.assertIs(first.error_code, case.error_code)
                self.assertFalse(first.boundary.succeeded)
                self.assertTrue(first.boundary.mutation_started)
                self.assertEqual(_completed_stages(first), case.completed_stages)
                self.assertFalse(first.automatic_retry_allowed)
                if case.call in ROLLBACK_ELIGIBLE_CALLS:
                    self.assertIs(first.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
                    self.assertEqual(calls_after_first, [*EXPECTED_CALLS[case.call], "rollback", "read_back"])
                    self.assertIsNone(gate.blocked_by(TARGET))
                else:
                    second = executor.execute(_request(request_id=SECOND_REQUEST_ID))
                    self.assertIs(first.boundary.outcome, WriteOutcome.PARTIAL)
                    self.assertEqual(calls_after_first, EXPECTED_CALLS[case.call])
                    self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)
                    self.assertIs(second.error_code, ParameterWriteErrorCode.RECONCILIATION_REQUIRED)
                    self.assertEqual(adapter.calls, calls_after_first)
                    self.assertFalse(second.automatic_retry_allowed)

    def test_each_completion_unknown_is_unknown_latched_and_not_retried(self) -> None:
        for case in FAILURE_CASES:
            with self.subTest(call=case.call):
                adapter = _Adapter()
                adapter.failures[case.call] = ParameterWriteCompletionUnknown(
                    "ADAPTER_TIMEOUT",
                    _digest([case.call, "completion_unknown"]),
                )
                gate = InMemoryParameterWriteReconciliationGate()
                executor = _executor(adapter, gate)

                first = executor.execute(_request())
                calls_after_first = list(adapter.calls)
                second = executor.execute(_request(request_id=SECOND_REQUEST_ID))

                self.assertIs(first.error_code, UNKNOWN_CODES[case.call])
                self.assertIs(first.boundary.outcome, WriteOutcome.COMPLETION_UNKNOWN)
                self.assertFalse(first.boundary.succeeded)
                self.assertTrue(first.boundary.mutation_started)
                self.assertEqual(calls_after_first, EXPECTED_CALLS[case.call])
                self.assertEqual(first.boundary.recovery_requirements, (RecoveryRequirement.VERIFY_HOST_STATE,))
                self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)
                self.assertIs(second.error_code, ParameterWriteErrorCode.RECONCILIATION_REQUIRED)
                self.assertEqual(adapter.calls, calls_after_first)
                self.assertFalse(first.automatic_retry_allowed)
                self.assertFalse(second.automatic_retry_allowed)

    def test_each_unexpected_exception_becomes_completion_unknown_without_raw_text(self) -> None:
        raw_diagnostic = "sensitive adapter traceback text"
        for case in FAILURE_CASES:
            with self.subTest(call=case.call):
                adapter = _Adapter()
                adapter.failures[case.call] = RuntimeError(raw_diagnostic)
                gate = InMemoryParameterWriteReconciliationGate()

                result = _executor(adapter, gate).execute(_request())
                public_result = json.dumps(result.to_dict(), ensure_ascii=True, sort_keys=True)

                self.assertIs(result.error_code, UNKNOWN_CODES[case.call])
                self.assertIs(result.boundary.outcome, WriteOutcome.COMPLETION_UNKNOWN)
                self.assertFalse(result.boundary.succeeded)
                self.assertTrue(result.boundary.mutation_started)
                self.assertEqual(adapter.calls, EXPECTED_CALLS[case.call])
                self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)
                self.assertNotIn(raw_diagnostic, public_result)
                self.assertFalse(result.automatic_retry_allowed)


class ParameterWriteRecoveryTests(unittest.TestCase):
    """Keep persisted-state uncertainty visible after save and re-read failures."""

    def test_rollback_returned_failure_or_unknown_keeps_reconciliation_latch(self) -> None:
        cases: tuple[tuple[Exception, RollbackDisposition, WriteOutcome], ...] = (
            (
                ParameterWriteCallFailed("ROLLBACK_REJECTED", _digest("rollback_failed")),
                RollbackDisposition.RETURNED_FAILED,
                WriteOutcome.PARTIAL,
            ),
            (
                ParameterWriteCompletionUnknown("ROLLBACK_TIMEOUT", _digest("rollback_unknown")),
                RollbackDisposition.COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
            (
                RuntimeError("rollback raw diagnostic"),
                RollbackDisposition.COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
        )
        for fault, expected_disposition, expected_outcome in cases:
            with self.subTest(fault=type(fault).__name__):
                adapter = _Adapter()
                adapter.failures["mutate"] = ParameterWriteCallFailed(
                    "MUTATION_REJECTED",
                    _digest("mutation_failed"),
                )
                adapter.failures["rollback"] = fault
                gate = InMemoryParameterWriteReconciliationGate()

                result = _executor(adapter, gate).execute(_request())

                self.assertIs(result.error_code, ParameterWriteErrorCode.MUTATION_FAILED)
                self.assertIs(result.boundary.outcome, expected_outcome)
                self.assertIs(result.boundary.recovery.rollback, expected_disposition)
                self.assertIs(
                    result.boundary.recovery.old_value_re_read,
                    OldValueReReadDisposition.NOT_ATTEMPTED,
                )
                self.assertEqual(adapter.calls, ["read_fresh", "open", "mutate", "rollback"])
                self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)

    def test_rollback_old_value_failure_unknown_or_mismatch_keeps_latch(self) -> None:
        cases: tuple[
            tuple[str, Exception | None, str, OldValueReReadDisposition, WriteOutcome],
            ...,
        ] = (
            (
                "returned_failure",
                ParameterWriteCallFailed("READ_REJECTED", _digest("old_read_failed")),
                "1000 mV",
                OldValueReReadDisposition.FAILED,
                WriteOutcome.PARTIAL,
            ),
            (
                "completion_unknown",
                ParameterWriteCompletionUnknown("READ_TIMEOUT", _digest("old_read_unknown")),
                "1000 mV",
                OldValueReReadDisposition.COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
            (
                "unexpected",
                RuntimeError("old read raw diagnostic"),
                "1000 mV",
                OldValueReReadDisposition.COMPLETION_UNKNOWN,
                WriteOutcome.COMPLETION_UNKNOWN,
            ),
            (
                "mismatch",
                None,
                "3 V",
                OldValueReReadDisposition.MISMATCH,
                WriteOutcome.PARTIAL,
            ),
        )
        for label, read_fault, rollback_after, expected_disposition, expected_outcome in cases:
            with self.subTest(label=label):
                adapter = _Adapter(rollback_after=rollback_after)
                adapter.failures["mutate"] = ParameterWriteCallFailed(
                    "MUTATION_REJECTED",
                    _digest("mutation_failed"),
                )
                if read_fault is not None:
                    adapter.failures["read_back"] = read_fault
                gate = InMemoryParameterWriteReconciliationGate()

                result = _executor(adapter, gate).execute(_request())

                self.assertIs(result.error_code, ParameterWriteErrorCode.MUTATION_FAILED)
                self.assertIs(result.boundary.outcome, expected_outcome)
                self.assertIs(result.boundary.recovery.rollback, RollbackDisposition.RETURNED_SUCCEEDED)
                self.assertIs(result.boundary.recovery.old_value_re_read, expected_disposition)
                self.assertEqual(adapter.calls, ["read_fresh", "open", "mutate", "rollback", "read_back"])
                self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)

    def test_verified_rollback_finalize_failure_reports_store_failure_and_keeps_latch(self) -> None:
        adapter = _Adapter()
        adapter.failures["mutate"] = ParameterWriteCallFailed(
            "MUTATION_REJECTED",
            _digest("mutation_failed"),
        )
        store = _RecordingReconciliationStore(finalize_no_change_failure=RuntimeError("journal finalize unavailable"))

        result = _executor(adapter, store).execute(_request())

        self.assertIs(result.error_code, ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE)
        self.assertIs(result.boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertTrue(result.boundary.recovery.restored_and_verified)
        self.assertFalse(result.boundary.succeeded)
        self.assertEqual(store.blocked_by(TARGET), REQUEST_ID)
        self.assertEqual(len(store.finalize_no_change_calls), 1)

    def test_success_re_read_finalize_failure_cannot_report_success(self) -> None:
        adapter = _Adapter()
        store = _RecordingReconciliationStore(finalize_succeeded_failure=RuntimeError("journal finalize unavailable"))

        result = _executor(adapter, store).execute(_request())

        self.assertIs(result.error_code, ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE)
        self.assertIs(result.boundary.outcome, WriteOutcome.PARTIAL)
        self.assertFalse(result.boundary.succeeded)
        self.assertIsNotNone(result.after)
        self.assertEqual(
            result.boundary.recovery_requirements,
            (RecoveryRequirement.MANUAL_INTERVENTION,),
        )
        self.assertEqual(store.blocked_by(TARGET), REQUEST_ID)
        self.assertEqual(len(store.finalize_succeeded_calls), 1)

    def test_save_failure_or_unknown_is_not_cleared_by_any_rollback_record(self) -> None:
        cases: tuple[
            tuple[Exception, WriteOutcome, ParameterWriteErrorCode],
            ...,
        ] = (
            (
                ParameterWriteCallFailed("SAVE_REJECTED", _digest("save_returned_failure")),
                WriteOutcome.PARTIAL,
                ParameterWriteErrorCode.SAVE_FAILED,
            ),
            (
                ParameterWriteCompletionUnknown("SAVE_TIMEOUT", _digest("save_unknown")),
                WriteOutcome.COMPLETION_UNKNOWN,
                ParameterWriteErrorCode.SAVE_COMPLETION_UNKNOWN,
            ),
        )
        recoveries = (
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_FAILED,
                rollback_evidence_sha256=_digest("rollback_failed"),
            ),
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_SUCCEEDED,
                rollback_evidence_sha256=_digest("rollback_returned"),
                old_value_re_read=OldValueReReadDisposition.VERIFIED,
                old_value_evidence_sha256=_digest("old_value_verified"),
            ),
        )
        for fault, expected_outcome, expected_code in cases:
            for recovery in recoveries:
                with self.subTest(fault=type(fault).__name__, rollback=recovery.rollback.value):
                    adapter = _Adapter()
                    adapter.failures["save"] = fault
                    gate = InMemoryParameterWriteReconciliationGate()
                    result = _executor(adapter, gate).execute(_request())
                    after_recovery = result.boundary.record_recovery(recovery)

                    self.assertIs(result.error_code, expected_code)
                    self.assertIs(result.boundary.outcome, expected_outcome)
                    self.assertIs(after_recovery.outcome, expected_outcome)
                    self.assertTrue(after_recovery.recovery_requirements)
                    self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)
                    self.assertFalse(result.automatic_retry_allowed)

    def test_re_read_mismatch_is_partial_and_blocks_a_new_request(self) -> None:
        adapter = _Adapter(after="3 V")
        gate = InMemoryParameterWriteReconciliationGate()
        executor = _executor(adapter, gate)

        first = executor.execute(_request())
        calls_after_first = list(adapter.calls)
        second = executor.execute(_request(request_id=SECOND_REQUEST_ID))

        self.assertIs(first.error_code, ParameterWriteErrorCode.RE_READ_MISMATCH)
        self.assertIs(first.boundary.outcome, WriteOutcome.PARTIAL)
        self.assertFalse(first.boundary.succeeded)
        self.assertEqual(first.after.current.value if first.after is not None else None, "3")
        self.assertEqual(gate.blocked_by(TARGET), REQUEST_ID)
        self.assertIs(second.error_code, ParameterWriteErrorCode.RECONCILIATION_REQUIRED)
        self.assertEqual(adapter.calls, calls_after_first)
        self.assertFalse(first.automatic_retry_allowed)


if __name__ == "__main__":
    unittest.main()
