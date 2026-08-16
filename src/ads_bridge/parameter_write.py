"""Offline orchestration for one allowlisted ADS parameter write slice."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final, Protocol, TypeVar, runtime_checkable

from ads_bridge._json import JSONValue
from ads_bridge.catalog import CatalogReference
from ads_bridge.change_preview import ChangePreviewError, ChangePreviewService
from ads_bridge.parameter_validation import (
    NormalizedParameterValue,
    ParameterConstraintRegistry,
    ParameterState,
    ParameterTarget,
    ParameterValidationError,
    ParameterValidator,
    ValidatedParameterChange,
)
from ads_bridge.policy import (
    DEFAULT_DESIGN_POLICY,
    DesignPolicyHook,
    DesignRiskClass,
    PolicyAuditField,
    PolicyEvidence,
    PolicyTargetKind,
    PreconditionKind,
)
from ads_bridge.schematic import SchematicSnapshot
from ads_bridge.write_boundary import (
    HostCallBoundary,
    HostCallDisposition,
    HostCallState,
    OldValueReReadDisposition,
    RecoveryRequirement,
    RecoveryState,
    RollbackDisposition,
    TransactionState,
    WriteBoundary,
    WriteStage,
    WriteStageStatus,
)

PARAMETER_WRITE_RESULT_SCHEMA: Final = "ads-bridge-parameter-write-result/1"
PARAMETER_WRITE_OPERATION: Final = "schematic.parameter.set"

_SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")
_ERROR_CODE_PATTERN: Final = re.compile(r"^[A-Z][A-Z0-9_]*$")
_MAX_ERROR_CODE_CODEPOINTS: Final = 64


class ParameterWriteErrorCode(StrEnum):
    """Stable failure codes for the bounded parameter-write orchestrator."""

    CONSTRAINT_NOT_ALLOWED = "CONSTRAINT_NOT_ALLOWED"
    RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
    RECONCILIATION_STATE_UNAVAILABLE = "RECONCILIATION_STATE_UNAVAILABLE"
    FRESH_READ_FAILED = "FRESH_READ_FAILED"
    FRESH_READ_COMPLETION_UNKNOWN = "FRESH_READ_COMPLETION_UNKNOWN"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    PREVIEW_REJECTED = "PREVIEW_REJECTED"
    POLICY_DENIED = "POLICY_DENIED"
    TRANSACTION_OPEN_FAILED = "TRANSACTION_OPEN_FAILED"
    TRANSACTION_OPEN_COMPLETION_UNKNOWN = "TRANSACTION_OPEN_COMPLETION_UNKNOWN"
    MUTATION_FAILED = "MUTATION_FAILED"
    MUTATION_COMPLETION_UNKNOWN = "MUTATION_COMPLETION_UNKNOWN"
    UPDATE_FAILED = "UPDATE_FAILED"
    UPDATE_COMPLETION_UNKNOWN = "UPDATE_COMPLETION_UNKNOWN"
    COMMIT_FAILED = "COMMIT_FAILED"
    COMMIT_COMPLETION_UNKNOWN = "COMMIT_COMPLETION_UNKNOWN"
    SAVE_FAILED = "SAVE_FAILED"
    SAVE_COMPLETION_UNKNOWN = "SAVE_COMPLETION_UNKNOWN"
    RE_READ_FAILED = "RE_READ_FAILED"
    RE_READ_COMPLETION_UNKNOWN = "RE_READ_COMPLETION_UNKNOWN"
    RE_READ_MISMATCH = "RE_READ_MISMATCH"


@dataclass(frozen=True)
class HostCallReceipt:
    """Bounded evidence returned by one authoritative host call."""

    evidence_sha256: str
    result_identity_sha256: str | None = None

    def __post_init__(self) -> None:
        """Require stable digests without retaining host objects or messages."""

        _require_sha256(self.evidence_sha256, field_name="host call evidence_sha256")
        if self.result_identity_sha256 is not None:
            _require_sha256(self.result_identity_sha256, field_name="host call result_identity_sha256")


@dataclass(frozen=True)
class SnapshotReadReceipt:
    """One fresh snapshot obtained through a named independent read path."""

    snapshot: SchematicSnapshot
    evidence_sha256: str
    result_identity_sha256: str

    def __post_init__(self) -> None:
        """Validate the snapshot and its value-free audit identities."""

        if not isinstance(self.snapshot, SchematicSnapshot):
            raise TypeError("snapshot receipt requires a SchematicSnapshot")
        _require_sha256(self.evidence_sha256, field_name="snapshot evidence_sha256")
        _require_sha256(self.result_identity_sha256, field_name="snapshot result_identity_sha256")


class ParameterWriteCallFailed(RuntimeError):
    """An invoked host call returned an authoritative failure."""

    def __init__(self, code: str, evidence_sha256: str) -> None:
        """Store only a stable adapter code and bounded returned-call evidence."""

        _require_error_code(code)
        _require_sha256(evidence_sha256, field_name="failed host call evidence_sha256")
        super().__init__(code)
        self.code = code
        self.evidence_sha256 = evidence_sha256


class ParameterWriteCompletionUnknown(RuntimeError):
    """A started host call did not return an authoritative completion."""

    def __init__(self, code: str, evidence_sha256: str | None = None) -> None:
        """Store bounded uncertainty evidence without asserting host state."""

        _require_error_code(code)
        if evidence_sha256 is not None:
            _require_sha256(evidence_sha256, field_name="uncertain host call evidence_sha256")
        super().__init__(code)
        self.code = code
        self.evidence_sha256 = evidence_sha256


class ParameterWriteAdapter(Protocol):
    """Typed host boundary required by the one-parameter write orchestrator."""

    def read_fresh_snapshot(self, target: ParameterTarget) -> SnapshotReadReceipt:
        """Read current design state immediately before validation."""

    def open_transaction(self, view: CatalogReference) -> HostCallReceipt:
        """Open the explicit host transaction boundary."""

    def mutate_parameter(
        self,
        target: ParameterTarget,
        proposed: NormalizedParameterValue,
    ) -> HostCallReceipt:
        """Invoke the only allowlisted in-memory parameter setter."""

    def apply_parameter_update(self, view: CatalogReference) -> HostCallReceipt:
        """Apply the constraint-specific typed callback and post-set validation."""

    def commit_transaction(self, view: CatalogReference) -> HostCallReceipt:
        """Invoke the transaction commit boundary without implying a save."""

    def rollback_transaction(self, view: CatalogReference) -> HostCallReceipt:
        """Invoke explicit rollback for a transaction that may still be in progress."""

    def save_design(self, view: CatalogReference) -> HostCallReceipt:
        """Invoke save and report only that the save API returned."""

    def read_back_independently(self, target: ParameterTarget) -> SnapshotReadReceipt:
        """Re-read through a path independent from the mutation callback."""


class ParameterPreviewVerifier(Protocol):
    """Recompute preview identity from a fresh server-validated change."""

    def verify(
        self,
        change: ValidatedParameterChange,
        expected_preview_fingerprint: str,
    ) -> HostCallReceipt:
        """Verify a caller token without trusting a caller-created preview object."""


class ServerOwnedParameterPreviewVerifier:
    """Recompute an M4-04 preview token from fresh server-validated data."""

    def __init__(self, service: ChangePreviewService) -> None:
        """Bind verification to one server-owned preview service."""

        if not isinstance(service, ChangePreviewService):
            raise TypeError("parameter preview verifier requires a ChangePreviewService")
        self._service = service

    def verify(
        self,
        change: ValidatedParameterChange,
        expected_preview_fingerprint: str,
    ) -> HostCallReceipt:
        """Recreate the full preview and compare only its caller-supplied digest."""

        if not isinstance(change, ValidatedParameterChange):
            raise TypeError("parameter preview verification requires a ValidatedParameterChange")
        _require_sha256(expected_preview_fingerprint, field_name="expected_preview_fingerprint")
        try:
            preview = self._service.create(change, operation=PARAMETER_WRITE_OPERATION)
        except (ChangePreviewError, TypeError, ValueError) as exc:
            raise ParameterWriteCallFailed(
                "PREVIEW_REJECTED",
                _digest("preview_rejected", type(exc).__name__),
            ) from None
        if not hmac.compare_digest(preview.preview_sha256, expected_preview_fingerprint):
            raise ParameterWriteCallFailed(
                "PREVIEW_STALE",
                _digest("preview_stale", preview.preview_sha256),
            )
        return HostCallReceipt(
            evidence_sha256=_digest("preview_verified", preview.preview_sha256),
            result_identity_sha256=preview.preview_sha256,
        )


@dataclass(frozen=True)
class ParameterWriteRequest:
    """Raw scalar proposal and CAS tokens accepted by the executor."""

    request_id: str
    constraint_name: str
    proposed: bool | int | str
    expected_current_fingerprint: str
    expected_preview_fingerprint: str

    def __post_init__(self) -> None:
        """Reject unbounded or structurally invalid request metadata."""

        if not isinstance(self.request_id, str):
            raise TypeError("parameter write request_id must be a string")
        if not isinstance(self.constraint_name, str) or not 1 <= len(self.constraint_name) <= 128:
            raise ValueError("parameter write constraint_name must be bounded")
        if type(self.proposed) not in {bool, int, str}:
            raise TypeError("parameter write proposed value must be a scalar boolean, integer, or string")
        if isinstance(self.proposed, str):
            if len(self.proposed) > 4_096 or any(
                ord(character) < 32 or ord(character) == 127 for character in self.proposed
            ):
                raise ValueError("parameter write proposed string must be bounded without control characters")
        elif type(self.proposed) is int and self.proposed.bit_length() > 12_288:
            raise ValueError("parameter write proposed integer exceeds the bounded scalar input")
        _require_sha256(self.expected_current_fingerprint, field_name="expected_current_fingerprint")
        _require_sha256(self.expected_preview_fingerprint, field_name="expected_preview_fingerprint")
        # The shared boundary owns canonical UUID validation.
        WriteBoundary(
            request_id=self.request_id,
            operation=PARAMETER_WRITE_OPERATION,
            target_fingerprint=self.expected_current_fingerprint,
        )


@dataclass(frozen=True)
class ParameterWriteResult:
    """Bounded execution result with before/after and explicit stage evidence."""

    boundary: WriteBoundary
    before: ParameterState | None
    after: ParameterState | None
    save_result_identity_sha256: str | None
    re_read_result_identity_sha256: str | None
    error_code: ParameterWriteErrorCode | None
    audit_trace_sha256: str

    def __post_init__(self) -> None:
        """Keep success and failure claims consistent with the write boundary."""

        if not isinstance(self.boundary, WriteBoundary):
            raise TypeError("parameter write result requires a WriteBoundary")
        if self.before is not None and not isinstance(self.before, ParameterState):
            raise TypeError("parameter write before state must be a ParameterState or None")
        if self.after is not None and not isinstance(self.after, ParameterState):
            raise TypeError("parameter write after state must be a ParameterState or None")
        for value, field_name in (
            (self.save_result_identity_sha256, "save_result_identity_sha256"),
            (self.re_read_result_identity_sha256, "re_read_result_identity_sha256"),
        ):
            if value is not None:
                _require_sha256(value, field_name=field_name)
        if self.error_code is not None and not isinstance(self.error_code, ParameterWriteErrorCode):
            raise TypeError("parameter write error_code must be a ParameterWriteErrorCode or None")
        _require_sha256(self.audit_trace_sha256, field_name="audit_trace_sha256")
        if self.boundary.succeeded:
            if (
                self.before is None
                or self.after is None
                or self.save_result_identity_sha256 is None
                or self.re_read_result_identity_sha256 is None
                or self.error_code is not None
            ):
                raise ValueError("successful parameter writes require complete before/after/save/re-read evidence")
        elif self.error_code is None:
            raise ValueError("non-successful parameter writes require a stable error_code")

    @property
    def automatic_retry_allowed(self) -> bool:
        """Return false: this executor never turns a write result into an automatic retry."""

        return False

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable public result without raw host diagnostics."""

        return {
            "schema": PARAMETER_WRITE_RESULT_SCHEMA,
            "operation": self.boundary.operation,
            "outcome": self.boundary.outcome.value,
            "succeeded": self.boundary.succeeded,
            "automatic_retry_allowed": self.automatic_retry_allowed,
            "error_code": None if self.error_code is None else self.error_code.value,
            "before": None if self.before is None else self.before.to_dict(),
            "after": None if self.after is None else self.after.to_dict(),
            "save_result_identity_sha256": self.save_result_identity_sha256,
            "re_read_result_identity_sha256": self.re_read_result_identity_sha256,
            "audit_trace_sha256": self.audit_trace_sha256,
            "write_boundary": self.boundary.to_dict(),
        }


