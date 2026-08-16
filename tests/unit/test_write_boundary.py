"""Unit tests for the offline M4 explicit write/save boundary."""

from __future__ import annotations

import sys
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.write_boundary import (  # noqa: E402
    ADS_BOUNDARY_EVIDENCE_SCHEMA,
    WRITE_BOUNDARY_SCHEMA,
    WRITE_STAGE_ORDER,
    AdsBoundaryEvidence,
    AdsBoundaryScope,
    AdsBoundaryVerification,
    HostCallBoundary,
    HostCallDisposition,
    HostCallState,
    OldValueReReadDisposition,
    RecoveryRequirement,
    RecoveryState,
    RollbackDisposition,
    TransactionState,
    WriteBoundary,
    WriteOutcome,
    WriteStage,
    WriteStageState,
    WriteStageStatus,
)

REQUEST_ID = "5e6f063f-626c-4b8b-b8e2-8ec9aec54ef8"
TARGET_FINGERPRINT = "1" * 64
EVIDENCE = "2" * 64


def _boundary(**changes: object) -> WriteBoundary:
    values: dict[str, object] = {
        "request_id": REQUEST_ID,
        "operation": "schematic.parameter.set",
        "target_fingerprint": TARGET_FINGERPRINT,
    }
    values.update(changes)
    return WriteBoundary(**values)  # type: ignore[arg-type]


def _call_boundary(stage: WriteStage) -> HostCallBoundary:
    return (
        HostCallBoundary.RETURNED
        if stage
        in {
            WriteStage.MEMORY_MODIFIED,
            WriteStage.UPDATED,
            WriteStage.SAVE_RETURNED,
            WriteStage.RE_READ_VERIFIED,
        }
        else HostCallBoundary.NOT_STARTED
    )


def _complete_through(boundary: WriteBoundary, last_stage: WriteStage) -> WriteBoundary:
    for stage in WRITE_STAGE_ORDER:
        boundary = boundary.record(
            stage,
            WriteStageStatus.COMPLETED,
            call_boundary=_call_boundary(stage),
            evidence_sha256=EVIDENCE,
        )
        if stage is last_stage:
            break
    return boundary


