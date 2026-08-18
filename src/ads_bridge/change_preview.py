"""Stable dry-run previews for one validated ADS parameter change."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, cast

from ads_bridge._json import JSONValue
from ads_bridge.parameter_validation import (
    NormalizedParameterValue,
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValidationError,
    ParameterValidator,
    ValidatedParameterChange,
)
from ads_bridge.policy import (
    DesignPolicyHook,
    DesignRiskClass,
    OperationPolicy,
    PolicyTargetKind,
    PreconditionKind,
)
from ads_bridge.schematic import SchematicSnapshot

CHANGE_PREVIEW_SCHEMA: Final = "ads-bridge-change-preview/1"
_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")
_CONSTRAINT_NAME_PATTERN: Final = _OPERATION_NAME_PATTERN
_SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")


class ChangeSaveImpact(StrEnum):
    """Save work declared by the exact operation policy."""

    NONE = "none"
    UPDATE_AND_SAVE_CALL_REQUIRED = "update_and_save_call_required"


class ChangePreviewErrorCode(StrEnum):
    """Stable reason a preview could not be created or freshly revalidated."""

    CONSTRAINT_NOT_ALLOWED = "constraint_not_allowed"
    CONSTRAINT_MISMATCH = "constraint_mismatch"
    CONSTRAINT_NOT_WRITABLE = "constraint_not_writable"
    OPERATION_NOT_ALLOWED = "operation_not_allowed"
    POLICY_NOT_PREVIEWABLE = "policy_not_previewable"
    POLICY_MISMATCH = "policy_mismatch"
    STALE_PREVIEW = "stale_preview"


class ChangePreviewError(RuntimeError):
    """A preview failed closed before any ADS mutation was attempted."""

    def __init__(self, code: ChangePreviewErrorCode, safe_message: str) -> None:
        """Store one stable code and a bounded non-secret explanation."""

        if not isinstance(code, ChangePreviewErrorCode):
            raise TypeError("change preview error code must be a ChangePreviewErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("change preview error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


@dataclass(frozen=True)
class ChangePreview:
    """Immutable dry-run display data, never an execution authorization token."""

    operation: str
    constraint_name: str
    constraint_provenance: str
    constraint_sha256: str
    policy_sha256: str
    target: ParameterTarget
    current: NormalizedParameterValue
    proposed: NormalizedParameterValue
    risk_class: DesignRiskClass
    required_preconditions: tuple[PreconditionKind, ...]
    save_impact: ChangeSaveImpact
    expected_current_fingerprint: str
    preview_sha256: str

    def __post_init__(self) -> None:
        """Reject malformed, non-canonical, or digest-mismatched preview objects."""

        if (
            not isinstance(self.operation, str)
            or len(self.operation) > 128
            or _OPERATION_NAME_PATTERN.fullmatch(self.operation) is None
        ):
            raise ValueError("preview operation must use bounded lowercase dotted identifier form")
        if (
            not isinstance(self.constraint_name, str)
            or len(self.constraint_name) > 128
            or _CONSTRAINT_NAME_PATTERN.fullmatch(self.constraint_name) is None
        ):
            raise ValueError("preview constraint_name must use bounded lowercase dotted identifier form")
        if (
            not isinstance(self.constraint_provenance, str)
            or not 1 <= len(self.constraint_provenance) <= 512
            or any(ord(character) < 32 or ord(character) == 127 for character in self.constraint_provenance)
        ):
            raise ValueError("preview constraint_provenance must be a bounded string")
        for field, value in (
            ("constraint_sha256", self.constraint_sha256),
            ("policy_sha256", self.policy_sha256),
            ("expected_current_fingerprint", self.expected_current_fingerprint),
            ("preview_sha256", self.preview_sha256),
        ):
            if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
                raise ValueError(f"preview {field} must be a lowercase SHA-256")
        if not isinstance(self.target, ParameterTarget):
            raise TypeError("preview target must be a ParameterTarget")
        if not isinstance(self.current, NormalizedParameterValue) or not isinstance(
            self.proposed, NormalizedParameterValue
        ):
            raise TypeError("preview values must be NormalizedParameterValue instances")
        if self.current.kind is not self.proposed.kind:
            raise ValueError("preview current and proposed value kinds differ")
        if not isinstance(self.risk_class, DesignRiskClass):
            raise TypeError("preview risk_class must be a DesignRiskClass")
        if not isinstance(self.required_preconditions, tuple) or not all(
            isinstance(item, PreconditionKind) for item in self.required_preconditions
        ):
            raise TypeError("preview required_preconditions must be a tuple of PreconditionKind values")
        canonical_preconditions = tuple(sorted(set(self.required_preconditions), key=lambda item: item.value))
        if self.required_preconditions != canonical_preconditions:
            raise ValueError("preview required_preconditions must be unique and canonically ordered")
        if not isinstance(self.save_impact, ChangeSaveImpact):
            raise TypeError("preview save_impact must be a ChangeSaveImpact")
        if self.preview_sha256 != _preview_sha256(self._unsigned_dict()):
            raise ValueError("preview digest does not match its complete display data")

    @property
    def authorizes_execution(self) -> bool:
        """Return false because preview objects never grant mutation authority."""

        return False

    def _unsigned_dict(self) -> dict[str, JSONValue]:
        return _preview_payload(
            operation=self.operation,
            constraint_name=self.constraint_name,
            constraint_provenance=self.constraint_provenance,
            constraint_sha256=self.constraint_sha256,
            policy_sha256=self.policy_sha256,
            target=self.target,
            current=self.current,
            proposed=self.proposed,
            risk_class=self.risk_class,
            required_preconditions=self.required_preconditions,
            save_impact=self.save_impact,
            expected_current_fingerprint=self.expected_current_fingerprint,
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable public preview representation and its digest."""

        result = self._unsigned_dict()
        result["preview_sha256"] = self.preview_sha256
        return result

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ChangePreview:
        """Parse and cryptographically revalidate one exact Bridge preview."""

        expected = {
            "schema",
            "operation",
            "constraint_name",
            "constraint_provenance",
            "constraint_sha256",
            "policy_sha256",
            "target",
            "current",
            "proposed",
            "normalization",
            "risk_class",
            "required_preconditions",
            "save_impact",
            "expected_current_fingerprint",
            "authorizes_execution",
            "fresh_snapshot_revalidation_required",
            "preview_sha256",
        }
        if set(value) != expected or value["schema"] != CHANGE_PREVIEW_SCHEMA:
            raise ValueError("change preview fields do not match the fixed schema")
        target = value["target"]
        current = value["current"]
        proposed = value["proposed"]
        normalization = value["normalization"]
        preconditions = value["required_preconditions"]
        if not all(isinstance(item, Mapping) for item in (target, current, proposed, normalization)):
            raise ValueError("change preview nested models must be objects")
        if not isinstance(preconditions, list) or not all(isinstance(item, str) for item in preconditions):
            raise ValueError("change preview preconditions must be a string list")
        parsed_current = NormalizedParameterValue.from_dict(cast(Mapping[str, object], current))
        parsed_proposed = NormalizedParameterValue.from_dict(cast(Mapping[str, object], proposed))
        if dict(cast(Mapping[str, object], normalization)) != {
            "value_kind": parsed_proposed.kind.value,
            "canonical_unit": parsed_proposed.unit,
            "source_value_retained": False,
        }:
            raise ValueError("change preview normalization metadata is invalid")
        if value["authorizes_execution"] is not False or value["fresh_snapshot_revalidation_required"] is not True:
            raise ValueError("change preview authorization flags are invalid")
        string_fields = (
            "operation",
            "constraint_name",
            "constraint_provenance",
            "constraint_sha256",
            "policy_sha256",
            "risk_class",
            "save_impact",
            "expected_current_fingerprint",
            "preview_sha256",
        )
        if any(not isinstance(value[field], str) for field in string_fields):
            raise ValueError("change preview string field has an invalid type")
        try:
            risk_class = DesignRiskClass(cast(str, value["risk_class"]))
            required_preconditions = tuple(PreconditionKind(item) for item in preconditions)
            save_impact = ChangeSaveImpact(cast(str, value["save_impact"]))
        except ValueError as exc:
            raise ValueError("change preview enum field is unsupported") from exc
        return cls(
            operation=cast(str, value["operation"]),
            constraint_name=cast(str, value["constraint_name"]),
            constraint_provenance=cast(str, value["constraint_provenance"]),
            constraint_sha256=cast(str, value["constraint_sha256"]),
            policy_sha256=cast(str, value["policy_sha256"]),
            target=ParameterTarget.from_dict(cast(Mapping[str, object], target)),
            current=parsed_current,
            proposed=parsed_proposed,
            risk_class=risk_class,
            required_preconditions=required_preconditions,
            save_impact=save_impact,
            expected_current_fingerprint=cast(str, value["expected_current_fingerprint"]),
            preview_sha256=cast(str, value["preview_sha256"]),
        )


