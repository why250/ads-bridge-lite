"""Unit tests for the M4 default-deny design policy hook."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.policy import (  # noqa: E402
    DEFAULT_DESIGN_POLICY,
    POLICY_DECISION_SCHEMA,
    DesignPolicyHook,
    DesignRiskClass,
    OperationPolicy,
    PolicyAuditField,
    PolicyDenialCode,
    PolicyEvidence,
    PolicyTargetKind,
    PreconditionKind,
)

OPERATION = "schematic.parameter.set"
AUDIT_FIELDS = (
    PolicyAuditField.REQUEST_ID,
    PolicyAuditField.OPERATION,
    PolicyAuditField.RISK_CLASS,
    PolicyAuditField.TARGET,
    PolicyAuditField.PRECONDITIONS,
    PolicyAuditField.PREVIEW,
    PolicyAuditField.SAVE_BOUNDARY,
    PolicyAuditField.OUTCOME,
)
PRECONDITIONS = frozenset(
    {
        PreconditionKind.EXACT_TARGET,
        PreconditionKind.TARGET_EXISTS,
        PreconditionKind.CURRENT_FINGERPRINT,
        PreconditionKind.VALIDATED_VALUE,
    }
)


def _modify_policy() -> OperationPolicy:
    return OperationPolicy(
        operation=OPERATION,
        risk_class=DesignRiskClass.MODIFY,
        target_kind=PolicyTargetKind.PARAMETER,
        required_preconditions=PRECONDITIONS,
        preview_required=True,
        save_required=True,
        confirmation_required=False,
        audit_fields=AUDIT_FIELDS,
    )


def _complete_evidence(**changes: object) -> PolicyEvidence:
    values: dict[str, object] = {
        "risk_class": DesignRiskClass.MODIFY,
        "target_kind": PolicyTargetKind.PARAMETER,
        "satisfied_preconditions": PRECONDITIONS,
        "preview_verified": True,
        "save_boundary_verified": True,
        "confirmation_verified": False,
        "audit_fields": frozenset(AUDIT_FIELDS),
    }
    values.update(changes)
    return PolicyEvidence(**values)  # type: ignore[arg-type]


class DesignPolicyTests(unittest.TestCase):
    """Verify immutable metadata, default denial, and ordered safety gates."""

    def test_complete_trusted_evidence_allows_without_running_a_handler(self) -> None:
        hook = DesignPolicyHook((_modify_policy(),))

        decision = hook.evaluate(OPERATION, _complete_evidence())

        self.assertEqual(
            decision.to_dict(),
            {
                "schema": POLICY_DECISION_SCHEMA,
                "operation": OPERATION,
                "allowed": True,
                "denial_code": None,
                "unmet_requirements": [],
            },
        )

    def test_unknown_operation_and_untrusted_evidence_fail_closed(self) -> None:
        hook = DesignPolicyHook((_modify_policy(),))

        denied = hook.evaluate("schematic.parameter.raw", _complete_evidence())

        self.assertFalse(denied.allowed)
        self.assertIs(denied.denial_code, PolicyDenialCode.OPERATION_NOT_ALLOWED)
        with self.assertRaisesRegex(TypeError, "PolicyEvidence"):
            hook.evaluate(OPERATION, object())  # type: ignore[arg-type]

    def test_risk_target_and_each_execution_requirement_are_enforced_in_order(self) -> None:
        hook = DesignPolicyHook((_modify_policy(),))
        cases = (
            (
                {"risk_class": DesignRiskClass.READ},
                PolicyDenialCode.RISK_MISMATCH,
                ("risk_class",),
            ),
            (
                {"target_kind": PolicyTargetKind.INSTANCE},
                PolicyDenialCode.TARGET_KIND_MISMATCH,
                ("target_kind",),
            ),
            (
                {"satisfied_preconditions": frozenset({PreconditionKind.EXACT_TARGET})},
                PolicyDenialCode.PRECONDITION_REQUIRED,
                (
                    "precondition:current_fingerprint",
                    "precondition:target_exists",
                    "precondition:validated_value",
                ),
            ),
            (
                {"preview_verified": False},
                PolicyDenialCode.PREVIEW_REQUIRED,
                ("preview",),
            ),
            (
                {"save_boundary_verified": False},
                PolicyDenialCode.SAVE_BOUNDARY_REQUIRED,
                ("save_boundary",),
            ),
            (
                {"audit_fields": frozenset(AUDIT_FIELDS[:-2])},
                PolicyDenialCode.AUDIT_CONTEXT_REQUIRED,
                ("audit:save_boundary", "audit:outcome"),
            ),
        )
        for changes, code, missing in cases:
            with self.subTest(code=code):
                decision = hook.evaluate(OPERATION, _complete_evidence(**changes))
                self.assertFalse(decision.allowed)
                self.assertIs(decision.denial_code, code)
                self.assertEqual(decision.unmet_requirements, missing)

    def test_replace_and_destructive_require_validated_confirmation(self) -> None:
        destructive = OperationPolicy(
            operation="schematic.instance.delete",
            risk_class=DesignRiskClass.DESTRUCTIVE,
            target_kind=PolicyTargetKind.INSTANCE,
            required_preconditions=PRECONDITIONS,
            preview_required=True,
            save_required=True,
            confirmation_required=True,
            audit_fields=(*AUDIT_FIELDS[:-1], PolicyAuditField.CONFIRMATION, PolicyAuditField.OUTCOME),
        )
        hook = DesignPolicyHook((destructive,))
        evidence = _complete_evidence(
            risk_class=DesignRiskClass.DESTRUCTIVE,
            target_kind=PolicyTargetKind.INSTANCE,
        )

        denied = hook.evaluate(destructive.operation, evidence)
        allowed = hook.evaluate(
            destructive.operation,
            _complete_evidence(
                risk_class=DesignRiskClass.DESTRUCTIVE,
                target_kind=PolicyTargetKind.INSTANCE,
                confirmation_verified=True,
                audit_fields=frozenset((*AUDIT_FIELDS, PolicyAuditField.CONFIRMATION)),
            ),
        )

        self.assertIs(denied.denial_code, PolicyDenialCode.CONFIRMATION_REQUIRED)
        self.assertTrue(allowed.allowed)

    def test_policy_metadata_rejects_unsafe_mutation_contracts(self) -> None:
        values = {
            "operation": OPERATION,
            "risk_class": DesignRiskClass.MODIFY,
            "target_kind": PolicyTargetKind.PARAMETER,
            "required_preconditions": PRECONDITIONS,
            "preview_required": True,
            "save_required": True,
            "confirmation_required": False,
            "audit_fields": AUDIT_FIELDS,
        }
        unsafe_changes: tuple[tuple[dict[str, object], str], ...] = (
            ({"required_preconditions": frozenset()}, "preconditions"),
            ({"preview_required": False}, "preview"),
            ({"save_required": False}, "save"),
            ({"audit_fields": AUDIT_FIELDS[1:]}, "audit"),
        )
        for changes, message in unsafe_changes:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                OperationPolicy(**{**values, **changes})  # type: ignore[arg-type]

        for risk_class in (DesignRiskClass.REPLACE, DesignRiskClass.DESTRUCTIVE):
            with self.subTest(risk_class=risk_class), self.assertRaisesRegex(ValueError, "confirmation"):
                OperationPolicy(**{**values, "risk_class": risk_class})  # type: ignore[arg-type]

    def test_capability_projection_includes_only_actually_registered_operations(self) -> None:
        read_policy = OperationPolicy(
            operation="schematic.inspect",
            risk_class=DesignRiskClass.READ,
            target_kind=PolicyTargetKind.SCHEMATIC,
            required_preconditions=frozenset(),
            preview_required=False,
            save_required=False,
            confirmation_required=False,
            audit_fields=AUDIT_FIELDS,
        )
        hook = DesignPolicyHook((read_policy, _modify_policy()))

        projected = hook.registered_policies(("health", "schematic.inspect"))

        self.assertEqual(projected, (read_policy,))
        self.assertNotIn(_modify_policy(), projected)

    def test_default_policy_projects_only_the_current_read_only_registry(self) -> None:
        registered = (
            "health",
            "session.inspect",
            "catalog.list",
            "schematic.inspect_active",
            "schematic.inspect",
        )

        projected = DEFAULT_DESIGN_POLICY.registered_policies(registered)

        self.assertEqual(tuple(policy.operation for policy in projected), registered[1:])
        self.assertTrue(all(policy.risk_class is DesignRiskClass.READ for policy in projected))
        self.assertNotIn("schematic.parameter.set", tuple(policy.operation for policy in projected))

    def test_hook_is_immutable_and_rejects_duplicate_rules(self) -> None:
        policy = _modify_policy()
        hook = DesignPolicyHook((policy,))

        with self.assertRaises(TypeError):
            hook[OPERATION] = policy  # type: ignore[index]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            DesignPolicyHook((policy, policy))
        with self.assertRaisesRegex(ValueError, "lowercase dotted"):
            hook.evaluate("a" * 129, _complete_evidence())
        with self.assertRaisesRegex(ValueError, "lowercase dotted"):
            hook.registered_policies(("a" * 129,))


if __name__ == "__main__":
    unittest.main()