class WriteBoundaryTests(unittest.TestCase):
    """Verify ordered stages, conservative outcomes, and bounded audit data."""

    def test_success_requires_every_stage_including_save_and_independent_re_read(self) -> None:
        boundary = _boundary()
        for stage in WRITE_STAGE_ORDER[:-1]:
            self.assertIs(boundary.next_stage, stage)
            boundary = boundary.record(
                stage,
                WriteStageStatus.COMPLETED,
                call_boundary=_call_boundary(stage),
                evidence_sha256=EVIDENCE,
            )
            self.assertIs(boundary.outcome, WriteOutcome.IN_PROGRESS)
            self.assertFalse(boundary.succeeded)

        saved = boundary
        completed = saved.record(
            WriteStage.RE_READ_VERIFIED,
            WriteStageStatus.COMPLETED,
            call_boundary=HostCallBoundary.RETURNED,
            evidence_sha256=EVIDENCE,
        )

        self.assertTrue(saved.mutation_started)
        self.assertTrue(saved.save_started)
        self.assertIs(saved.next_stage, WriteStage.RE_READ_VERIFIED)
        self.assertFalse(saved.terminal)
        self.assertIs(completed.outcome, WriteOutcome.SUCCEEDED)
        self.assertTrue(completed.succeeded)
        self.assertTrue(completed.terminal)
        value = completed.to_dict()
        self.assertEqual(value["schema"], WRITE_BOUNDARY_SCHEMA)
        self.assertEqual(value["atomic"], False)
        stages = value["stages"]
        if not isinstance(stages, list):
            self.fail("write boundary stages must serialize as a list")
        self.assertEqual(
            [stage["stage"] for stage in stages if isinstance(stage, dict)],
            [stage.value for stage in WRITE_STAGE_ORDER],
        )

    def test_pre_mutation_failure_is_failed_no_change(self) -> None:
        boundary = _complete_through(_boundary(), WriteStage.VALIDATED).record(
            WriteStage.PREPARED,
            WriteStageStatus.FAILED,
            error_code="PRECONDITION_STALE",
            evidence_sha256=EVIDENCE,
        )

        self.assertIs(boundary.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertFalse(boundary.mutation_started)
        self.assertTrue(boundary.terminal)
        self.assertEqual(boundary.recovery_requirements, ())

    def test_any_returned_mutation_failure_is_partial_until_rollback_and_old_value_re_read(self) -> None:
        partial = _complete_through(_boundary(), WriteStage.PREPARED).record(
            WriteStage.MEMORY_MODIFIED,
            WriteStageStatus.FAILED,
            call_boundary=HostCallBoundary.RETURNED,
            error_code="MEMORY_CHANGE_FAILED",
            evidence_sha256=EVIDENCE,
            recovery_requirements=(RecoveryRequirement.DISCARD_UNSAVED_CHANGES,),
        )
        restored = partial.record_recovery(
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_SUCCEEDED,
                rollback_evidence_sha256=EVIDENCE,
                old_value_re_read=OldValueReReadDisposition.VERIFIED,
                old_value_evidence_sha256=EVIDENCE,
            )
        )

        self.assertTrue(partial.mutation_started)
        self.assertIs(partial.outcome, WriteOutcome.PARTIAL)
        self.assertIs(restored.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(restored.recovery_requirements, ())
        self.assertTrue(restored.recovery.restored_and_verified)

    def test_rollback_success_without_verified_old_value_remains_partial(self) -> None:
        partial = _complete_through(_boundary(), WriteStage.MEMORY_MODIFIED).record(
            WriteStage.UPDATED,
            WriteStageStatus.FAILED,
            call_boundary=HostCallBoundary.RETURNED,
            error_code="DESIGN_UPDATE_FAILED",
            evidence_sha256=EVIDENCE,
            recovery_requirements=(RecoveryRequirement.REOPEN_AND_RE_READ,),
        )
        rollback_only = partial.record_recovery(
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_SUCCEEDED,
                rollback_evidence_sha256=EVIDENCE,
            )
        )
        mismatch = partial.record_recovery(
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_SUCCEEDED,
                rollback_evidence_sha256=EVIDENCE,
                old_value_re_read=OldValueReReadDisposition.MISMATCH,
                old_value_evidence_sha256=EVIDENCE,
            )
        )

        self.assertIs(rollback_only.outcome, WriteOutcome.PARTIAL)
        self.assertIs(mismatch.outcome, WriteOutcome.PARTIAL)
        self.assertTrue(rollback_only.to_dict()["recovery_required"])

    def test_update_has_explicit_returned_or_completion_unknown_call_boundary(self) -> None:
        before_update = _complete_through(_boundary(), WriteStage.MEMORY_MODIFIED)
        failed = before_update.record(
            WriteStage.UPDATED,
            WriteStageStatus.FAILED,
            call_boundary=HostCallBoundary.RETURNED,
            error_code="DESIGN_UPDATE_FAILED",
            evidence_sha256=EVIDENCE,
            recovery_requirements=(RecoveryRequirement.REOPEN_AND_RE_READ,),
        )
        unknown = before_update.record(
            WriteStage.UPDATED,
            WriteStageStatus.COMPLETION_UNKNOWN,
            call_boundary=HostCallBoundary.STARTED_NOT_RETURNED,
            error_code="DESIGN_UPDATE_TIMEOUT",
            recovery_requirements=(RecoveryRequirement.VERIFY_HOST_STATE,),
        )

        self.assertIs(failed.outcome, WriteOutcome.PARTIAL)
        self.assertIs(unknown.outcome, WriteOutcome.COMPLETION_UNKNOWN)
        with self.assertRaisesRegex(ValueError, "explicit returned"):
            before_update.record(
                WriteStage.UPDATED,
                WriteStageStatus.COMPLETED,
                evidence_sha256=EVIDENCE,
            )

    def test_transport_or_observer_completion_unknown_always_requires_reconciliation(self) -> None:
        validation_unknown = _boundary().record(
            WriteStage.VALIDATED,
            WriteStageStatus.COMPLETION_UNKNOWN,
            call_boundary=HostCallBoundary.STARTED_NOT_RETURNED,
            error_code="VALIDATION_TIMEOUT",
            recovery_requirements=(RecoveryRequirement.VERIFY_HOST_STATE,),
        )
        mutation_unknown = _complete_through(_boundary(), WriteStage.PREPARED).record(
            WriteStage.MEMORY_MODIFIED,
            WriteStageStatus.COMPLETION_UNKNOWN,
            call_boundary=HostCallBoundary.STARTED_NOT_RETURNED,
            error_code="HOST_TIMEOUT",
            recovery_requirements=(RecoveryRequirement.VERIFY_HOST_STATE,),
        )
        reread_unknown = _complete_through(_boundary(), WriteStage.SAVE_RETURNED).record(
            WriteStage.RE_READ_VERIFIED,
            WriteStageStatus.COMPLETION_UNKNOWN,
            call_boundary=HostCallBoundary.STARTED_NOT_RETURNED,
            error_code="RE_READ_TIMEOUT",
            recovery_requirements=(
                RecoveryRequirement.VERIFY_HOST_STATE,
                RecoveryRequirement.REOPEN_AND_RE_READ,
            ),
        )

        for boundary in (validation_unknown, mutation_unknown, reread_unknown):
            with self.subTest(stage=boundary.stages):
                self.assertIs(boundary.outcome, WriteOutcome.COMPLETION_UNKNOWN)
                self.assertFalse(boundary.succeeded)
                self.assertTrue(boundary.recovery_requirements)

    def test_transaction_open_and_commit_have_explicit_started_returned_boundaries(self) -> None:
        open_returned = HostCallState(HostCallDisposition.RETURNED_SUCCEEDED, EVIDENCE)
        committed = TransactionState(
            open_call=open_returned,
            commit_call=HostCallState(HostCallDisposition.RETURNED_SUCCEEDED, EVIDENCE),
        )
        uncertain = TransactionState(
            open_call=open_returned,
            commit_call=HostCallState(HostCallDisposition.COMPLETION_UNKNOWN),
        )
        boundary = replace(_complete_through(_boundary(), WriteStage.RE_READ_VERIFIED), transaction=committed)
        uncertain_boundary = replace(_complete_through(_boundary(), WriteStage.UPDATED), transaction=uncertain)

        self.assertTrue(committed.open_call.started)
        self.assertTrue(committed.open_call.returned)
        self.assertTrue(committed.commit_call.started)
        self.assertIs(boundary.outcome, WriteOutcome.SUCCEEDED)
        self.assertIs(uncertain_boundary.outcome, WriteOutcome.COMPLETION_UNKNOWN)
        self.assertEqual(
            uncertain_boundary.recovery_requirements,
            (RecoveryRequirement.VERIFY_HOST_STATE,),
        )
        with self.assertRaisesRegex(ValueError, "open"):
            TransactionState(commit_call=HostCallState(HostCallDisposition.STARTED))

    def test_transaction_open_failure_is_no_change_and_commit_failure_is_partial(self) -> None:
        prepared = _complete_through(_boundary(), WriteStage.PREPARED)
        open_failed = replace(
            prepared,
            transaction=TransactionState(
                open_call=HostCallState(HostCallDisposition.RETURNED_FAILED, EVIDENCE),
            ),
        )
        mutated = _complete_through(_boundary(), WriteStage.UPDATED)
        commit_failed = replace(
            mutated,
            transaction=TransactionState(
                open_call=HostCallState(HostCallDisposition.RETURNED_SUCCEEDED, EVIDENCE),
                commit_call=HostCallState(HostCallDisposition.RETURNED_FAILED, EVIDENCE),
            ),
        )

        self.assertIs(open_failed.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertIs(commit_failed.outcome, WriteOutcome.PARTIAL)
        self.assertEqual(commit_failed.recovery_requirements, (RecoveryRequirement.VERIFY_HOST_STATE,))
        commit_restored = commit_failed.record_recovery(
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_SUCCEEDED,
                rollback_evidence_sha256=EVIDENCE,
                old_value_re_read=OldValueReReadDisposition.VERIFIED,
                old_value_evidence_sha256=EVIDENCE,
            )
        )
        self.assertIs(commit_restored.outcome, WriteOutcome.FAILED_NO_CHANGE)

        validation_only = _complete_through(_boundary(), WriteStage.VALIDATED)
        uncertain_open = replace(
            validation_only,
            transaction=TransactionState(open_call=HostCallState(HostCallDisposition.COMPLETION_UNKNOWN)),
        )
        self.assertIs(uncertain_open.outcome, WriteOutcome.COMPLETION_UNKNOWN)
        with self.assertRaisesRegex(ValueError, "transaction open"):
            replace(
                _complete_through(_boundary(), WriteStage.MEMORY_MODIFIED),
                transaction=TransactionState(open_call=HostCallState(HostCallDisposition.COMPLETION_UNKNOWN)),
            )
        with self.assertRaisesRegex(ValueError, "update completed"):
            replace(
                _complete_through(_boundary(), WriteStage.MEMORY_MODIFIED),
                transaction=TransactionState(
                    open_call=HostCallState(HostCallDisposition.RETURNED_SUCCEEDED, EVIDENCE),
                    commit_call=HostCallState(HostCallDisposition.STARTED),
                ),
            )
        with self.assertRaisesRegex(ValueError, "committed"):
            replace(
                _complete_through(_boundary(), WriteStage.SAVE_RETURNED),
                transaction=TransactionState(
                    open_call=HostCallState(HostCallDisposition.RETURNED_SUCCEEDED, EVIDENCE),
                ),
            )

    def test_rollback_completion_unknown_overrides_partial_until_reconciled(self) -> None:
        partial = _complete_through(_boundary(), WriteStage.UPDATED).record(
            WriteStage.SAVE_RETURNED,
            WriteStageStatus.FAILED,
            call_boundary=HostCallBoundary.RETURNED,
            error_code="SAVE_FAILED",
            evidence_sha256=EVIDENCE,
            recovery_requirements=(RecoveryRequirement.RESTORE_FROM_SNAPSHOT,),
        )
        rollback_unknown = partial.record_recovery(RecoveryState(rollback=RollbackDisposition.COMPLETION_UNKNOWN))

        self.assertTrue(partial.save_started)
        self.assertIs(partial.outcome, WriteOutcome.PARTIAL)
        self.assertIs(rollback_unknown.outcome, WriteOutcome.COMPLETION_UNKNOWN)

    def test_save_completion_unknown_cannot_be_cleared_by_in_process_rollback(self) -> None:
        save_unknown = _complete_through(_boundary(), WriteStage.UPDATED).record(
            WriteStage.SAVE_RETURNED,
            WriteStageStatus.COMPLETION_UNKNOWN,
            call_boundary=HostCallBoundary.STARTED_NOT_RETURNED,
            error_code="SAVE_TIMEOUT",
            recovery_requirements=(
                RecoveryRequirement.VERIFY_HOST_STATE,
                RecoveryRequirement.REOPEN_AND_RE_READ,
            ),
        )
        rolled_back = save_unknown.record_recovery(
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_SUCCEEDED,
                rollback_evidence_sha256=EVIDENCE,
                old_value_re_read=OldValueReReadDisposition.VERIFIED,
                old_value_evidence_sha256=EVIDENCE,
            )
        )

        self.assertIs(rolled_back.outcome, WriteOutcome.COMPLETION_UNKNOWN)
        self.assertEqual(rolled_back.recovery_requirements, save_unknown.recovery_requirements)

    def test_returned_save_failure_cannot_be_cleared_by_in_process_rollback(self) -> None:
        save_failed = _complete_through(_boundary(), WriteStage.UPDATED).record(
            WriteStage.SAVE_RETURNED,
            WriteStageStatus.FAILED,
            call_boundary=HostCallBoundary.RETURNED,
            error_code="SAVE_FAILED",
            evidence_sha256=EVIDENCE,
            recovery_requirements=(
                RecoveryRequirement.REOPEN_AND_RE_READ,
                RecoveryRequirement.RESTORE_FROM_SNAPSHOT,
            ),
        )
        rolled_back = save_failed.record_recovery(
            RecoveryState(
                rollback=RollbackDisposition.RETURNED_SUCCEEDED,
                rollback_evidence_sha256=EVIDENCE,
                old_value_re_read=OldValueReReadDisposition.VERIFIED,
                old_value_evidence_sha256=EVIDENCE,
            )
        )

        self.assertIs(rolled_back.outcome, WriteOutcome.PARTIAL)
        self.assertEqual(rolled_back.recovery_requirements, save_failed.recovery_requirements)

    def test_transition_order_and_terminal_state_fail_closed(self) -> None:
        boundary = _boundary()
        with self.assertRaisesRegex(ValueError, "next fixed"):
            boundary.record(WriteStage.PREPARED, WriteStageStatus.COMPLETED, evidence_sha256=EVIDENCE)
        with self.assertRaisesRegex(ValueError, "not-attempted"):
            boundary.record(WriteStage.VALIDATED, WriteStageStatus.NOT_ATTEMPTED)

        failed = boundary.record(
            WriteStage.VALIDATED,
            WriteStageStatus.FAILED,
            error_code="INVALID_VALUE",
            evidence_sha256=EVIDENCE,
        )
        with self.assertRaisesRegex(ValueError, "terminal"):
            failed.record(WriteStage.PREPARED, WriteStageStatus.COMPLETED, evidence_sha256=EVIDENCE)

    def test_direct_construction_rejects_skips_or_continuation_after_failure(self) -> None:
        skipped = (
            WriteStageState(WriteStage.VALIDATED),
            WriteStageState(WriteStage.PREPARED, WriteStageStatus.COMPLETED, evidence_sha256=EVIDENCE),
            *(WriteStageState(stage) for stage in WRITE_STAGE_ORDER[2:]),
        )
        after_failure = (
            WriteStageState(
                WriteStage.VALIDATED,
                WriteStageStatus.FAILED,
                error_code="INVALID_VALUE",
                evidence_sha256=EVIDENCE,
            ),
            WriteStageState(WriteStage.PREPARED, WriteStageStatus.COMPLETED, evidence_sha256=EVIDENCE),
            *(WriteStageState(stage) for stage in WRITE_STAGE_ORDER[2:]),
        )

        with self.assertRaisesRegex(ValueError, "skip"):
            _boundary(stages=skipped)
        with self.assertRaisesRegex(ValueError, "terminal"):
            _boundary(stages=after_failure)

    def test_stage_metadata_is_strict_and_mutation_save_call_boundaries_are_mandatory(self) -> None:
        with self.assertRaisesRegex(ValueError, "started host call"):
            WriteStageState(
                WriteStage.VALIDATED,
                WriteStageStatus.COMPLETION_UNKNOWN,
                error_code="TIMEOUT",
            )
        with self.assertRaisesRegex(ValueError, "explicit returned"):
            WriteStageState(
                WriteStage.MEMORY_MODIFIED,
                WriteStageStatus.FAILED,
                error_code="FAILED",
                evidence_sha256=EVIDENCE,
            )
        with self.assertRaisesRegex(ValueError, "uppercase"):
            WriteStageState(
                WriteStage.VALIDATED,
                WriteStageStatus.FAILED,
                error_code="raw exception text",
                evidence_sha256=EVIDENCE,
            )
        with self.assertRaisesRegex(ValueError, "possible or unknown"):
            _complete_through(_boundary(), WriteStage.PREPARED).record(
                WriteStage.MEMORY_MODIFIED,
                WriteStageStatus.FAILED,
                call_boundary=HostCallBoundary.RETURNED,
                error_code="FAILED",
                evidence_sha256=EVIDENCE,
            )

    def test_ads_transaction_and_undo_scope_default_unknown_and_cannot_claim_saved(self) -> None:
        unknown = AdsBoundaryEvidence()
        verified = AdsBoundaryEvidence(
            verification=AdsBoundaryVerification.LIVE_VERIFIED,
            transaction_scope=AdsBoundaryScope.UPDATED,
            undo_scope=AdsBoundaryScope.MEMORY_MODIFIED,
            evidence_sha256=EVIDENCE,
        )

        self.assertEqual(
            unknown.to_dict(),
            {
                "schema": ADS_BOUNDARY_EVIDENCE_SCHEMA,
                "verification": "unknown",
                "transaction_scope": "unknown",
                "undo_scope": "unknown",
                "evidence_sha256": None,
            },
        )
        self.assertNotIn("saved", {scope.value for scope in AdsBoundaryScope})
        self.assertEqual(_boundary(ads_boundaries=verified).to_dict()["atomic"], False)
        with self.assertRaisesRegex(ValueError, "unknown ADS"):
            AdsBoundaryEvidence(transaction_scope=AdsBoundaryScope.UPDATED)

    def test_models_are_frozen_and_identity_fields_are_strict(self) -> None:
        boundary = _boundary()
        with self.assertRaises(FrozenInstanceError):
            boundary.operation = "schematic.raw"  # type: ignore[misc]
        with self.assertRaisesRegex(ValueError, "UUID"):
            _boundary(request_id="not-a-request")
        with self.assertRaisesRegex(ValueError, "lowercase dotted"):
            _boundary(operation="schematic.parameter.set;raw")
        with self.assertRaisesRegex(ValueError, "target_fingerprint"):
            _boundary(target_fingerprint="0" * 63)
        with self.assertRaisesRegex(TypeError, "fixed six-stage"):
            replace(boundary, stages=())


if __name__ == "__main__":
    unittest.main()
