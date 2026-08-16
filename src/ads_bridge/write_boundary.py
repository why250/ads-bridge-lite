"""Immutable stage model for bounded ADS design writes and saves."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Final
from uuid import UUID

from ads_bridge._json import JSONValue

WRITE_BOUNDARY_SCHEMA: Final = "ads-bridge-write-boundary/1"
ADS_BOUNDARY_EVIDENCE_SCHEMA: Final = "ads-bridge-ads-boundary-evidence/1"
TRANSACTION_STATE_SCHEMA: Final = "ads-bridge-transaction-state/1"
RECOVERY_STATE_SCHEMA: Final = "ads-bridge-write-recovery-state/1"
MAX_WRITE_STAGES: Final = 6
MAX_ERROR_CODE_CODEPOINTS: Final = 64
MAX_RECOVERY_REQUIREMENTS: Final = 4

_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")
_ERROR_CODE_PATTERN: Final = re.compile(r"^[A-Z][A-Z0-9_]*$")
_SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")


class WriteStage(StrEnum):
    """Ordered observable stages in one explicit design-write boundary."""

    VALIDATED = "validated"
    PREPARED = "prepared"
    MEMORY_MODIFIED = "memory_modified"
    UPDATED = "updated"
    SAVE_RETURNED = "save_returned"
    RE_READ_VERIFIED = "re_read_verified"


WRITE_STAGE_ORDER: Final = (
    WriteStage.VALIDATED,
    WriteStage.PREPARED,
    WriteStage.MEMORY_MODIFIED,
    WriteStage.UPDATED,
    WriteStage.SAVE_RETURNED,
    WriteStage.RE_READ_VERIFIED,
)


class WriteStageStatus(StrEnum):
    """Known state of one stage, including explicitly uncertain completion."""

    NOT_ATTEMPTED = "not_attempted"
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"
    COMPLETION_UNKNOWN = "completion_unknown"


class HostCallBoundary(StrEnum):
    """Whether a stage's host call never started, is outstanding, or returned."""

    NOT_STARTED = "not_started"
    STARTED_NOT_RETURNED = "started_not_returned"
    RETURNED = "returned"


class HostCallDisposition(StrEnum):
    """Started/returned disposition for transaction open or commit."""

    NOT_STARTED = "not_started"
    STARTED = "started"
    RETURNED_SUCCEEDED = "returned_succeeded"
    RETURNED_FAILED = "returned_failed"
    COMPLETION_UNKNOWN = "completion_unknown"


class WriteOutcome(StrEnum):
    """Fail-closed aggregate outcome derived from all observable boundaries."""

    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED_NO_CHANGE = "failed_no_change"
    PARTIAL = "partial"
    COMPLETION_UNKNOWN = "completion_unknown"


class RecoveryRequirement(StrEnum):
    """Bounded recovery action that may be required after a write attempt."""

    VERIFY_HOST_STATE = "verify_host_state"
    DISCARD_UNSAVED_CHANGES = "discard_unsaved_changes"
    REOPEN_AND_RE_READ = "reopen_and_re_read"
    RESTORE_FROM_SNAPSHOT = "restore_from_snapshot"
    MANUAL_INTERVENTION = "manual_intervention"


class RollbackDisposition(StrEnum):
    """Observed disposition of an explicit rollback attempt."""

    NOT_ATTEMPTED = "not_attempted"
    NOT_AVAILABLE = "not_available"
    RETURNED_SUCCEEDED = "returned_succeeded"
    RETURNED_FAILED = "returned_failed"
    PARTIAL = "partial"
    COMPLETION_UNKNOWN = "completion_unknown"


class OldValueReReadDisposition(StrEnum):
    """Independent old-value verification performed after successful rollback."""

    NOT_ATTEMPTED = "not_attempted"
    VERIFIED = "verified"
    MISMATCH = "mismatch"
    FAILED = "failed"
    COMPLETION_UNKNOWN = "completion_unknown"


class AdsBoundaryScope(StrEnum):
    """Furthest in-memory stage covered by an ADS transaction or undo scope."""

    UNKNOWN = "unknown"
    NOT_AVAILABLE = "not_available"
    MEMORY_MODIFIED = "memory_modified"
    UPDATED = "updated"