class ChangePreviewService:
    """Create and freshly revalidate previews against server-owned rules."""

    def __init__(
        self,
        constraints: ParameterConstraintRegistry,
        policies: DesignPolicyHook,
    ) -> None:
        """Bind preview behavior to immutable constraint and policy registries."""

        if not isinstance(constraints, ParameterConstraintRegistry):
            raise TypeError("change preview service requires a ParameterConstraintRegistry")
        if not isinstance(policies, DesignPolicyHook):
            raise TypeError("change preview service requires a DesignPolicyHook")
        self._constraints = constraints
        self._policies = policies
        self._validator = ParameterValidator(constraints)

    def create(self, change: ValidatedParameterChange, *, operation: str) -> ChangePreview:
        """Build deterministic display data without accessing or mutating ADS."""

        if not isinstance(change, ValidatedParameterChange):
            raise TypeError("change preview creation requires a ValidatedParameterChange")
        constraint = self._constraint(change.state.constraint_name)
        if change.state.constraint != constraint:
            raise ChangePreviewError(
                ChangePreviewErrorCode.CONSTRAINT_MISMATCH,
                "The validated change does not match the server-owned constraint.",
            )
        if not constraint.writable:
            raise ChangePreviewError(
                ChangePreviewErrorCode.CONSTRAINT_NOT_WRITABLE,
                "The server-owned parameter constraint is read-only.",
            )
        policy = self._policy(operation)
        self._require_previewable_policy(policy)
        return _build_preview(change, constraint, policy)

    def revalidate(
        self,
        preview: ChangePreview,
        fresh_snapshot: SchematicSnapshot,
    ) -> ValidatedParameterChange:
        """Recheck registry, policy, exact identity, and current state before execution.

        The returned value is still validation data, not authorization to call an ADS
        mutation handler. A caller must separately evaluate current policy evidence.
        """

        if not isinstance(preview, ChangePreview):
            raise TypeError("fresh preview validation requires a ChangePreview")
        if not isinstance(fresh_snapshot, SchematicSnapshot):
            raise TypeError("fresh preview validation requires a SchematicSnapshot")
        constraint = self._constraint(preview.constraint_name)
        if (
            preview.constraint_sha256 != _constraint_sha256(constraint)
            or preview.constraint_provenance != constraint.provenance
            or preview.target != constraint.target
        ):
            raise ChangePreviewError(
                ChangePreviewErrorCode.CONSTRAINT_MISMATCH,
                "The server-owned constraint changed after preview creation.",
            )
        policy = self._policy(preview.operation)
        self._require_previewable_policy(policy)
        if not _preview_matches_policy(preview, policy):
            raise ChangePreviewError(
                ChangePreviewErrorCode.POLICY_MISMATCH,
                "The operation policy changed after preview creation.",
            )
        try:
            state = self._validator.inspect(fresh_snapshot, preview.constraint_name)
        except ParameterValidationError:
            raise ChangePreviewError(
                ChangePreviewErrorCode.STALE_PREVIEW,
                "The exact target identity or current value is no longer valid.",
            ) from None
        if state.fingerprint != preview.expected_current_fingerprint or state.current != preview.current:
            raise ChangePreviewError(
                ChangePreviewErrorCode.STALE_PREVIEW,
                "The validated current state changed after preview creation.",
            )
        try:
            return ValidatedParameterChange(state, preview.proposed)
        except (TypeError, ValueError, ParameterValidationError):
            raise ChangePreviewError(
                ChangePreviewErrorCode.CONSTRAINT_MISMATCH,
                "The proposed value no longer satisfies the server-owned constraint.",
            ) from None

    def _constraint(self, name: str) -> ParameterConstraint:
        if not isinstance(name, str):
            raise TypeError("constraint name must be a string")
        try:
            return self._constraints[name]
        except KeyError:
            raise ChangePreviewError(
                ChangePreviewErrorCode.CONSTRAINT_NOT_ALLOWED,
                "The parameter constraint is not in the server-owned allowlist.",
            ) from None

    def _policy(self, operation: str) -> OperationPolicy:
        if not isinstance(operation, str):
            raise TypeError("operation must be a string")
        try:
            return self._policies[operation]
        except KeyError:
            raise ChangePreviewError(
                ChangePreviewErrorCode.OPERATION_NOT_ALLOWED,
                "The operation is not in the server-owned policy allowlist.",
            ) from None

    @staticmethod
    def _require_previewable_policy(policy: OperationPolicy) -> None:
        if (
            policy.target_kind is not PolicyTargetKind.PARAMETER
            or policy.risk_class is DesignRiskClass.READ
            or not policy.preview_required
            or PreconditionKind.VALIDATED_VALUE not in policy.required_preconditions
        ):
            raise ChangePreviewError(
                ChangePreviewErrorCode.POLICY_NOT_PREVIEWABLE,
                "The operation policy does not describe a previewable parameter mutation.",
            )


