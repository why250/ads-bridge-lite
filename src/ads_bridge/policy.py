"""Default-deny policy metadata for bounded ADS design operations."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from ads_bridge._json import JSONValue

POLICY_DECISION_SCHEMA: Final = "ads-bridge-policy-decision/1"
_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")


class DesignRiskClass(StrEnum):
    """Design-state impact assigned to one exact operation."""

    READ = "read"
    MODIFY = "modify"
    REPLACE = "replace"
    DESTRUCTIVE = "destructive"


class PolicyTargetKind(StrEnum):
    """Bounded design target category used by policy rules."""

    WORKSPACE = "workspace"
    CATALOG = "catalog"
    SCHEMATIC = "schematic"
    INSTANCE = "instance"
    PARAMETER = "parameter"


class PreconditionKind(StrEnum):
    """Trusted validation evidence that may be required before execution."""

    EXACT_TARGET = "exact_target"
    TARGET_EXISTS = "target_exists"
    CURRENT_FINGERPRINT = "current_fingerprint"
    VALIDATED_VALUE = "validated_value"


class PolicyAuditField(StrEnum):
    """Named audit context whose presence can be required by a policy."""

    REQUEST_ID = "request_id"
    OPERATION = "operation"
    RISK_CLASS = "risk_class"
    TARGET = "target"
    PRECONDITIONS = "preconditions"
    PREVIEW = "preview"
    SAVE_BOUNDARY = "save_boundary"
    CONFIRMATION = "confirmation"
    OUTCOME = "outcome"


class PolicyDenialCode(StrEnum):
    """Stable reason for refusing an operation before its handler starts."""

    OPERATION_NOT_ALLOWED = "operation_not_allowed"
    RISK_MISMATCH = "risk_mismatch"
    TARGET_KIND_MISMATCH = "target_kind_mismatch"
    PRECONDITION_REQUIRED = "precondition_required"
    PREVIEW_REQUIRED = "preview_required"
    SAVE_BOUNDARY_REQUIRED = "save_boundary_required"
    CONFIRMATION_REQUIRED = "confirmation_required"
    AUDIT_CONTEXT_REQUIRED = "audit_context_required"


_BASE_AUDIT_FIELDS: Final = frozenset(
    {
        PolicyAuditField.REQUEST_ID,
        PolicyAuditField.OPERATION,
        PolicyAuditField.RISK_CLASS,
        PolicyAuditField.TARGET,
        PolicyAuditField.OUTCOME,
    }
)
_MUTATION_PRECONDITIONS: Final = frozenset(
    {
        PreconditionKind.EXACT_TARGET,
        PreconditionKind.TARGET_EXISTS,
        PreconditionKind.CURRENT_FINGERPRINT,
    }
)


@dataclass(frozen=True)
class OperationPolicy:
    """Immutable policy contract for one exact allowlisted operation."""

    operation: str
    risk_class: DesignRiskClass
    target_kind: PolicyTargetKind
    required_preconditions: frozenset[PreconditionKind]
    preview_required: bool
    save_required: bool
    confirmation_required: bool
    audit_fields: tuple[PolicyAuditField, ...]

    def __post_init__(self) -> None:
        """Reject incomplete or internally inconsistent policy metadata."""

        if (
            not isinstance(self.operation, str)
            or len(self.operation) > 128
            or _OPERATION_NAME_PATTERN.fullmatch(self.operation) is None
        ):
            raise ValueError("policy operation must use bounded lowercase dotted identifier form")
        if not isinstance(self.risk_class, DesignRiskClass):
            raise TypeError("policy risk_class must be a DesignRiskClass")
        if not isinstance(self.target_kind, PolicyTargetKind):
            raise TypeError("policy target_kind must be a PolicyTargetKind")
        if not isinstance(self.required_preconditions, frozenset) or not all(
            isinstance(item, PreconditionKind) for item in self.required_preconditions
        ):
            raise TypeError("required_preconditions must be a frozenset of PreconditionKind values")
        if any(
            type(value) is not bool for value in (self.preview_required, self.save_required, self.confirmation_required)
        ):
            raise TypeError("policy requirement flags must be booleans")
        if not isinstance(self.audit_fields, tuple) or not all(
            isinstance(item, PolicyAuditField) for item in self.audit_fields
        ):
            raise TypeError("audit_fields must be a tuple of PolicyAuditField values")
        if len(set(self.audit_fields)) != len(self.audit_fields):
            raise ValueError("policy audit_fields must not contain duplicates")
        if not _BASE_AUDIT_FIELDS.issubset(self.audit_fields):
            raise ValueError("policy audit_fields omit required base audit context")

        mutation = self.risk_class is not DesignRiskClass.READ
        if mutation:
            if not _MUTATION_PRECONDITIONS.issubset(self.required_preconditions):
                raise ValueError("mutating policies require exact target, existence, and fingerprint preconditions")
            if not self.preview_required or not self.save_required:
                raise ValueError("mutating policies require preview and an explicit save boundary")
        elif self.preview_required or self.save_required or self.confirmation_required:
            raise ValueError("read policies cannot require preview, save, or confirmation")
        if self.risk_class in {DesignRiskClass.REPLACE, DesignRiskClass.DESTRUCTIVE} and not self.confirmation_required:
            raise ValueError("replace and destructive policies require confirmation")
        if self.confirmation_required and PolicyAuditField.CONFIRMATION not in self.audit_fields:
            raise ValueError("confirmation-required policies must audit confirmation")


@dataclass(frozen=True)
class PolicyEvidence:
    """Trusted, value-free evidence supplied to the pre-execution policy hook."""

    risk_class: DesignRiskClass
    target_kind: PolicyTargetKind
    satisfied_preconditions: frozenset[PreconditionKind]
    preview_verified: bool
    save_boundary_verified: bool
    confirmation_verified: bool
    audit_fields: frozenset[PolicyAuditField]

    def __post_init__(self) -> None:
        """Validate that evidence contains only fixed enums and strict booleans."""

        if not isinstance(self.risk_class, DesignRiskClass):
            raise TypeError("policy evidence risk_class must be a DesignRiskClass")
        if not isinstance(self.target_kind, PolicyTargetKind):
            raise TypeError("policy evidence target_kind must be a PolicyTargetKind")
        if not isinstance(self.satisfied_preconditions, frozenset) or not all(
            isinstance(item, PreconditionKind) for item in self.satisfied_preconditions
        ):
            raise TypeError("satisfied_preconditions must be a frozenset of PreconditionKind values")
        if any(
            type(value) is not bool
            for value in (self.preview_verified, self.save_boundary_verified, self.confirmation_verified)
        ):
            raise TypeError("policy evidence flags must be booleans")
        if not isinstance(self.audit_fields, frozenset) or not all(
            isinstance(item, PolicyAuditField) for item in self.audit_fields
        ):
            raise TypeError("evidence audit_fields must be a frozenset of PolicyAuditField values")


@dataclass(frozen=True)
class PolicyDecision:
    """Stable allow/deny result returned before any operation handler runs."""

    operation: str
    allowed: bool
    denial_code: PolicyDenialCode | None
    unmet_requirements: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate decision consistency and bounded public strings."""

        if (
            not isinstance(self.operation, str)
            or len(self.operation) > 128
            or _OPERATION_NAME_PATTERN.fullmatch(self.operation) is None
        ):
            raise ValueError("decision operation must use bounded lowercase dotted identifier form")
        if type(self.allowed) is not bool:
            raise TypeError("decision allowed must be a boolean")
        if self.denial_code is not None and not isinstance(self.denial_code, PolicyDenialCode):
            raise TypeError("decision denial_code must be a PolicyDenialCode or None")
        if not isinstance(self.unmet_requirements, tuple) or not all(
            isinstance(item, str) and 1 <= len(item) <= 128 for item in self.unmet_requirements
        ):
            raise TypeError("decision unmet_requirements must be bounded strings")
        if len(set(self.unmet_requirements)) != len(self.unmet_requirements):
            raise ValueError("decision unmet_requirements must not contain duplicates")
        if self.allowed != (self.denial_code is None and not self.unmet_requirements):
            raise ValueError("policy decision fields are inconsistent")

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable public decision representation."""

        return {
            "schema": POLICY_DECISION_SCHEMA,
            "operation": self.operation,
            "allowed": self.allowed,
            "denial_code": None if self.denial_code is None else self.denial_code.value,
            "unmet_requirements": list(self.unmet_requirements),
        }


class DesignPolicyHook(Mapping[str, OperationPolicy]):
    """Immutable default-deny policy lookup and pre-execution evaluator."""

    def __init__(self, policies: Iterable[OperationPolicy]) -> None:
        """Build a fixed policy mapping and reject duplicate operation names."""

        indexed: dict[str, OperationPolicy] = {}
        for policy in policies:
            if not isinstance(policy, OperationPolicy):
                raise TypeError("policy hook entries must be OperationPolicy instances")
            if policy.operation in indexed:
                raise ValueError(f"duplicate operation policy: {policy.operation}")
            indexed[policy.operation] = policy
        self._policies: Mapping[str, OperationPolicy] = MappingProxyType(indexed)

    def __getitem__(self, operation: str) -> OperationPolicy:
        """Return the policy for an exact operation name."""

        return self._policies[operation]

    def __iter__(self) -> Iterator[str]:
        """Iterate over policy operation names in declared order."""

        return iter(self._policies)

    def __len__(self) -> int:
        """Return the number of fixed policy rules."""

        return len(self._policies)

    def registered_policies(self, registered_operations: Iterable[str]) -> tuple[OperationPolicy, ...]:
        """Return policies only for operations actually registered by the caller."""

        registered: set[str] = set()
        for operation in registered_operations:
            if (
                not isinstance(operation, str)
                or len(operation) > 128
                or _OPERATION_NAME_PATTERN.fullmatch(operation) is None
            ):
                raise ValueError("registered operation names must use lowercase dotted identifier form")
            registered.add(operation)
        return tuple(policy for name, policy in self._policies.items() if name in registered)

    def evaluate(self, operation: str, evidence: PolicyEvidence) -> PolicyDecision:
        """Evaluate trusted evidence without invoking an operation handler."""

        if (
            not isinstance(operation, str)
            or len(operation) > 128
            or _OPERATION_NAME_PATTERN.fullmatch(operation) is None
        ):
            raise ValueError("evaluated operation must use lowercase dotted identifier form")
        if not isinstance(evidence, PolicyEvidence):
            raise TypeError("policy evaluation requires PolicyEvidence")
        policy = self._policies.get(operation)
        if policy is None:
            return _denied(operation, PolicyDenialCode.OPERATION_NOT_ALLOWED, ("allowlisted_policy",))
        if evidence.risk_class is not policy.risk_class:
            return _denied(operation, PolicyDenialCode.RISK_MISMATCH, ("risk_class",))
        if evidence.target_kind is not policy.target_kind:
            return _denied(operation, PolicyDenialCode.TARGET_KIND_MISMATCH, ("target_kind",))

        missing_preconditions = tuple(
            f"precondition:{precondition.value}"
            for precondition in sorted(policy.required_preconditions - evidence.satisfied_preconditions, key=str)
        )
        if missing_preconditions:
            return _denied(operation, PolicyDenialCode.PRECONDITION_REQUIRED, missing_preconditions)
        if policy.preview_required and not evidence.preview_verified:
            return _denied(operation, PolicyDenialCode.PREVIEW_REQUIRED, ("preview",))
        if policy.save_required and not evidence.save_boundary_verified:
            return _denied(operation, PolicyDenialCode.SAVE_BOUNDARY_REQUIRED, ("save_boundary",))
        if policy.confirmation_required and not evidence.confirmation_verified:
            return _denied(operation, PolicyDenialCode.CONFIRMATION_REQUIRED, ("confirmation_token",))
        missing_audit = tuple(
            f"audit:{field.value}" for field in policy.audit_fields if field not in evidence.audit_fields
        )
        if missing_audit:
            return _denied(operation, PolicyDenialCode.AUDIT_CONTEXT_REQUIRED, missing_audit)
        return PolicyDecision(operation, True, None, ())


def _denied(
    operation: str,
    denial_code: PolicyDenialCode,
    unmet_requirements: tuple[str, ...],
) -> PolicyDecision:
    return PolicyDecision(operation, False, denial_code, unmet_requirements)


_READ_AUDIT_FIELDS: Final = (
    PolicyAuditField.REQUEST_ID,
    PolicyAuditField.OPERATION,
    PolicyAuditField.RISK_CLASS,
    PolicyAuditField.TARGET,
    PolicyAuditField.OUTCOME,
)
_MODIFY_AUDIT_FIELDS: Final = (
    PolicyAuditField.REQUEST_ID,
    PolicyAuditField.OPERATION,
    PolicyAuditField.RISK_CLASS,
    PolicyAuditField.TARGET,
    PolicyAuditField.PRECONDITIONS,
    PolicyAuditField.PREVIEW,
    PolicyAuditField.SAVE_BOUNDARY,
    PolicyAuditField.OUTCOME,
)

DEFAULT_DESIGN_POLICY = DesignPolicyHook(
    (
        OperationPolicy(
            operation="session.inspect",
            risk_class=DesignRiskClass.READ,
            target_kind=PolicyTargetKind.WORKSPACE,
            required_preconditions=frozenset(),
            preview_required=False,
            save_required=False,
            confirmation_required=False,
            audit_fields=_READ_AUDIT_FIELDS,
        ),
        OperationPolicy(
            operation="catalog.list",
            risk_class=DesignRiskClass.READ,
            target_kind=PolicyTargetKind.CATALOG,
            required_preconditions=frozenset(),
            preview_required=False,
            save_required=False,
            confirmation_required=False,
            audit_fields=_READ_AUDIT_FIELDS,
        ),
        OperationPolicy(
            operation="schematic.inspect_active",
            risk_class=DesignRiskClass.READ,
            target_kind=PolicyTargetKind.SCHEMATIC,
            required_preconditions=frozenset(),
            preview_required=False,
            save_required=False,
            confirmation_required=False,
            audit_fields=_READ_AUDIT_FIELDS,
        ),
        OperationPolicy(
            operation="schematic.inspect",
            risk_class=DesignRiskClass.READ,
            target_kind=PolicyTargetKind.SCHEMATIC,
            required_preconditions=frozenset(),
            preview_required=False,
            save_required=False,
            confirmation_required=False,
            audit_fields=_READ_AUDIT_FIELDS,
        ),
        OperationPolicy(
            operation="schematic.parameter.set",
            risk_class=DesignRiskClass.MODIFY,
            target_kind=PolicyTargetKind.PARAMETER,
            required_preconditions=frozenset(
                {
                    PreconditionKind.EXACT_TARGET,
                    PreconditionKind.TARGET_EXISTS,
                    PreconditionKind.CURRENT_FINGERPRINT,
                    PreconditionKind.VALIDATED_VALUE,
                }
            ),
            preview_required=True,
            save_required=True,
            confirmation_required=False,
            audit_fields=_MODIFY_AUDIT_FIELDS,
        ),
    )
)


__all__ = [
    "DEFAULT_DESIGN_POLICY",
    "POLICY_DECISION_SCHEMA",
    "DesignPolicyHook",
    "DesignRiskClass",
    "OperationPolicy",
    "PolicyAuditField",
    "PolicyDecision",
    "PolicyDenialCode",
    "PolicyEvidence",
    "PolicyTargetKind",
    "PreconditionKind",
]
