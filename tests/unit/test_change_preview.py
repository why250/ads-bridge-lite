"""Unit tests for deterministic M4 parameter change previews."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.change_preview import (  # noqa: E402
    CHANGE_PREVIEW_SCHEMA,
    ChangePreviewError,
    ChangePreviewErrorCode,
    ChangePreviewService,
)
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
from ads_bridge.policy import (  # noqa: E402
    DEFAULT_DESIGN_POLICY,
    DesignPolicyHook,
    DesignRiskClass,
    OperationPolicy,
    PolicyAuditField,
    PolicyTargetKind,
)
from ads_bridge.schematic import (  # noqa: E402
    InstanceSnapshot,
    ParameterOwnerKind,
    ParameterSnapshot,
    SchematicSnapshot,
)

VIEW = CatalogReference("/workspace", "Library", "Cell", "schematic")
DEFINITION = CatalogReference("/workspace", "ads_sources", "V_DC", "symbol")
TARGET = ParameterTarget(VIEW, "SRC1", "Vdc", DEFINITION)
OPERATION = "schematic.parameter.set"


def _constraint(**changes: object) -> ParameterConstraint:
    values: dict[str, object] = {
        "name": "fixture.src1.vdc",
        "provenance": "ads2025-test-fixture/1",
        "target": TARGET,
        "value_kind": ParameterValueKind.DECIMAL,
        "writable": True,
        "canonical_unit": "V",
        "units": (UnitConversion("V", "1"), UnitConversion("mV", "0.001")),
        "minimum": "0",
        "maximum": "5",
    }
    values.update(changes)
    return ParameterConstraint(**values)  # type: ignore[arg-type]


def _snapshot(
    value: str = "1000 mV",
    *,
    definition: CatalogReference = DEFINITION,
) -> SchematicSnapshot:
    return SchematicSnapshot(
        target=VIEW,
        include_parameter_values=True,
        instances=(
            InstanceSnapshot(
                name="SRC1",
                definition=definition,
                parameter_count=1,
                instance_pin_count=0,
            ),
        ),
        nets=(),
        pins=(),
        parameters=(ParameterSnapshot(ParameterOwnerKind.INSTANCE, "SRC1", "Vdc", value),),
    )


def _service(
    constraint: ParameterConstraint,
    policies: DesignPolicyHook = DEFAULT_DESIGN_POLICY,
) -> ChangePreviewService:
    return ChangePreviewService(ParameterConstraintRegistry((constraint,)), policies)


def _change(constraint: ParameterConstraint, proposed: str = "2.5 V") -> ValidatedParameterChange:
    snapshot = _snapshot()
    validator = ParameterValidator(ParameterConstraintRegistry((constraint,)))
    state = validator.inspect(snapshot, constraint.name)
    return validator.validate_change(
        snapshot,
        constraint.name,
        proposed,
        expected_current_fingerprint=state.fingerprint,
    )


class ChangePreviewTests(unittest.TestCase):
    """Verify preview binding, stable rendering, and mandatory fresh revalidation."""

    def test_preview_contains_complete_bounded_display_and_stable_digest(self) -> None:
        constraint = _constraint()
        service = _service(constraint)

        first = service.create(_change(constraint), operation=OPERATION)
        second = service.create(_change(constraint), operation=OPERATION)
        result = first.to_dict()

        self.assertEqual(first, second)
        self.assertEqual(result["schema"], CHANGE_PREVIEW_SCHEMA)
        self.assertEqual(result["operation"], OPERATION)
        self.assertEqual(result["constraint_name"], constraint.name)
        self.assertEqual(result["constraint_provenance"], constraint.provenance)
        self.assertEqual(result["target"], TARGET.to_dict())
        self.assertEqual(result["current"], {"kind": "decimal", "value": "1", "unit": "V"})
        self.assertEqual(result["proposed"], {"kind": "decimal", "value": "2.5", "unit": "V"})
        self.assertEqual(
            result["normalization"],
            {"value_kind": "decimal", "canonical_unit": "V", "source_value_retained": False},
        )
        self.assertEqual(result["risk_class"], "modify")
        self.assertEqual(result["save_impact"], "update_and_save_call_required")
        self.assertIn("current_fingerprint", tuple(item.value for item in first.required_preconditions))
        self.assertRegex(first.expected_current_fingerprint, r"^[0-9a-f]{64}$")
        self.assertRegex(first.constraint_sha256, r"^[0-9a-f]{64}$")
        self.assertRegex(first.policy_sha256, r"^[0-9a-f]{64}$")
        self.assertRegex(first.preview_sha256, r"^[0-9a-f]{64}$")

    def test_preview_explicitly_does_not_authorize_execution(self) -> None:
        constraint = _constraint()
        preview = _service(constraint).create(_change(constraint), operation=OPERATION)

        self.assertFalse(preview.authorizes_execution)
        self.assertFalse(preview.to_dict()["authorizes_execution"])
        self.assertTrue(preview.to_dict()["fresh_snapshot_revalidation_required"])

    def test_creation_requires_server_owned_constraint_and_policy(self) -> None:
        constraint = _constraint()
        different = _constraint(maximum="6")
        service = _service(constraint)

        with self.assertRaises(ChangePreviewError) as mismatch:
            service.create(_change(different), operation=OPERATION)
        self.assertIs(mismatch.exception.code, ChangePreviewErrorCode.CONSTRAINT_MISMATCH)

        with self.assertRaises(ChangePreviewError) as operation:
            service.create(_change(constraint), operation="schematic.parameter.unknown")
        self.assertIs(operation.exception.code, ChangePreviewErrorCode.OPERATION_NOT_ALLOWED)

    def test_non_mutating_or_non_preview_policy_is_rejected(self) -> None:
        constraint = _constraint()
        policy = OperationPolicy(
            operation="schematic.parameter.inspect",
            risk_class=DesignRiskClass.READ,
            target_kind=PolicyTargetKind.PARAMETER,
            required_preconditions=frozenset(),
            preview_required=False,
            save_required=False,
            confirmation_required=False,
            audit_fields=(
                PolicyAuditField.REQUEST_ID,
                PolicyAuditField.OPERATION,
                PolicyAuditField.RISK_CLASS,
                PolicyAuditField.TARGET,
                PolicyAuditField.OUTCOME,
            ),
        )
        service = _service(constraint, DesignPolicyHook((policy,)))

        with self.assertRaises(ChangePreviewError) as captured:
            service.create(_change(constraint), operation=policy.operation)
        self.assertIs(captured.exception.code, ChangePreviewErrorCode.POLICY_NOT_PREVIEWABLE)

    def test_forged_read_only_validated_change_is_rejected(self) -> None:
        constraint = _constraint(writable=False)
        registry = ParameterConstraintRegistry((constraint,))
        state = ParameterValidator(registry).inspect(_snapshot(), constraint.name)

        with self.assertRaisesRegex(ValueError, "writable"):
            ValidatedParameterChange(
                state,
                NormalizedParameterValue(ParameterValueKind.DECIMAL, "2.5", "V"),
            )

    def test_fresh_revalidation_rejects_changed_value_or_master_identity(self) -> None:
        constraint = _constraint()
        service = _service(constraint)
        preview = service.create(_change(constraint), operation=OPERATION)

        with self.assertRaises(ChangePreviewError) as changed_value:
            service.revalidate(preview, _snapshot("2 V"))
        self.assertIs(changed_value.exception.code, ChangePreviewErrorCode.STALE_PREVIEW)

        changed_definition = CatalogReference("/workspace", "ads_sources", "V_Pulse", "symbol")
        with self.assertRaises(ChangePreviewError) as changed_master:
            service.revalidate(preview, _snapshot(definition=changed_definition))
        self.assertIs(changed_master.exception.code, ChangePreviewErrorCode.STALE_PREVIEW)

    def test_fresh_revalidation_rejects_constraint_or_policy_drift(self) -> None:
        constraint = _constraint()
        preview = _service(constraint).create(_change(constraint), operation=OPERATION)

        with self.assertRaises(ChangePreviewError) as changed_constraint:
            _service(_constraint(maximum="6")).revalidate(preview, _snapshot())
        self.assertIs(changed_constraint.exception.code, ChangePreviewErrorCode.CONSTRAINT_MISMATCH)

        changed_policy = replace(
            DEFAULT_DESIGN_POLICY[OPERATION],
            audit_fields=tuple(reversed(DEFAULT_DESIGN_POLICY[OPERATION].audit_fields)),
        )
        with self.assertRaises(ChangePreviewError) as changed_policy_result:
            _service(constraint, DesignPolicyHook((changed_policy,))).revalidate(preview, _snapshot())
        self.assertIs(changed_policy_result.exception.code, ChangePreviewErrorCode.POLICY_MISMATCH)

    def test_equivalent_normalized_spelling_is_temporarily_accepted(self) -> None:
        constraint = _constraint()
        service = _service(constraint)
        preview = service.create(_change(constraint), operation=OPERATION)

        refreshed = service.revalidate(preview, _snapshot("1 V"))

        self.assertEqual(refreshed.state.current, preview.current)
        self.assertEqual(refreshed.proposed, preview.proposed)

    def test_public_preview_constructor_rejects_digest_tampering(self) -> None:
        constraint = _constraint()
        preview = _service(constraint).create(_change(constraint), operation=OPERATION)

        with self.assertRaises(ValueError):
            replace(preview, expected_current_fingerprint="0" * 64)


if __name__ == "__main__":
    unittest.main()
