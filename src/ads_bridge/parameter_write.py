"""Write one allowlisted ADS parameter: read, set, save, and re-read."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol, TypeVar

from ads_bridge._json import JSONValue
from ads_bridge.catalog import CatalogReference
from ads_bridge.parameter_validation import (
    NormalizedParameterValue,
    ParameterConstraintRegistry,
    ParameterState,
    ParameterTarget,
    ParameterValidationError,
    ParameterValidator,
    ValidatedParameterChange,
)
from ads_bridge.schematic import SchematicSnapshot

PARAMETER_WRITE_RESULT_SCHEMA: Final = "ads-bridge-parameter-write-result/1"
PARAMETER_WRITE_OPERATION: Final = "schematic.parameter.set"

_ERROR_CODE_PATTERN: Final = re.compile(r"^[A-Z][A-Z0-9_]*$")
_MAX_ERROR_CODE_CODEPOINTS: Final = 64


class ParameterWriteErrorCode(StrEnum):
    """Stable failure codes for one parameter write."""

    CONSTRAINT_NOT_ALLOWED = "CONSTRAINT_NOT_ALLOWED"
    FRESH_READ_FAILED = "FRESH_READ_FAILED"
    FRESH_READ_COMPLETION_UNKNOWN = "FRESH_READ_COMPLETION_UNKNOWN"
    VALIDATION_FAILED = "VALIDATION_FAILED"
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


class WriteOutcome(StrEnum):
    """Whether the write succeeded, failed before mutation, or left partial state."""

    SUCCEEDED = "succeeded"
    FAILED_NO_CHANGE = "failed_no_change"
    FAILED_PARTIAL = "failed_partial"
    COMPLETION_UNKNOWN = "completion_unknown"


class ParameterWriteCallFailed(RuntimeError):
    """An invoked host call returned an authoritative failure."""

    def __init__(self, code: str) -> None:
        """Store only a stable adapter code."""

        _require_error_code(code)
        super().__init__(code)
        self.code = code


class ParameterWriteCompletionUnknown(RuntimeError):
    """A started host call did not return an authoritative completion."""

    def __init__(self, code: str) -> None:
        """Store only a stable adapter code for an unfinished host call."""

        _require_error_code(code)
        super().__init__(code)
        self.code = code


class ParameterWriteAdapter(Protocol):
    """Host calls required to change one parameter and persist it."""

    def read_fresh_snapshot(self, target: ParameterTarget) -> SchematicSnapshot:
        """Read current design state immediately before validation."""

    def open_transaction(self, view: CatalogReference) -> None:
        """Open the host transaction boundary."""

    def mutate_parameter(self, target: ParameterTarget, proposed: NormalizedParameterValue) -> None:
        """Set the allowlisted in-memory parameter."""

    def apply_parameter_update(self, view: CatalogReference) -> None:
        """Apply the typed callback and post-set validation."""

    def commit_transaction(self, view: CatalogReference) -> None:
        """Commit the transaction without implying a save."""

    def rollback_transaction(self, view: CatalogReference) -> None:
        """Roll back a transaction that may still be in progress."""

    def save_design(self, view: CatalogReference) -> None:
        """Save the design."""

    def read_back_independently(self, target: ParameterTarget) -> SchematicSnapshot:
        """Re-read through a path independent from the mutation callback."""


@dataclass(frozen=True)
class ParameterWriteRequest:
    """One proposed scalar write for a server-owned constraint."""

    request_id: str
    constraint_name: str
    proposed: bool | int | str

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


@dataclass(frozen=True)
class ParameterWriteResult:
    """Write outcome with before/after values and no digest fields."""

    outcome: WriteOutcome
    before: ParameterState | None
    after: ParameterState | None
    error_code: ParameterWriteErrorCode | None

    def __post_init__(self) -> None:
        """Keep success and failure claims consistent."""

        if not isinstance(self.outcome, WriteOutcome):
            raise TypeError("parameter write outcome must be a WriteOutcome")
        if self.before is not None and not isinstance(self.before, ParameterState):
            raise TypeError("parameter write before state must be a ParameterState or None")
        if self.after is not None and not isinstance(self.after, ParameterState):
            raise TypeError("parameter write after state must be a ParameterState or None")
        if self.error_code is not None and not isinstance(self.error_code, ParameterWriteErrorCode):
            raise TypeError("parameter write error_code must be a ParameterWriteErrorCode or None")
        if self.succeeded:
            if self.before is None or self.after is None or self.error_code is not None:
                raise ValueError("successful parameter writes require before/after values")
        elif self.error_code is None:
            raise ValueError("non-successful parameter writes require a stable error_code")

    @property
    def succeeded(self) -> bool:
        """Return whether the write saved and re-read the proposed value."""

        return self.outcome is WriteOutcome.SUCCEEDED

    @property
    def automatic_retry_allowed(self) -> bool:
        """Return false: this executor never retries a write automatically."""

        return False

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the public result without host diagnostics or digests."""

        return {
            "schema": PARAMETER_WRITE_RESULT_SCHEMA,
            "operation": PARAMETER_WRITE_OPERATION,
            "outcome": self.outcome.value,
            "succeeded": self.succeeded,
            "automatic_retry_allowed": self.automatic_retry_allowed,
            "error_code": None if self.error_code is None else self.error_code.value,
            "before": None if self.before is None else self.before.to_dict(),
            "after": None if self.after is None else self.after.to_dict(),
        }