class AdsBoundaryVerification(StrEnum):
    """Evidence level for ADS-specific transaction and undo semantics."""

    UNKNOWN = "unknown"
    LIVE_VERIFIED = "live_verified"


@dataclass(frozen=True)
class HostCallState:
    """Bounded audit state for a transaction open or commit host call."""

    disposition: HostCallDisposition = HostCallDisposition.NOT_STARTED
    evidence_sha256: str | None = None

    def __post_init__(self) -> None:
        """Require evidence for authoritative returned dispositions."""

        if not isinstance(self.disposition, HostCallDisposition):
            raise TypeError("host call disposition must be a HostCallDisposition")
        if self.disposition is HostCallDisposition.NOT_STARTED:
            if self.evidence_sha256 is not None:
                raise ValueError("a host call that never started cannot carry evidence")
        elif (
            self.disposition in {HostCallDisposition.RETURNED_SUCCEEDED, HostCallDisposition.RETURNED_FAILED}
            or self.evidence_sha256 is not None
        ):
            _require_sha256(self.evidence_sha256, field_name="host call evidence_sha256")

    @property
    def started(self) -> bool:
        """Return whether the host invocation boundary was crossed."""

        return self.disposition is not HostCallDisposition.NOT_STARTED

    @property
    def returned(self) -> bool:
        """Return whether the host invocation returned authoritatively."""

        return self.disposition in {HostCallDisposition.RETURNED_SUCCEEDED, HostCallDisposition.RETURNED_FAILED}

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable call-boundary representation."""

        return {
            "disposition": self.disposition.value,
            "started": self.started,
            "returned": self.returned,
            "evidence_sha256": self.evidence_sha256,
        }


@dataclass(frozen=True)
class TransactionState:
    """Explicit transaction-open and transaction-commit call boundaries."""

    open_call: HostCallState = field(default_factory=HostCallState)
    commit_call: HostCallState = field(default_factory=HostCallState)

    def __post_init__(self) -> None:
        """Reject a commit attempt without a successful returned open."""

        if not isinstance(self.open_call, HostCallState) or not isinstance(self.commit_call, HostCallState):
            raise TypeError("transaction calls must be HostCallState values")
        if self.commit_call.started and self.open_call.disposition is not HostCallDisposition.RETURNED_SUCCEEDED:
            raise ValueError("transaction commit cannot start before transaction open returned successfully")

    @property
    def completion_unknown(self) -> bool:
        """Return whether transaction open or commit needs host reconciliation."""

        return any(
            call.disposition in {HostCallDisposition.STARTED, HostCallDisposition.COMPLETION_UNKNOWN}
            for call in (self.open_call, self.commit_call)
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable explicit transaction schema."""

        return {
            "schema": TRANSACTION_STATE_SCHEMA,
            "open": self.open_call.to_dict(),
            "commit": self.commit_call.to_dict(),
        }