def _build_preview(
    change: ValidatedParameterChange,
    constraint: ParameterConstraint,
    policy: OperationPolicy,
) -> ChangePreview:
    preconditions = tuple(sorted(policy.required_preconditions, key=lambda item: item.value))
    save_impact = ChangeSaveImpact.UPDATE_AND_SAVE_CALL_REQUIRED if policy.save_required else ChangeSaveImpact.NONE
    constraint_digest = _constraint_sha256(constraint)
    policy_digest = _policy_sha256(policy)
    payload = _preview_payload(
        operation=policy.operation,
        constraint_name=constraint.name,
        constraint_provenance=constraint.provenance,
        constraint_sha256=constraint_digest,
        policy_sha256=policy_digest,
        target=constraint.target,
        current=change.state.current,
        proposed=change.proposed,
        risk_class=policy.risk_class,
        required_preconditions=preconditions,
        save_impact=save_impact,
        expected_current_fingerprint=change.state.fingerprint,
    )
    return ChangePreview(
        operation=policy.operation,
        constraint_name=constraint.name,
        constraint_provenance=constraint.provenance,
        constraint_sha256=constraint_digest,
        policy_sha256=policy_digest,
        target=constraint.target,
        current=change.state.current,
        proposed=change.proposed,
        risk_class=policy.risk_class,
        required_preconditions=preconditions,
        save_impact=save_impact,
        expected_current_fingerprint=change.state.fingerprint,
        preview_sha256=_preview_sha256(payload),
    )