_ReceiptT = TypeVar("_ReceiptT")


@dataclass(frozen=True)
class _CallFault:
    completion_unknown: bool


class ParameterWriteExecutor:
    """Execute one parameter write: read, mutate, save, and re-read."""

    def __init__(
        self,
        registry: ParameterConstraintRegistry,
        constraint_name: str,
        adapter: ParameterWriteAdapter,
    ) -> None:
        """Bind one allowlisted constraint and host adapter."""

        if not isinstance(registry, ParameterConstraintRegistry):
            raise TypeError("parameter write executor requires a server-owned constraint registry")
        if not isinstance(constraint_name, str):
            raise TypeError("parameter write constraint_name must be a string")
        try:
            constraint = registry[constraint_name]
        except KeyError:
            raise ValueError("the executor constraint is not in the server-owned registry") from None
        required_adapter_methods = (
            "read_fresh_snapshot",
            "open_transaction",
            "mutate_parameter",
            "apply_parameter_update",
            "commit_transaction",
            "rollback_transaction",
            "save_design",
            "read_back_independently",
        )
        if any(not callable(getattr(adapter, name, None)) for name in required_adapter_methods):
            raise TypeError("parameter write adapter does not implement the host boundary")
        self._validator = ParameterValidator(registry)
        self._constraint_name = constraint_name
        self._target = constraint.target
        self._adapter = adapter

    def execute(self, request: ParameterWriteRequest) -> ParameterWriteResult:
        """Read, validate, write, save, and independently re-read once."""

        if not isinstance(request, ParameterWriteRequest):
            raise TypeError("parameter write execution requires a ParameterWriteRequest")
        if request.constraint_name != self._constraint_name:
            return _failed(WriteOutcome.FAILED_NO_CHANGE, ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED)

        snapshot = self._invoke(lambda: self._adapter.read_fresh_snapshot(self._target), SchematicSnapshot)
        if isinstance(snapshot, _CallFault):
            return _failed(
                WriteOutcome.COMPLETION_UNKNOWN if snapshot.completion_unknown else WriteOutcome.FAILED_NO_CHANGE,
                (
                    ParameterWriteErrorCode.FRESH_READ_COMPLETION_UNKNOWN
                    if snapshot.completion_unknown
                    else ParameterWriteErrorCode.FRESH_READ_FAILED
                ),
            )

        try:
            change = self._validator.validate_change(snapshot, self._constraint_name, request.proposed)
        except ParameterValidationError:
            return _failed(WriteOutcome.FAILED_NO_CHANGE, ParameterWriteErrorCode.VALIDATION_FAILED, change=None)

        opened = self._invoke(lambda: self._adapter.open_transaction(self._target.view), type(None))
        if isinstance(opened, _CallFault):
            return _failed(
                WriteOutcome.COMPLETION_UNKNOWN if opened.completion_unknown else WriteOutcome.FAILED_NO_CHANGE,
                (
                    ParameterWriteErrorCode.TRANSACTION_OPEN_COMPLETION_UNKNOWN
                    if opened.completion_unknown
                    else ParameterWriteErrorCode.TRANSACTION_OPEN_FAILED
                ),
                before=change.state,
            )

        mutated = self._invoke(
            lambda: self._adapter.mutate_parameter(self._target, change.proposed),
            type(None),
        )
        if isinstance(mutated, _CallFault):
            return self._fail_after_mutation(change, mutated, mutation=True)

        updated = self._invoke(lambda: self._adapter.apply_parameter_update(self._target.view), type(None))
        if isinstance(updated, _CallFault):
            return self._fail_after_mutation(change, updated, mutation=False)

        committed = self._invoke(lambda: self._adapter.commit_transaction(self._target.view), type(None))
        if isinstance(committed, _CallFault):
            code = (
                ParameterWriteErrorCode.COMMIT_COMPLETION_UNKNOWN
                if committed.completion_unknown
                else ParameterWriteErrorCode.COMMIT_FAILED
            )
            outcome = WriteOutcome.COMPLETION_UNKNOWN if committed.completion_unknown else WriteOutcome.FAILED_PARTIAL
            if not committed.completion_unknown:
                restored = self._rollback(change)
                return _failed(outcome, code, before=change.state, after=restored)
            return _failed(outcome, code, before=change.state)

        saved = self._invoke(lambda: self._adapter.save_design(self._target.view), type(None))
        if isinstance(saved, _CallFault):
            return _failed(
                WriteOutcome.COMPLETION_UNKNOWN if saved.completion_unknown else WriteOutcome.FAILED_PARTIAL,
                (
                    ParameterWriteErrorCode.SAVE_COMPLETION_UNKNOWN
                    if saved.completion_unknown
                    else ParameterWriteErrorCode.SAVE_FAILED
                ),
                before=change.state,
            )

        re_read = self._invoke(lambda: self._adapter.read_back_independently(self._target), SchematicSnapshot)
        if isinstance(re_read, _CallFault):
            return _failed(
                WriteOutcome.COMPLETION_UNKNOWN if re_read.completion_unknown else WriteOutcome.FAILED_PARTIAL,
                (
                    ParameterWriteErrorCode.RE_READ_COMPLETION_UNKNOWN
                    if re_read.completion_unknown
                    else ParameterWriteErrorCode.RE_READ_FAILED
                ),
                before=change.state,
            )

        try:
            after = self._validator.inspect(re_read, self._constraint_name)
        except ParameterValidationError:
            return _failed(
                WriteOutcome.FAILED_PARTIAL,
                ParameterWriteErrorCode.RE_READ_FAILED,
                before=change.state,
            )
        if after.current != change.proposed:
            return _failed(
                WriteOutcome.FAILED_PARTIAL,
                ParameterWriteErrorCode.RE_READ_MISMATCH,
                before=change.state,
                after=after,
            )
        return ParameterWriteResult(WriteOutcome.SUCCEEDED, change.state, after, None)

    def _fail_after_mutation(
        self,
        change: ValidatedParameterChange,
        fault: _CallFault,
        *,
        mutation: bool,
    ) -> ParameterWriteResult:
        if mutation:
            unknown = ParameterWriteErrorCode.MUTATION_COMPLETION_UNKNOWN
            failed = ParameterWriteErrorCode.MUTATION_FAILED
        else:
            unknown = ParameterWriteErrorCode.UPDATE_COMPLETION_UNKNOWN
            failed = ParameterWriteErrorCode.UPDATE_FAILED
        if fault.completion_unknown:
            return _failed(WriteOutcome.COMPLETION_UNKNOWN, unknown, before=change.state)
        restored = self._rollback(change)
        return _failed(WriteOutcome.FAILED_PARTIAL, failed, before=change.state, after=restored)

    def _rollback(self, change: ValidatedParameterChange) -> ParameterState | None:
        rolled = self._invoke(lambda: self._adapter.rollback_transaction(self._target.view), type(None))
        if isinstance(rolled, _CallFault):
            return None
        restored = self._invoke(lambda: self._adapter.read_back_independently(self._target), SchematicSnapshot)
        if isinstance(restored, _CallFault):
            return None
        try:
            return self._validator.inspect(restored, self._constraint_name)
        except ParameterValidationError:
            return None

    def _invoke(self, call: Callable[[], _ReceiptT], expected: type[_ReceiptT] | type[None]) -> _ReceiptT | _CallFault:
        try:
            result = call()
        except ParameterWriteCallFailed:
            return _CallFault(completion_unknown=False)
        except ParameterWriteCompletionUnknown:
            return _CallFault(completion_unknown=True)
        if expected is type(None):
            if result is not None:
                raise TypeError("host call returned an unexpected value")
            return None  # type: ignore[return-value]
        if not isinstance(result, expected):
            raise TypeError("host call returned an unexpected type")
        return result


def _failed(
    outcome: WriteOutcome,
    code: ParameterWriteErrorCode,
    *,
    before: ParameterState | None = None,
    after: ParameterState | None = None,
    change: ValidatedParameterChange | None = None,
) -> ParameterWriteResult:
    if change is not None:
        before = change.state
    return ParameterWriteResult(outcome, before, after, code)


def _require_error_code(code: str) -> None:
    if not isinstance(code, str) or not 1 <= len(code) <= _MAX_ERROR_CODE_CODEPOINTS:
        raise ValueError("host call error code must be a bounded string")
    if _ERROR_CODE_PATTERN.fullmatch(code) is None:
        raise ValueError("host call error code must use uppercase identifier form")


__all__ = [
    "PARAMETER_WRITE_OPERATION",
    "PARAMETER_WRITE_RESULT_SCHEMA",
    "ParameterWriteAdapter",
    "ParameterWriteCallFailed",
    "ParameterWriteCompletionUnknown",
    "ParameterWriteErrorCode",
    "ParameterWriteExecutor",
    "ParameterWriteRequest",
    "ParameterWriteResult",
    "WriteOutcome",
]