@runtime_checkable
class ParameterWriteReconciliationStore(Protocol):
    """Server-owned write-ahead reconciliation state."""

    def blocked_by(self, target: ParameterTarget) -> str | None:
        """Return the unresolved request for an exact target, if any."""

    def reserve(self, target: ParameterTarget, request_id: str, request_sha256: str) -> str | None:
        """Durably reserve a target before host state can change.

        Return the existing blocking request identity without replacing it, or
        ``None`` after the new reservation is durable.
        """

    def finalize_no_change(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        """Clear the exact reservation after authoritative no-change evidence."""

    def finalize_succeeded(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        """Clear the exact reservation after save and independent re-read success."""


class InMemoryParameterWriteReconciliationGate:
    """Non-persistent reconciliation latch for isolated offline tests only."""

    def __init__(self) -> None:
        """Create an empty gate; clearing is intentionally outside M4-05."""

        self._blocked_targets: dict[ParameterTarget, tuple[str, str]] = {}

    def blocked_by(self, target: ParameterTarget) -> str | None:
        """Return the request that first made this exact target uncertain."""

        if not isinstance(target, ParameterTarget):
            raise TypeError("reconciliation target must be a ParameterTarget")
        blocked = self._blocked_targets.get(target)
        return None if blocked is None else blocked[0]

    def reserve(self, target: ParameterTarget, request_id: str, request_sha256: str) -> str | None:
        """Reserve an exact target, returning an existing blocker without replacement."""

        if not isinstance(target, ParameterTarget):
            raise TypeError("reconciliation target must be a ParameterTarget")
        if not isinstance(request_id, str):
            raise TypeError("uncertain request_id must be a string")
        _require_sha256(request_sha256, field_name="reconciliation request_sha256")
        existing = self._blocked_targets.get(target)
        if existing is not None:
            return existing[0]
        self._blocked_targets[target] = (request_id, request_sha256)
        return None

    def finalize_no_change(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        """Clear only the matching write-ahead reservation."""

        self._finalize(target, request_id, request_sha256)

    def finalize_succeeded(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        """Clear only the matching write-ahead reservation."""

        self._finalize(target, request_id, request_sha256)

    def _finalize(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        if not isinstance(target, ParameterTarget):
            raise TypeError("reconciliation target must be a ParameterTarget")
        if not isinstance(request_id, str):
            raise TypeError("reconciliation request_id must be a string")
        _require_sha256(request_sha256, field_name="reconciliation request_sha256")
        if self._blocked_targets.get(target) != (request_id, request_sha256):
            raise ValueError("the reconciliation reservation does not match")
        del self._blocked_targets[target]


# Compatibility name retained for the current mainline public API. This remains
# explicitly non-persistent and is only suitable for offline tests or a caller
# whose containing reconciliation state has a stronger lifetime contract.
ParameterWriteReconciliationGate = InMemoryParameterWriteReconciliationGate


@dataclass(frozen=True)
class _CallFault:
    completion_unknown: bool
    evidence_sha256: str | None


_ReceiptT = TypeVar("_ReceiptT")


class ParameterWriteExecutor:
    """Execute exactly one server-selected parameter operation without retries."""

    def __init__(
        self,
        registry: ParameterConstraintRegistry,
        constraint_name: str,
        adapter: ParameterWriteAdapter,
        preview_verifier: ServerOwnedParameterPreviewVerifier,
        reconciliation_store: ParameterWriteReconciliationStore,
        *,
        policy: DesignPolicyHook = DEFAULT_DESIGN_POLICY,
    ) -> None:
        """Bind one constraint, typed adapter, and externally owned reconciliation state."""

        if not isinstance(registry, ParameterConstraintRegistry):
            raise TypeError("parameter write executor requires a server-owned constraint registry")
        if not isinstance(constraint_name, str):
            raise TypeError("parameter write constraint_name must be a string")
        try:
            constraint = registry[constraint_name]
        except KeyError:
            raise ValueError("the executor constraint is not in the server-owned registry") from None
        if not isinstance(policy, DesignPolicyHook):
            raise TypeError("parameter write executor policy must be a DesignPolicyHook")
        if not isinstance(preview_verifier, ServerOwnedParameterPreviewVerifier):
            raise TypeError("parameter write executor requires a server-owned preview verifier")
        if not isinstance(reconciliation_store, ParameterWriteReconciliationStore):
            raise TypeError("parameter write executor requires a reconciliation store")
        self._validator = ParameterValidator(registry)
        self._constraint_name = constraint_name
        self._target = constraint.target
        self._adapter = adapter
        self._preview_verifier = preview_verifier
        self._policy = policy
        self._reconciliation_store = reconciliation_store

    def execute(self, request: ParameterWriteRequest) -> ParameterWriteResult:
        """Run fresh validation, mutation, update, commit, save, and independent re-read once."""

        if not isinstance(request, ParameterWriteRequest):
            raise TypeError("parameter write execution requires a ParameterWriteRequest")
        boundary = WriteBoundary(
            request_id=request.request_id,
            operation=PARAMETER_WRITE_OPERATION,
            target_fingerprint=request.expected_current_fingerprint,
        )
        request_sha256 = _request_sha256(request)
        if request.constraint_name != self._constraint_name:
            boundary = _record_pre_mutation_failure(
                boundary,
                WriteStage.VALIDATED,
                ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED,
                "constraint_not_allowed",
            )
            return _result(boundary, None, None, None, None, ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED)
        try:
            blocked_by = self._reconciliation_store.blocked_by(self._target)
            if blocked_by is not None and not isinstance(blocked_by, str):
                raise TypeError("reconciliation blocker identity must be a string")
        except Exception as exc:
            boundary = _record_pre_mutation_failure(
                boundary,
                WriteStage.VALIDATED,
                ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE,
                f"reconciliation_state_unavailable_{type(exc).__name__}",
            )
            return _result(
                boundary,
                None,
                None,
                None,
                None,
                ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE,
            )
        if blocked_by is not None:
            boundary = _record_pre_mutation_failure(
                boundary,
                WriteStage.VALIDATED,
                ParameterWriteErrorCode.RECONCILIATION_REQUIRED,
                "reconciliation_required",
            )
            return _result(boundary, None, None, None, None, ParameterWriteErrorCode.RECONCILIATION_REQUIRED)

        fresh = self._invoke(lambda: self._adapter.read_fresh_snapshot(self._target), SnapshotReadReceipt)
        if isinstance(fresh, _CallFault):
            code = (
                ParameterWriteErrorCode.FRESH_READ_COMPLETION_UNKNOWN
                if fresh.completion_unknown
                else ParameterWriteErrorCode.FRESH_READ_FAILED
            )
            boundary = self._record_fault(boundary, WriteStage.VALIDATED, code, fresh, side_effect_possible=False)
            return _result(boundary, None, None, None, None, code)

        try:
            change = self._validator.validate_change(
                fresh.snapshot,
                self._constraint_name,
                request.proposed,
                expected_current_fingerprint=request.expected_current_fingerprint,
            )
        except ParameterValidationError as exc:
            boundary = boundary.record(
                WriteStage.VALIDATED,
                WriteStageStatus.FAILED,
                call_boundary=HostCallBoundary.RETURNED,
                error_code=ParameterWriteErrorCode.VALIDATION_FAILED.value,
                evidence_sha256=_digest("validation_failed", fresh.evidence_sha256, exc.code.value),
            )
            return _result(boundary, None, None, None, None, ParameterWriteErrorCode.VALIDATION_FAILED)
        boundary = boundary.record(
            WriteStage.VALIDATED,
            WriteStageStatus.COMPLETED,
            call_boundary=HostCallBoundary.RETURNED,
            evidence_sha256=_digest("validated", fresh.evidence_sha256, change.state.fingerprint),
        )

        preview = self._invoke(
            lambda: self._preview_verifier.verify(change, request.expected_preview_fingerprint),
            HostCallReceipt,
        )
        if isinstance(preview, _CallFault):
            boundary = self._record_fault(
                boundary,
                WriteStage.PREPARED,
                ParameterWriteErrorCode.PREVIEW_REJECTED,
                preview,
                side_effect_possible=False,
            )
            return _result(boundary, change.state, None, None, None, ParameterWriteErrorCode.PREVIEW_REJECTED)

        decision = self._policy.evaluate(PARAMETER_WRITE_OPERATION, _policy_evidence())
        if not decision.allowed:
            boundary = boundary.record(
                WriteStage.PREPARED,
                WriteStageStatus.FAILED,
                error_code=ParameterWriteErrorCode.POLICY_DENIED.value,
                evidence_sha256=_digest("policy_denied", preview.evidence_sha256, decision.to_dict()),
            )
            return _result(boundary, change.state, None, None, None, ParameterWriteErrorCode.POLICY_DENIED)
        try:
            existing_reservation = self._reconciliation_store.reserve(
                self._target,
                request.request_id,
                request_sha256,
            )
        except Exception as exc:
            boundary = boundary.record(
                WriteStage.PREPARED,
                WriteStageStatus.FAILED,
                error_code=ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE.value,
                evidence_sha256=_digest("reconciliation_reserve_failed", type(exc).__name__),
            )
            return _result(
                boundary,
                change.state,
                None,
                None,
                None,
                ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE,
            )
        if existing_reservation is not None:
            boundary = boundary.record(
                WriteStage.PREPARED,
                WriteStageStatus.FAILED,
                error_code=ParameterWriteErrorCode.RECONCILIATION_REQUIRED.value,
                evidence_sha256=_digest("reconciliation_reservation_conflict", boundary.request_id),
            )
            return _result(boundary, change.state, None, None, None, ParameterWriteErrorCode.RECONCILIATION_REQUIRED)
        boundary = boundary.record(
            WriteStage.PREPARED,
            WriteStageStatus.COMPLETED,
            evidence_sha256=_digest("prepared_reserved", preview.evidence_sha256, decision.to_dict()),
        )

        opened = self._invoke(lambda: self._adapter.open_transaction(self._target.view), HostCallReceipt)
        if isinstance(opened, _CallFault):
            code = (
                ParameterWriteErrorCode.TRANSACTION_OPEN_COMPLETION_UNKNOWN
                if opened.completion_unknown
                else ParameterWriteErrorCode.TRANSACTION_OPEN_FAILED
            )
            boundary = replace(boundary, transaction=TransactionState(open_call=_host_call_state(opened)))
            if not opened.completion_unknown:
                try:
                    self._finalize_no_change(request, request_sha256)
                except Exception:
                    code = ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE
            return _result(boundary, change.state, None, None, None, code)
        boundary = replace(
            boundary,
            transaction=TransactionState(
                open_call=HostCallState(HostCallDisposition.RETURNED_SUCCEEDED, opened.evidence_sha256)
            ),
        )

        mutated = self._invoke(
            lambda: self._adapter.mutate_parameter(self._target, change.proposed),
            HostCallReceipt,
        )
        if isinstance(mutated, _CallFault):
            code = (
                ParameterWriteErrorCode.MUTATION_COMPLETION_UNKNOWN
                if mutated.completion_unknown
                else ParameterWriteErrorCode.MUTATION_FAILED
            )
            boundary = self._record_fault(
                boundary, WriteStage.MEMORY_MODIFIED, code, mutated, side_effect_possible=True
            )
            if not mutated.completion_unknown:
                boundary, restored, finalize_failed = self._rollback_and_verify_old_value(
                    boundary,
                    change,
                    request,
                    request_sha256,
                )
                if finalize_failed:
                    code = ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE
                return _result(boundary, change.state, restored, None, None, code)
            return _result(boundary, change.state, None, None, None, code)
        boundary = boundary.record(
            WriteStage.MEMORY_MODIFIED,
            WriteStageStatus.COMPLETED,
            call_boundary=HostCallBoundary.RETURNED,
            evidence_sha256=mutated.evidence_sha256,
        )

        updated = self._invoke(lambda: self._adapter.apply_parameter_update(self._target.view), HostCallReceipt)
        if isinstance(updated, _CallFault):
            code = (
                ParameterWriteErrorCode.UPDATE_COMPLETION_UNKNOWN
                if updated.completion_unknown
                else ParameterWriteErrorCode.UPDATE_FAILED
            )
            boundary = self._record_fault(boundary, WriteStage.UPDATED, code, updated, side_effect_possible=True)
            if not updated.completion_unknown:
                boundary, restored, finalize_failed = self._rollback_and_verify_old_value(
                    boundary,
                    change,
                    request,
                    request_sha256,
                )
                if finalize_failed:
                    code = ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE
                return _result(boundary, change.state, restored, None, None, code)
            return _result(boundary, change.state, None, None, None, code)
        boundary = boundary.record(
            WriteStage.UPDATED,
            WriteStageStatus.COMPLETED,
            call_boundary=HostCallBoundary.RETURNED,
            evidence_sha256=updated.evidence_sha256,
        )

        committed = self._invoke(lambda: self._adapter.commit_transaction(self._target.view), HostCallReceipt)
        if isinstance(committed, _CallFault):
            code = (
                ParameterWriteErrorCode.COMMIT_COMPLETION_UNKNOWN
                if committed.completion_unknown
                else ParameterWriteErrorCode.COMMIT_FAILED
            )
            boundary = replace(
                boundary,
                transaction=TransactionState(
                    open_call=boundary.transaction.open_call,
                    commit_call=_host_call_state(committed),
                ),
            )
            if not committed.completion_unknown:
                boundary, restored, finalize_failed = self._rollback_and_verify_old_value(
                    boundary,
                    change,
                    request,
                    request_sha256,
                )
                if finalize_failed:
                    code = ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE
                return _result(boundary, change.state, restored, None, None, code)
            return _result(boundary, change.state, None, None, None, code)
        boundary = replace(
            boundary,
            transaction=TransactionState(
                open_call=boundary.transaction.open_call,
                commit_call=HostCallState(HostCallDisposition.RETURNED_SUCCEEDED, committed.evidence_sha256),
            ),
        )

        saved = self._invoke(lambda: self._adapter.save_design(self._target.view), HostCallReceipt)
        if isinstance(saved, _CallFault):
            code = (
                ParameterWriteErrorCode.SAVE_COMPLETION_UNKNOWN
                if saved.completion_unknown
                else ParameterWriteErrorCode.SAVE_FAILED
            )
            boundary = self._record_fault(boundary, WriteStage.SAVE_RETURNED, code, saved, side_effect_possible=True)
            return _result(boundary, change.state, None, None, None, code)
        if saved.result_identity_sha256 is None:
            boundary = boundary.record(
                WriteStage.SAVE_RETURNED,
                WriteStageStatus.PARTIAL,
                call_boundary=HostCallBoundary.RETURNED,
                error_code=ParameterWriteErrorCode.SAVE_FAILED.value,
                evidence_sha256=saved.evidence_sha256,
                recovery_requirements=(RecoveryRequirement.REOPEN_AND_RE_READ,),
            )
            return _result(
                boundary,
                change.state,
                None,
                None,
                None,
                ParameterWriteErrorCode.SAVE_FAILED,
            )
        boundary = boundary.record(
            WriteStage.SAVE_RETURNED,
            WriteStageStatus.COMPLETED,
            call_boundary=HostCallBoundary.RETURNED,
            evidence_sha256=saved.evidence_sha256,
        )

        re_read = self._invoke(
            lambda: self._adapter.read_back_independently(self._target),
            SnapshotReadReceipt,
        )
        if isinstance(re_read, _CallFault):
            code = (
                ParameterWriteErrorCode.RE_READ_COMPLETION_UNKNOWN
                if re_read.completion_unknown
                else ParameterWriteErrorCode.RE_READ_FAILED
            )
            boundary = self._record_fault(
                boundary, WriteStage.RE_READ_VERIFIED, code, re_read, side_effect_possible=True
            )
            return _result(
                boundary,
                change.state,
                None,
                saved.result_identity_sha256,
                None,
                code,
            )
        try:
            after = self._validator.inspect(re_read.snapshot, self._constraint_name)
        except ParameterValidationError:
            boundary = boundary.record(
                WriteStage.RE_READ_VERIFIED,
                WriteStageStatus.PARTIAL,
                call_boundary=HostCallBoundary.RETURNED,
                error_code=ParameterWriteErrorCode.RE_READ_FAILED.value,
                evidence_sha256=re_read.evidence_sha256,
                recovery_requirements=(RecoveryRequirement.REOPEN_AND_RE_READ,),
            )
            return _result(
                boundary,
                change.state,
                None,
                saved.result_identity_sha256,
                re_read.result_identity_sha256,
                ParameterWriteErrorCode.RE_READ_FAILED,
            )
        if after.current != change.proposed:
            boundary = boundary.record(
                WriteStage.RE_READ_VERIFIED,
                WriteStageStatus.PARTIAL,
                call_boundary=HostCallBoundary.RETURNED,
                error_code=ParameterWriteErrorCode.RE_READ_MISMATCH.value,
                evidence_sha256=_digest("re_read_mismatch", re_read.evidence_sha256, after.fingerprint),
                recovery_requirements=(RecoveryRequirement.REOPEN_AND_RE_READ,),
            )
            return _result(
                boundary,
                change.state,
                after,
                saved.result_identity_sha256,
                re_read.result_identity_sha256,
                ParameterWriteErrorCode.RE_READ_MISMATCH,
            )
        try:
            self._finalize_succeeded(request, request_sha256)
        except Exception as exc:
            boundary = boundary.record(
                WriteStage.RE_READ_VERIFIED,
                WriteStageStatus.PARTIAL,
                call_boundary=HostCallBoundary.RETURNED,
                error_code=ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE.value,
                evidence_sha256=_digest(
                    "re_read_verified_finalize_failed",
                    re_read.evidence_sha256,
                    after.fingerprint,
                    type(exc).__name__,
                ),
                recovery_requirements=(RecoveryRequirement.MANUAL_INTERVENTION,),
            )
            return _result(
                boundary,
                change.state,
                after,
                saved.result_identity_sha256,
                re_read.result_identity_sha256,
                ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE,
            )
        boundary = boundary.record(
            WriteStage.RE_READ_VERIFIED,
            WriteStageStatus.COMPLETED,
            call_boundary=HostCallBoundary.RETURNED,
            evidence_sha256=_digest("re_read_verified", re_read.evidence_sha256, after.fingerprint),
        )
        return _result(
            boundary,
            change.state,
            after,
            saved.result_identity_sha256,
            re_read.result_identity_sha256,
            None,
        )

    def _finalize_no_change(self, request: ParameterWriteRequest, request_sha256: str) -> None:
        self._reconciliation_store.finalize_no_change(self._target, request.request_id, request_sha256)

    def _finalize_succeeded(self, request: ParameterWriteRequest, request_sha256: str) -> None:
        self._reconciliation_store.finalize_succeeded(self._target, request.request_id, request_sha256)

    def _rollback_and_verify_old_value(
        self,
        boundary: WriteBoundary,
        change: ValidatedParameterChange,
        request: ParameterWriteRequest,
        request_sha256: str,
    ) -> tuple[WriteBoundary, ParameterState | None, bool]:
        rollback = self._invoke(
            lambda: self._adapter.rollback_transaction(self._target.view),
            HostCallReceipt,
        )
        if isinstance(rollback, _CallFault):
            rollback_disposition = (
                RollbackDisposition.COMPLETION_UNKNOWN
                if rollback.completion_unknown
                else RollbackDisposition.RETURNED_FAILED
            )
            return (
                boundary.record_recovery(
                    RecoveryState(
                        rollback=rollback_disposition,
                        rollback_evidence_sha256=rollback.evidence_sha256,
                    )
                ),
                None,
                False,
            )
        recovery = RecoveryState(
            rollback=RollbackDisposition.RETURNED_SUCCEEDED,
            rollback_evidence_sha256=rollback.evidence_sha256,
        )
        re_read = self._invoke(
            lambda: self._adapter.read_back_independently(self._target),
            SnapshotReadReceipt,
        )
        if isinstance(re_read, _CallFault):
            old_value_disposition = (
                OldValueReReadDisposition.COMPLETION_UNKNOWN
                if re_read.completion_unknown
                else OldValueReReadDisposition.FAILED
            )
            return (
                boundary.record_recovery(
                    replace(
                        recovery,
                        old_value_re_read=old_value_disposition,
                        old_value_evidence_sha256=re_read.evidence_sha256,
                    )
                ),
                None,
                False,
            )
        try:
            restored = self._validator.inspect(re_read.snapshot, self._constraint_name)
        except ParameterValidationError:
            return (
                boundary.record_recovery(
                    replace(
                        recovery,
                        old_value_re_read=OldValueReReadDisposition.FAILED,
                        old_value_evidence_sha256=re_read.evidence_sha256,
                    )
                ),
                None,
                False,
            )
        if restored.fingerprint != change.state.fingerprint:
            return (
                boundary.record_recovery(
                    replace(
                        recovery,
                        old_value_re_read=OldValueReReadDisposition.MISMATCH,
                        old_value_evidence_sha256=_digest(
                            "rollback_old_value_mismatch",
                            re_read.evidence_sha256,
                            restored.fingerprint,
                        ),
                    )
                ),
                restored,
                False,
            )
        verified = boundary.record_recovery(
            replace(
                recovery,
                old_value_re_read=OldValueReReadDisposition.VERIFIED,
                old_value_evidence_sha256=_digest(
                    "rollback_old_value_verified",
                    re_read.evidence_sha256,
                    restored.fingerprint,
                ),
            )
        )
        try:
            self._finalize_no_change(request, request_sha256)
        except Exception:
            return verified, restored, True
        return verified, restored, False

    @staticmethod
    def _invoke(callback: Callable[[], _ReceiptT], expected_type: type[_ReceiptT]) -> _ReceiptT | _CallFault:
        try:
            result = callback()
        except ParameterWriteCompletionUnknown as exc:
            return _CallFault(True, exc.evidence_sha256)
        except ParameterWriteCallFailed as exc:
            return _CallFault(False, exc.evidence_sha256)
        except Exception as exc:
            return _CallFault(True, _digest("unexpected_adapter_exception", type(exc).__name__))
        if not isinstance(result, expected_type):
            return _CallFault(True, _digest("invalid_adapter_return", expected_type.__name__))
        return result

    @staticmethod
    def _record_fault(
        boundary: WriteBoundary,
        stage: WriteStage,
        code: ParameterWriteErrorCode,
        fault: _CallFault,
        *,
        side_effect_possible: bool,
    ) -> WriteBoundary:
        status = (
            WriteStageStatus.COMPLETION_UNKNOWN
            if fault.completion_unknown
            else WriteStageStatus.PARTIAL
            if side_effect_possible
            else WriteStageStatus.FAILED
        )
        recovery: tuple[RecoveryRequirement, ...] = ()
        if fault.completion_unknown:
            recovery = (RecoveryRequirement.VERIFY_HOST_STATE,)
        elif side_effect_possible:
            recovery = (RecoveryRequirement.REOPEN_AND_RE_READ,)
        return boundary.record(
            stage,
            status,
            call_boundary=(
                HostCallBoundary.STARTED_NOT_RETURNED if fault.completion_unknown else HostCallBoundary.RETURNED
            ),
            error_code=code.value,
            evidence_sha256=fault.evidence_sha256,
            recovery_requirements=recovery,
        )


def _record_pre_mutation_failure(
    boundary: WriteBoundary,
    stage: WriteStage,
    code: ParameterWriteErrorCode,
    evidence_label: str,
) -> WriteBoundary:
    return boundary.record(
        stage,
        WriteStageStatus.FAILED,
        error_code=code.value,
        evidence_sha256=_digest(evidence_label, boundary.request_id),
    )


def _host_call_state(fault: _CallFault) -> HostCallState:
    if fault.completion_unknown:
        return HostCallState(HostCallDisposition.COMPLETION_UNKNOWN, fault.evidence_sha256)
    if fault.evidence_sha256 is None:
        raise ValueError("returned host failures require evidence")
    return HostCallState(HostCallDisposition.RETURNED_FAILED, fault.evidence_sha256)


def _policy_evidence() -> PolicyEvidence:
    return PolicyEvidence(
        risk_class=DesignRiskClass.MODIFY,
        target_kind=PolicyTargetKind.PARAMETER,
        satisfied_preconditions=frozenset(
            {
                PreconditionKind.EXACT_TARGET,
                PreconditionKind.TARGET_EXISTS,
                PreconditionKind.CURRENT_FINGERPRINT,
                PreconditionKind.VALIDATED_VALUE,
            }
        ),
        preview_verified=True,
        save_boundary_verified=True,
        confirmation_verified=False,
        audit_fields=frozenset(
            {
                PolicyAuditField.REQUEST_ID,
                PolicyAuditField.OPERATION,
                PolicyAuditField.RISK_CLASS,
                PolicyAuditField.TARGET,
                PolicyAuditField.PRECONDITIONS,
                PolicyAuditField.PREVIEW,
                PolicyAuditField.SAVE_BOUNDARY,
                PolicyAuditField.OUTCOME,
            }
        ),
    )


def _result(
    boundary: WriteBoundary,
    before: ParameterState | None,
    after: ParameterState | None,
    save_result_identity_sha256: str | None,
    re_read_result_identity_sha256: str | None,
    error_code: ParameterWriteErrorCode | None,
) -> ParameterWriteResult:
    audit_trace_sha256 = _digest(
        "parameter_write_result",
        boundary.to_dict(),
        None if before is None else before.to_dict(),
        None if after is None else after.to_dict(),
        save_result_identity_sha256,
        re_read_result_identity_sha256,
        None if error_code is None else error_code.value,
    )
    return ParameterWriteResult(
        boundary=boundary,
        before=before,
        after=after,
        save_result_identity_sha256=save_result_identity_sha256,
        re_read_result_identity_sha256=re_read_result_identity_sha256,
        error_code=error_code,
        audit_trace_sha256=audit_trace_sha256,
    )


def _digest(*values: object) -> str:
    encoded = json.dumps(values, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _request_sha256(request: ParameterWriteRequest) -> str:
    return _digest(
        "parameter_write_request",
        request.request_id,
        request.constraint_name,
        request.proposed,
        request.expected_current_fingerprint,
        request.expected_preview_fingerprint,
    )


def _require_sha256(value: object, *, field_name: str) -> None:
    if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
        raise ValueError(f"{field_name} must be a lowercase SHA-256")


def _require_error_code(value: object) -> None:
    if (
        not isinstance(value, str)
        or len(value) > _MAX_ERROR_CODE_CODEPOINTS
        or _ERROR_CODE_PATTERN.fullmatch(value) is None
    ):
        raise ValueError("host error code must be a bounded uppercase identifier")


__all__ = [
    "PARAMETER_WRITE_OPERATION",
    "PARAMETER_WRITE_RESULT_SCHEMA",
    "HostCallReceipt",
    "ParameterPreviewVerifier",
    "ServerOwnedParameterPreviewVerifier",
    "ParameterWriteAdapter",
    "ParameterWriteCallFailed",
    "ParameterWriteCompletionUnknown",
    "ParameterWriteErrorCode",
    "ParameterWriteExecutor",
    "InMemoryParameterWriteReconciliationGate",
    "ParameterWriteReconciliationGate",
    "ParameterWriteReconciliationStore",
    "ParameterWriteRequest",
    "ParameterWriteResult",
    "SnapshotReadReceipt",
]
