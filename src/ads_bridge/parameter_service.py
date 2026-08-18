"""Server-owned orchestration for one typed parameter SDK slice."""

from __future__ import annotations

from ads_bridge.change_preview import ChangePreview, ChangePreviewError, ChangePreviewService
from ads_bridge.parameter_validation import (
    ParameterConstraintRegistry,
    ParameterState,
    ParameterValidationError,
    ParameterValidator,
)
from ads_bridge.parameter_write import (
    ParameterWriteAdapter,
    ParameterWriteCallFailed,
    ParameterWriteCompletionUnknown,
    ParameterWriteErrorCode,
    ParameterWriteExecutor,
    ParameterWriteReconciliationStore,
    ParameterWriteRequest,
    ParameterWriteResult,
    ServerOwnedParameterPreviewVerifier,
)
from ads_bridge.policy import DEFAULT_DESIGN_POLICY, DesignPolicyHook
from ads_bridge.schematic import SchematicSnapshot


class ParameterServiceError(RuntimeError):
    """A typed inspect or preview request failed before mutation."""

    def __init__(self, code: ParameterWriteErrorCode) -> None:
        """Store one stable public code without retaining host diagnostics."""

        if not isinstance(code, ParameterWriteErrorCode):
            raise TypeError("parameter service error code must be a ParameterWriteErrorCode")
        super().__init__(code.value)
        self.code = code


class ParameterService:
    """Bind one allowlisted constraint to inspect, preview, and apply operations."""

    def __init__(
        self,
        registry: ParameterConstraintRegistry,
        constraint_name: str,
        adapter: ParameterWriteAdapter,
        reconciliation_store: ParameterWriteReconciliationStore,
        *,
        policy: DesignPolicyHook = DEFAULT_DESIGN_POLICY,
    ) -> None:
        """Create one internally consistent server-owned parameter service."""

        if not isinstance(registry, ParameterConstraintRegistry):
            raise TypeError("parameter service requires a server-owned constraint registry")
        if not isinstance(constraint_name, str):
            raise TypeError("parameter service constraint_name must be a string")
        try:
            constraint = registry[constraint_name]
        except KeyError:
            raise ValueError("parameter service constraint is not allowlisted") from None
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
            raise TypeError("parameter service adapter does not implement the fixed host boundary")
        if not isinstance(policy, DesignPolicyHook):
            raise TypeError("parameter service policy must be a DesignPolicyHook")

        preview_service = ChangePreviewService(registry, policy)
        self._constraint_name = constraint_name
        self._target = constraint.target
        self._adapter = adapter
        self._validator = ParameterValidator(registry)
        self._preview_service = preview_service
        self._executor = ParameterWriteExecutor(
            registry,
            constraint_name,
            adapter,
            ServerOwnedParameterPreviewVerifier(preview_service),
            reconciliation_store,
            policy=policy,
        )

    @property
    def constraint_name(self) -> str:
        """Return the only allowlisted constraint accepted by this service."""

        return self._constraint_name

    def inspect(self, constraint_name: str) -> ParameterState:
        """Freshly read and validate the current allowlisted parameter state."""

        self._require_constraint(constraint_name)
        snapshot = self._fresh_snapshot()
        try:
            return self._validator.inspect(snapshot, constraint_name)
        except ParameterValidationError:
            raise ParameterServiceError(ParameterWriteErrorCode.VALIDATION_FAILED) from None

    def preview(
        self,
        constraint_name: str,
        proposed: bool | int | str,
        *,
        expected_current_fingerprint: str,
    ) -> ChangePreview:
        """Freshly validate a scalar proposal and return a non-authorizing preview."""

        self._require_constraint(constraint_name)
        snapshot = self._fresh_snapshot()
        try:
            change = self._validator.validate_change(
                snapshot,
                constraint_name,
                proposed,
                expected_current_fingerprint=expected_current_fingerprint,
            )
            return self._preview_service.create(change, operation="schematic.parameter.set")
        except ParameterValidationError:
            raise ParameterServiceError(ParameterWriteErrorCode.VALIDATION_FAILED) from None
        except ChangePreviewError:
            raise ParameterServiceError(ParameterWriteErrorCode.PREVIEW_REJECTED) from None

    def apply(self, request: ParameterWriteRequest) -> ParameterWriteResult:
        """Execute one freshly revalidated write request without automatic retry."""

        return self._executor.execute(request)

    def _require_constraint(self, constraint_name: str) -> None:
        if not isinstance(constraint_name, str) or constraint_name != self._constraint_name:
            raise ParameterServiceError(ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED)

    def _fresh_snapshot(self) -> SchematicSnapshot:
        try:
            return self._adapter.read_fresh_snapshot(self._target).snapshot
        except ParameterWriteCallFailed:
            raise ParameterServiceError(ParameterWriteErrorCode.FRESH_READ_FAILED) from None
        except ParameterWriteCompletionUnknown:
            raise ParameterServiceError(ParameterWriteErrorCode.FRESH_READ_COMPLETION_UNKNOWN) from None


__all__ = ["ParameterService", "ParameterServiceError"]