@dataclass(frozen=True)
class RecoveryState:
    """Rollback disposition plus independent old-value re-read evidence."""

    rollback: RollbackDisposition = RollbackDisposition.NOT_ATTEMPTED
    rollback_evidence_sha256: str | None = None
    old_value_re_read: OldValueReReadDisposition = OldValueReReadDisposition.NOT_ATTEMPTED
    old_value_evidence_sha256: str | None = None

    def __post_init__(self) -> None:
        """Require rollback before old-value verification and bounded evidence."""

        if not isinstance(self.rollback, RollbackDisposition):
            raise TypeError("rollback must be a RollbackDisposition")
        if not isinstance(self.old_value_re_read, OldValueReReadDisposition):
            raise TypeError("old_value_re_read must be an OldValueReReadDisposition")
        _validate_disposition_evidence(
            self.rollback.value,
            self.rollback_evidence_sha256,
            unattempted={RollbackDisposition.NOT_ATTEMPTED.value},
            uncertain={RollbackDisposition.COMPLETION_UNKNOWN.value},
            field_name="rollback_evidence_sha256",
        )
        _validate_disposition_evidence(
            self.old_value_re_read.value,
            self.old_value_evidence_sha256,
            unattempted={OldValueReReadDisposition.NOT_ATTEMPTED.value},
            uncertain={OldValueReReadDisposition.COMPLETION_UNKNOWN.value},
            field_name="old_value_evidence_sha256",
        )
        if (
            self.old_value_re_read is not OldValueReReadDisposition.NOT_ATTEMPTED
            and self.rollback is not RollbackDisposition.RETURNED_SUCCEEDED
        ):
            raise ValueError("old-value re-read requires a successfully returned rollback")

    @property
    def restored_and_verified(self) -> bool:
        """Return whether rollback and independent old-value verification both succeeded."""

        return (
            self.rollback is RollbackDisposition.RETURNED_SUCCEEDED
            and self.old_value_re_read is OldValueReReadDisposition.VERIFIED
        )

    @property
    def completion_unknown(self) -> bool:
        """Return whether rollback or verification still needs reconciliation."""

        return (
            self.rollback is RollbackDisposition.COMPLETION_UNKNOWN
            or self.old_value_re_read is OldValueReReadDisposition.COMPLETION_UNKNOWN
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable rollback and old-value verification schema."""

        return {
            "schema": RECOVERY_STATE_SCHEMA,
            "rollback": self.rollback.value,
            "rollback_evidence_sha256": self.rollback_evidence_sha256,
            "old_value_re_read": self.old_value_re_read.value,
            "old_value_evidence_sha256": self.old_value_evidence_sha256,
            "restored_and_verified": self.restored_and_verified,
        }


@dataclass(frozen=True)
class AdsBoundaryEvidence:
    """Verified ADS transaction/undo scope without making an atomicity claim."""

    verification: AdsBoundaryVerification = AdsBoundaryVerification.UNKNOWN
    transaction_scope: AdsBoundaryScope = AdsBoundaryScope.UNKNOWN
    undo_scope: AdsBoundaryScope = AdsBoundaryScope.UNKNOWN
    evidence_sha256: str | None = None

    def __post_init__(self) -> None:
        """Reject speculative or incomplete host-boundary claims."""

        if not isinstance(self.verification, AdsBoundaryVerification):
            raise TypeError("ADS boundary verification must be an AdsBoundaryVerification")
        if not isinstance(self.transaction_scope, AdsBoundaryScope) or not isinstance(
            self.undo_scope, AdsBoundaryScope
        ):
            raise TypeError("ADS transaction and undo scopes must be AdsBoundaryScope values")
        if self.verification is AdsBoundaryVerification.UNKNOWN:
            if (
                self.transaction_scope is not AdsBoundaryScope.UNKNOWN
                or self.undo_scope is not AdsBoundaryScope.UNKNOWN
                or self.evidence_sha256 is not None
            ):
                raise ValueError("unknown ADS boundaries cannot carry scope or evidence claims")
            return
        if AdsBoundaryScope.UNKNOWN in {self.transaction_scope, self.undo_scope}:
            raise ValueError("live-verified ADS boundaries require explicit transaction and undo scopes")
        _require_sha256(self.evidence_sha256, field_name="ADS boundary evidence_sha256")

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable ADS-boundary evidence schema."""

        return {
            "schema": ADS_BOUNDARY_EVIDENCE_SCHEMA,
            "verification": self.verification.value,
            "transaction_scope": self.transaction_scope.value,
            "undo_scope": self.undo_scope.value,
            "evidence_sha256": self.evidence_sha256,
        }


UNKNOWN_ADS_BOUNDARY_EVIDENCE: Final = AdsBoundaryEvidence()


@dataclass(frozen=True)
class WriteStageState:
    """Immutable, bounded audit state for one fixed write stage."""

    stage: WriteStage
    status: WriteStageStatus = WriteStageStatus.NOT_ATTEMPTED
    call_boundary: HostCallBoundary = HostCallBoundary.NOT_STARTED
    error_code: str | None = None
    evidence_sha256: str | None = None
    recovery_requirements: tuple[RecoveryRequirement, ...] = ()

    def __post_init__(self) -> None:
        """Validate stage metadata without retaining raw diagnostics or values."""

        if not isinstance(self.stage, WriteStage):
            raise TypeError("write stage must be a WriteStage")
        if not isinstance(self.status, WriteStageStatus):
            raise TypeError("write stage status must be a WriteStageStatus")
        if not isinstance(self.call_boundary, HostCallBoundary):
            raise TypeError("call_boundary must be a HostCallBoundary")
        if not isinstance(self.recovery_requirements, tuple) or not all(
            isinstance(item, RecoveryRequirement) for item in self.recovery_requirements
        ):
            raise TypeError("recovery_requirements must be a tuple of RecoveryRequirement values")
        if len(self.recovery_requirements) > MAX_RECOVERY_REQUIREMENTS or len(set(self.recovery_requirements)) != len(
            self.recovery_requirements
        ):
            raise ValueError("recovery_requirements must be bounded and unique")

        if self.status is WriteStageStatus.NOT_ATTEMPTED:
            if (
                self.call_boundary is not HostCallBoundary.NOT_STARTED
                or self.error_code is not None
                or self.evidence_sha256 is not None
                or self.recovery_requirements
            ):
                raise ValueError("not-attempted stages cannot carry call, audit, or recovery claims")
            return
        if self.status is WriteStageStatus.COMPLETED:
            if self.error_code is not None or self.recovery_requirements:
                raise ValueError("completed stages cannot carry an error or recovery requirement")
        elif self.error_code is None:
            raise ValueError("non-completed attempted stages require a stable error_code")
        _require_error_code(self.error_code)
        if self.status is WriteStageStatus.COMPLETION_UNKNOWN:
            if self.call_boundary is not HostCallBoundary.STARTED_NOT_RETURNED:
                raise ValueError("completion_unknown requires a started host call that did not return")
        elif self.call_boundary is HostCallBoundary.STARTED_NOT_RETURNED:
            raise ValueError("started-not-returned calls require completion_unknown status")
        if (
            self.stage
            in {
                WriteStage.MEMORY_MODIFIED,
                WriteStage.UPDATED,
                WriteStage.SAVE_RETURNED,
                WriteStage.RE_READ_VERIFIED,
            }
            and self.status is not WriteStageStatus.COMPLETION_UNKNOWN
            and self.call_boundary is not HostCallBoundary.RETURNED
        ):
            raise ValueError(
                "mutation, update, save, and re-read stages require an explicit returned host-call boundary"
            )
        if self.status is not WriteStageStatus.COMPLETION_UNKNOWN or self.evidence_sha256 is not None:
            _require_sha256(self.evidence_sha256, field_name="stage evidence_sha256")

    @property
    def call_started(self) -> bool:
        """Return whether this stage crossed a host invocation boundary."""

        return self.call_boundary is not HostCallBoundary.NOT_STARTED

    @property
    def call_returned(self) -> bool:
        """Return whether this stage's host invocation returned authoritatively."""

        return self.call_boundary is HostCallBoundary.RETURNED

    def to_dict(self) -> dict[str, JSONValue]:
        """Return one stage's stable public audit representation."""

        return {
            "stage": self.stage.value,
            "status": self.status.value,
            "call_boundary": self.call_boundary.value,
            "call_started": self.call_started,
            "call_returned": self.call_returned,
            "error_code": self.error_code,
            "evidence_sha256": self.evidence_sha256,
            "recovery_requirements": [item.value for item in self.recovery_requirements],
        }


def _empty_stages() -> tuple[WriteStageState, ...]:
    return tuple(WriteStageState(stage) for stage in WRITE_STAGE_ORDER)


@dataclass(frozen=True)
class WriteBoundary:
    """Functional state machine for validation, mutation, update, save, and re-read."""

    request_id: str
    operation: str
    target_fingerprint: str
    stages: tuple[WriteStageState, ...] = field(default_factory=_empty_stages)
    transaction: TransactionState = field(default_factory=TransactionState)
    recovery: RecoveryState = field(default_factory=RecoveryState)
    ads_boundaries: AdsBoundaryEvidence = UNKNOWN_ADS_BOUNDARY_EVIDENCE

    def __post_init__(self) -> None:
        """Enforce exact stage ordering and fail-closed terminal semantics."""

        _require_request_id(self.request_id)
        if (
            not isinstance(self.operation, str)
            or len(self.operation) > 128
            or _OPERATION_NAME_PATTERN.fullmatch(self.operation) is None
        ):
            raise ValueError("write operation must use bounded lowercase dotted identifier form")
        _require_sha256(self.target_fingerprint, field_name="target_fingerprint")
        if not isinstance(self.stages, tuple) or len(self.stages) != MAX_WRITE_STAGES:
            raise TypeError("stages must be the fixed six-stage tuple")
        if not all(isinstance(item, WriteStageState) for item in self.stages):
            raise TypeError("stages must contain only WriteStageState values")
        if tuple(item.stage for item in self.stages) != WRITE_STAGE_ORDER:
            raise ValueError("write stages must use the fixed ordered boundary")
        if not isinstance(self.transaction, TransactionState):
            raise TypeError("transaction must be a TransactionState")
        if not isinstance(self.recovery, RecoveryState):
            raise TypeError("recovery must be a RecoveryState")
        if not isinstance(self.ads_boundaries, AdsBoundaryEvidence):
            raise TypeError("ads_boundaries must be AdsBoundaryEvidence")

        first_not_attempted: int | None = None
        terminal_index: int | None = None
        for index, state in enumerate(self.stages):
            if state.status is WriteStageStatus.NOT_ATTEMPTED:
                if first_not_attempted is None:
                    first_not_attempted = index
                continue
            if first_not_attempted is not None:
                raise ValueError("write stages cannot skip an earlier stage")
            if terminal_index is not None:
                raise ValueError("write stages cannot continue after a terminal status")
            if state.status is not WriteStageStatus.COMPLETED:
                terminal_index = index

        if (
            self.transaction.open_call.started
            and self.transaction.open_call.disposition is not HostCallDisposition.RETURNED_SUCCEEDED
            and self.mutation_started
        ):
            raise ValueError("mutation cannot start before transaction open returned successfully")
        updated_completed = (
            self.stages[WRITE_STAGE_ORDER.index(WriteStage.UPDATED)].status is WriteStageStatus.COMPLETED
        )
        if self.transaction.commit_call.started and not updated_completed:
            raise ValueError("transaction commit cannot start before design update completed")
        save_attempted = (
            self.stages[WRITE_STAGE_ORDER.index(WriteStage.SAVE_RETURNED)].status is not WriteStageStatus.NOT_ATTEMPTED
        )
        if (
            save_attempted
            and self.transaction.open_call.disposition is HostCallDisposition.RETURNED_SUCCEEDED
            and self.transaction.commit_call.disposition is not HostCallDisposition.RETURNED_SUCCEEDED
        ):
            raise ValueError("save cannot start before an opened transaction committed successfully")

        if self.recovery.rollback is not RollbackDisposition.NOT_ATTEMPTED and not self.mutation_started:
            raise ValueError("rollback cannot be recorded before mutation started")
        if terminal_index is None:
            transaction_terminal = (
                self.transaction.commit_call.disposition
                in {
                    HostCallDisposition.RETURNED_FAILED,
                    HostCallDisposition.COMPLETION_UNKNOWN,
                }
                or self.transaction.completion_unknown
            )
            if self.recovery.rollback is not RollbackDisposition.NOT_ATTEMPTED and not transaction_terminal:
                raise ValueError("rollback requires a terminal failed, partial, or unknown stage")
            return

        terminal = self.stages[terminal_index]
        uncertain = terminal.status is WriteStageStatus.COMPLETION_UNKNOWN
        side_effect_possible = self.mutation_started
        recovery_required = uncertain or side_effect_possible
        if recovery_required != bool(terminal.recovery_requirements):
            raise ValueError("terminal recovery requirements do not match the possible or unknown design state")
        if terminal.status is WriteStageStatus.PARTIAL and not side_effect_possible:
            raise ValueError("partial status is invalid before mutation started")

    @property
    def mutation_started(self) -> bool:
        """Return whether the explicit memory-mutation call boundary was crossed."""

        return self.stages[WRITE_STAGE_ORDER.index(WriteStage.MEMORY_MODIFIED)].call_started

    @property
    def save_started(self) -> bool:
        """Return whether the explicit save call boundary was crossed."""

        return self.stages[WRITE_STAGE_ORDER.index(WriteStage.SAVE_RETURNED)].call_started

    @property
    def outcome(self) -> WriteOutcome:
        """Return the conservative aggregate outcome; only verified re-read succeeds."""

        attempted = tuple(state for state in self.stages if state.status is not WriteStageStatus.NOT_ATTEMPTED)
        uncertain = (
            bool(attempted and attempted[-1].status is WriteStageStatus.COMPLETION_UNKNOWN)
            or self.transaction.completion_unknown
            or self.recovery.completion_unknown
        )
        if uncertain:
            return WriteOutcome.COMPLETION_UNKNOWN
        save_terminal_not_successful = bool(
            attempted
            and attempted[-1].stage is WriteStage.SAVE_RETURNED
            and attempted[-1].status is not WriteStageStatus.COMPLETED
        )
        if self.recovery.restored_and_verified and not save_terminal_not_successful:
            return WriteOutcome.FAILED_NO_CHANGE
        if self.transaction.open_call.disposition is HostCallDisposition.RETURNED_FAILED:
            return WriteOutcome.FAILED_NO_CHANGE
        if self.transaction.commit_call.disposition is HostCallDisposition.RETURNED_FAILED:
            return WriteOutcome.PARTIAL
        if not attempted:
            return WriteOutcome.IN_PROGRESS
        terminal = attempted[-1]
        if terminal.status is WriteStageStatus.COMPLETED:
            if terminal.stage is WriteStage.RE_READ_VERIFIED:
                return WriteOutcome.SUCCEEDED
            return WriteOutcome.IN_PROGRESS
        if not self.mutation_started or (self.recovery.restored_and_verified and not save_terminal_not_successful):
            return WriteOutcome.FAILED_NO_CHANGE
        return WriteOutcome.PARTIAL

    @property
    def succeeded(self) -> bool:
        """Return true only after explicit save and independent re-read verification."""

        return self.outcome is WriteOutcome.SUCCEEDED

    @property
    def terminal(self) -> bool:
        """Return whether no forward write stage may be recorded."""

        return self.outcome is not WriteOutcome.IN_PROGRESS

    @property
    def next_stage(self) -> WriteStage | None:
        """Return the only stage allowed next, or ``None`` after termination."""

        if self.terminal:
            return None
        for state in self.stages:
            if state.status is WriteStageStatus.NOT_ATTEMPTED:
                return state.stage
        return None

    @property
    def recovery_requirements(self) -> tuple[RecoveryRequirement, ...]:
        """Return outstanding recovery actions, cleared only by verified restoration."""

        attempted = tuple(state for state in self.stages if state.status is not WriteStageStatus.NOT_ATTEMPTED)
        completion_unknown = (
            bool(attempted and attempted[-1].status is WriteStageStatus.COMPLETION_UNKNOWN)
            or self.transaction.completion_unknown
            or self.recovery.completion_unknown
        )
        save_terminal_not_successful = bool(
            attempted
            and attempted[-1].stage is WriteStage.SAVE_RETURNED
            and attempted[-1].status is not WriteStageStatus.COMPLETED
        )
        if self.recovery.restored_and_verified and not completion_unknown and not save_terminal_not_successful:
            return ()
        for state in reversed(self.stages):
            if state.status is not WriteStageStatus.NOT_ATTEMPTED:
                if state.recovery_requirements:
                    return state.recovery_requirements
                break
        if self.transaction.completion_unknown or self.recovery.completion_unknown:
            return (RecoveryRequirement.VERIFY_HOST_STATE,)
        if self.transaction.commit_call.disposition is HostCallDisposition.RETURNED_FAILED:
            return (RecoveryRequirement.VERIFY_HOST_STATE,)
        return ()

    def record(
        self,
        stage: WriteStage,
        status: WriteStageStatus,
        *,
        call_boundary: HostCallBoundary = HostCallBoundary.NOT_STARTED,
        error_code: str | None = None,
        evidence_sha256: str | None = None,
        recovery_requirements: tuple[RecoveryRequirement, ...] = (),
    ) -> WriteBoundary:
        """Return a new boundary with exactly the next stage recorded."""

        if not isinstance(stage, WriteStage):
            raise TypeError("recorded stage must be a WriteStage")
        if not isinstance(status, WriteStageStatus):
            raise TypeError("recorded status must be a WriteStageStatus")
        if status is WriteStageStatus.NOT_ATTEMPTED:
            raise ValueError("record cannot append a not-attempted stage")
        if self.terminal:
            raise ValueError("terminal write boundaries cannot be advanced")
        if stage is not self.next_stage:
            raise ValueError("only the next fixed write stage may be recorded")
        index = WRITE_STAGE_ORDER.index(stage)
        updated = list(self.stages)
        updated[index] = WriteStageState(
            stage=stage,
            status=status,
            call_boundary=call_boundary,
            error_code=error_code,
            evidence_sha256=evidence_sha256,
            recovery_requirements=recovery_requirements,
        )
        return replace(self, stages=tuple(updated))

    def record_recovery(self, recovery: RecoveryState) -> WriteBoundary:
        """Return a new terminal boundary with explicit rollback and old-value evidence."""

        if not isinstance(recovery, RecoveryState):
            raise TypeError("recorded recovery must be a RecoveryState")
        if self.outcome not in {WriteOutcome.PARTIAL, WriteOutcome.COMPLETION_UNKNOWN}:
            raise ValueError("recovery can only be attached to a partial or completion-unknown write")
        return replace(self, recovery=recovery)

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the bounded audit schema without asserting ADS atomicity."""

        return {
            "schema": WRITE_BOUNDARY_SCHEMA,
            "request_id": self.request_id,
            "operation": self.operation,
            "target_fingerprint": self.target_fingerprint,
            "atomic": False,
            "outcome": self.outcome.value,
            "succeeded": self.succeeded,
            "terminal": self.terminal,
            "next_stage": None if self.next_stage is None else self.next_stage.value,
            "mutation_started": self.mutation_started,
            "save_started": self.save_started,
            "recovery_required": bool(self.recovery_requirements),
            "recovery_requirements": [item.value for item in self.recovery_requirements],
            "transaction": self.transaction.to_dict(),
            "recovery": self.recovery.to_dict(),
            "ads_boundaries": self.ads_boundaries.to_dict(),
            "stages": [state.to_dict() for state in self.stages],
        }


def _validate_disposition_evidence(
    disposition: str,
    evidence_sha256: object,
    *,
    unattempted: set[str],
    uncertain: set[str],
    field_name: str,
) -> None:
    if disposition in unattempted:
        if evidence_sha256 is not None:
            raise ValueError(f"{field_name} cannot be present when no action was attempted")
    elif disposition not in uncertain or evidence_sha256 is not None:
        _require_sha256(evidence_sha256, field_name=field_name)


def _require_request_id(value: object) -> None:
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("request_id must be a canonical lowercase UUID")
    try:
        parsed = UUID(value)
    except (AttributeError, ValueError) as exc:
        raise ValueError("request_id must be a canonical lowercase UUID") from exc
    if str(parsed) != value:
        raise ValueError("request_id must be a canonical lowercase UUID")


def _require_sha256(value: object, *, field_name: str) -> None:
    if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{field_name} must be a lowercase SHA-256")


def _require_error_code(value: object) -> None:
    if value is None:
        return
    if (
        not isinstance(value, str)
        or len(value) > MAX_ERROR_CODE_CODEPOINTS
        or _ERROR_CODE_PATTERN.fullmatch(value) is None
    ):
        raise ValueError("stage error_code must be a bounded uppercase identifier")


__all__ = [
    "ADS_BOUNDARY_EVIDENCE_SCHEMA",
    "MAX_ERROR_CODE_CODEPOINTS",
    "MAX_RECOVERY_REQUIREMENTS",
    "MAX_WRITE_STAGES",
    "RECOVERY_STATE_SCHEMA",
    "TRANSACTION_STATE_SCHEMA",
    "UNKNOWN_ADS_BOUNDARY_EVIDENCE",
    "WRITE_BOUNDARY_SCHEMA",
    "WRITE_STAGE_ORDER",
    "AdsBoundaryEvidence",
    "AdsBoundaryScope",
    "AdsBoundaryVerification",
    "HostCallBoundary",
    "HostCallDisposition",
    "HostCallState",
    "OldValueReReadDisposition",
    "RecoveryRequirement",
    "RecoveryState",
    "RollbackDisposition",
    "TransactionState",
    "WriteBoundary",
    "WriteOutcome",
    "WriteStage",
    "WriteStageState",
    "WriteStageStatus",
]