def _preview_payload(
    *,
    operation: str,
    constraint_name: str,
    constraint_provenance: str,
    constraint_sha256: str,
    policy_sha256: str,
    target: ParameterTarget,
    current: NormalizedParameterValue,
    proposed: NormalizedParameterValue,
    risk_class: DesignRiskClass,
    required_preconditions: tuple[PreconditionKind, ...],
    save_impact: ChangeSaveImpact,
    expected_current_fingerprint: str,
) -> dict[str, JSONValue]:
    normalization: dict[str, JSONValue] = {
        "value_kind": proposed.kind.value,
        "canonical_unit": proposed.unit,
        "source_value_retained": False,
    }
    return {
        "schema": CHANGE_PREVIEW_SCHEMA,
        "operation": operation,
        "constraint_name": constraint_name,
        "constraint_provenance": constraint_provenance,
        "constraint_sha256": constraint_sha256,
        "policy_sha256": policy_sha256,
        "target": target.to_dict(),
        "current": current.to_dict(),
        "proposed": proposed.to_dict(),
        "normalization": normalization,
        "risk_class": risk_class.value,
        "required_preconditions": [item.value for item in required_preconditions],
        "save_impact": save_impact.value,
        "expected_current_fingerprint": expected_current_fingerprint,
        "authorizes_execution": False,
        "fresh_snapshot_revalidation_required": True,
    }


def _constraint_sha256(constraint: ParameterConstraint) -> str:
    return _canonical_sha256(constraint.to_dict())


def _policy_sha256(policy: OperationPolicy) -> str:
    required_preconditions: list[JSONValue] = []
    required_preconditions.extend(sorted(value.value for value in policy.required_preconditions))
    payload: dict[str, JSONValue] = {
        "operation": policy.operation,
        "risk_class": policy.risk_class.value,
        "target_kind": policy.target_kind.value,
        "required_preconditions": required_preconditions,
        "preview_required": policy.preview_required,
        "save_required": policy.save_required,
        "confirmation_required": policy.confirmation_required,
        "audit_fields": [item.value for item in policy.audit_fields],
    }
    return _canonical_sha256(payload)


def _preview_matches_policy(preview: ChangePreview, policy: OperationPolicy) -> bool:
    save_impact = ChangeSaveImpact.UPDATE_AND_SAVE_CALL_REQUIRED if policy.save_required else ChangeSaveImpact.NONE
    return (
        preview.policy_sha256 == _policy_sha256(policy)
        and preview.risk_class is policy.risk_class
        and preview.required_preconditions == tuple(sorted(policy.required_preconditions, key=lambda item: item.value))
        and preview.save_impact is save_impact
    )


def _preview_sha256(payload: dict[str, JSONValue]) -> str:
    return _canonical_sha256(payload)


def _canonical_sha256(payload: dict[str, JSONValue]) -> str:
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "CHANGE_PREVIEW_SCHEMA",
    "ChangePreview",
    "ChangePreviewError",
    "ChangePreviewErrorCode",
    "ChangePreviewService",
    "ChangeSaveImpact",
]
