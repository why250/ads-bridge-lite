"""Unit tests for exact M4 parameter target and value validation."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from decimal import Overflow, Underflow, localcontext
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.parameter_validation import (  # noqa: E402
    PARAMETER_CHANGE_SCHEMA,
    PARAMETER_STATE_SCHEMA,
    NormalizedParameterValue,
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterState,
    ParameterTarget,
    ParameterValidationError,
    ParameterValidationErrorCode,
    ParameterValidator,
    ParameterValueKind,
    UnitConversion,
    ValidatedParameterChange,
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


def _snapshot(value: str | None = "1000 mV", *, target: CatalogReference = VIEW) -> SchematicSnapshot:
    return SchematicSnapshot(
        target=target,
        include_parameter_values=value is not None,
        instances=(
            InstanceSnapshot(
                name="SRC1",
                definition=DEFINITION,
                parameter_count=1,
                instance_pin_count=0,
            ),
        ),
        nets=(),
        pins=(),
        parameters=(ParameterSnapshot(ParameterOwnerKind.INSTANCE, "SRC1", "Vdc", value),),
    )


def _decimal_constraint(**changes: object) -> ParameterConstraint:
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


def _validator(constraint: ParameterConstraint) -> ParameterValidator:
    return ParameterValidator(ParameterConstraintRegistry((constraint,)))


def _error_code(call: object) -> ParameterValidationErrorCode:
    if not callable(call):
        raise TypeError("test call must be callable")
    with unittest.TestCase().assertRaises(ParameterValidationError) as captured:
        call()
    return captured.exception.code


class ParameterValidationTests(unittest.TestCase):
    """Verify exact identity, normalization, bounds, and CAS fingerprints."""

    def test_decimal_current_and_proposal_normalize_to_one_canonical_unit(self) -> None:
        constraint = _decimal_constraint()
        validator = _validator(constraint)

        state = validator.inspect(_snapshot(), constraint.name)
        change = validator.validate_change(
            _snapshot(),
            constraint.name,
            "2.5 V",
            expected_current_fingerprint=state.fingerprint,
        )

        self.assertEqual(state.current.to_dict(), {"kind": "decimal", "value": "1", "unit": "V"})
        self.assertEqual(state.to_dict()["schema"], PARAMETER_STATE_SCHEMA)
        self.assertEqual(
            change.to_dict(),
            {
                "schema": PARAMETER_CHANGE_SCHEMA,
                "constraint_name": "fixture.src1.vdc",
                "constraint_provenance": "ads2025-test-fixture/1",
                "target": TARGET.to_dict(),
                "current": {"kind": "decimal", "value": "1", "unit": "V"},
                "proposed": {"kind": "decimal", "value": "2.5", "unit": "V"},
                "expected_current_fingerprint": state.fingerprint,
            },
        )
        self.assertRegex(state.fingerprint, r"^[0-9a-f]{64}$")

    def test_target_view_instance_parameter_and_value_presence_are_exact(self) -> None:
        constraint = _decimal_constraint()
        validator = _validator(constraint)
        wrong_view = CatalogReference("/workspace", "Library", "Other", "schematic")
        missing_instance = replace(
            constraint, name="fixture.missing.instance", target=ParameterTarget(VIEW, "SRC2", "Vdc", DEFINITION)
        )
        missing_parameter = replace(
            constraint, name="fixture.missing.parameter", target=ParameterTarget(VIEW, "SRC1", "Vac", DEFINITION)
        )
        changed_definition = CatalogReference("/workspace", "ads_sources", "V_Pulse", "symbol")
        wrong_master = replace(
            constraint,
            name="fixture.wrong.master",
            target=ParameterTarget(VIEW, "SRC1", "Vdc", changed_definition),
        )

        self.assertIs(
            _error_code(lambda: validator.inspect(_snapshot(target=wrong_view), constraint.name)),
            ParameterValidationErrorCode.TARGET_MISMATCH,
        )
        self.assertIs(
            _error_code(lambda: _validator(missing_instance).inspect(_snapshot(), missing_instance.name)),
            ParameterValidationErrorCode.TARGET_NOT_FOUND,
        )
        self.assertIs(
            _error_code(lambda: _validator(missing_parameter).inspect(_snapshot(), missing_parameter.name)),
            ParameterValidationErrorCode.PARAMETER_NOT_FOUND,
        )
        self.assertIs(
            _error_code(lambda: _validator(wrong_master).inspect(_snapshot(), wrong_master.name)),
            ParameterValidationErrorCode.TARGET_MISMATCH,
        )
        self.assertIs(
            _error_code(lambda: validator.inspect(_snapshot(None), constraint.name)),
            ParameterValidationErrorCode.PARAMETER_VALUE_UNAVAILABLE,
        )

    def test_fingerprint_binds_target_current_value_and_complete_constraint(self) -> None:
        constraint = _decimal_constraint()
        validator = _validator(constraint)
        state = validator.inspect(_snapshot(), constraint.name)
        changed_constraint = _decimal_constraint(maximum="6")
        changed_range = _validator(changed_constraint).inspect(_snapshot(), changed_constraint.name)
        changed_value = validator.inspect(_snapshot("2000 mV"), constraint.name)
        equivalent_value = validator.inspect(_snapshot("1 V"), constraint.name)

        self.assertNotEqual(state.fingerprint, changed_range.fingerprint)
        self.assertNotEqual(state.fingerprint, changed_value.fingerprint)
        self.assertEqual(state.fingerprint, equivalent_value.fingerprint)
        self.assertEqual(state.current, equivalent_value.current)
        self.assertIs(
            _error_code(
                lambda: validator.validate_change(
                    _snapshot("2000 mV"),
                    constraint.name,
                    "3 V",
                    expected_current_fingerprint=state.fingerprint,
                )
            ),
            ParameterValidationErrorCode.FINGERPRINT_MISMATCH,
        )

    def test_type_unit_range_and_read_only_fail_closed(self) -> None:
        constraint = _decimal_constraint()
        validator = _validator(constraint)
        state = validator.inspect(_snapshot(), constraint.name)
        cases = (
            (None, ParameterValidationErrorCode.TYPE_MISMATCH),
            (1.5, ParameterValidationErrorCode.TYPE_MISMATCH),
            ("1 A", ParameterValidationErrorCode.UNIT_NOT_ALLOWED),
            ("1", ParameterValidationErrorCode.UNIT_NOT_ALLOWED),
            ("6 V", ParameterValidationErrorCode.VALUE_OUT_OF_RANGE),
        )
        for proposed, code in cases:
            with self.subTest(proposed=proposed):
                self.assertIs(
                    _error_code(
                        lambda value=proposed: validator.validate_change(
                            _snapshot(),
                            constraint.name,
                            value,
                            expected_current_fingerprint=state.fingerprint,
                        )
                    ),
                    code,
                )

        read_only = replace(constraint, writable=False)
        read_only_validator = _validator(read_only)
        read_only_state = read_only_validator.inspect(_snapshot(), read_only.name)
        self.assertIs(
            _error_code(
                lambda: read_only_validator.validate_change(
                    _snapshot(),
                    read_only.name,
                    "2 V",
                    expected_current_fingerprint=read_only_state.fingerprint,
                )
            ),
            ParameterValidationErrorCode.PARAMETER_READ_ONLY,
        )

    def test_boolean_integer_enum_and_text_are_explicit_and_case_sensitive(self) -> None:
        cases = (
            (
                ParameterConstraint(
                    name="fixture.bool",
                    provenance="ads2025-test-fixture/1",
                    target=TARGET,
                    value_kind=ParameterValueKind.BOOLEAN,
                    writable=True,
                    boolean_values=("yes", "no"),
                ),
                "yes",
                False,
                {"kind": "boolean", "value": False, "unit": None},
            ),
            (
                ParameterConstraint(
                    name="fixture.integer",
                    provenance="ads2025-test-fixture/1",
                    target=TARGET,
                    value_kind=ParameterValueKind.INTEGER,
                    writable=True,
                    minimum="0",
                    maximum="3",
                ),
                "1",
                2,
                {"kind": "integer", "value": 2, "unit": None},
            ),
            (
                ParameterConstraint(
                    name="fixture.enum",
                    provenance="ads2025-test-fixture/1",
                    target=TARGET,
                    value_kind=ParameterValueKind.ENUM,
                    writable=True,
                    enum_values=("Auto", "Manual"),
                ),
                "Auto",
                "Manual",
                {"kind": "enum", "value": "Manual", "unit": None},
            ),
            (
                ParameterConstraint(
                    name="fixture.text",
                    provenance="ads2025-test-fixture/1",
                    target=TARGET,
                    value_kind=ParameterValueKind.TEXT,
                    writable=True,
                    max_text_codepoints=8,
                ),
                "old",
                "new",
                {"kind": "text", "value": "new", "unit": None},
            ),
        )
        for constraint, current, proposed, expected in cases:
            with self.subTest(kind=constraint.value_kind):
                validator = _validator(constraint)
                state = validator.inspect(_snapshot(current), constraint.name)
                change = validator.validate_change(
                    _snapshot(current),
                    constraint.name,
                    proposed,
                    expected_current_fingerprint=state.fingerprint,
                )
                self.assertEqual(change.proposed.to_dict(), expected)

        enum_constraint = cases[2][0]
        enum_validator = _validator(enum_constraint)
        enum_state = enum_validator.inspect(_snapshot("Auto"), enum_constraint.name)
        self.assertIs(
            _error_code(
                lambda: enum_validator.validate_change(
                    _snapshot("Auto"),
                    enum_constraint.name,
                    "manual",
                    expected_current_fingerprint=enum_state.fingerprint,
                )
            ),
            ParameterValidationErrorCode.ENUM_NOT_ALLOWED,
        )

        text_constraint = cases[3][0]
        text_validator = _validator(text_constraint)
        empty_state = text_validator.inspect(_snapshot(""), text_constraint.name)
        empty_change = text_validator.validate_change(
            _snapshot(""),
            text_constraint.name,
            "",
            expected_current_fingerprint=empty_state.fingerprint,
        )
        self.assertEqual(empty_change.proposed.value, "")

    def test_constraint_construction_rejects_ambiguous_domains(self) -> None:
        with self.assertRaisesRegex(ValueError, "schematic"):
            ParameterTarget(
                CatalogReference("/workspace", "Library", "Cell", "layout"),
                "I1",
                "P",
                DEFINITION,
            )
        with self.assertRaisesRegex(ValueError, "canonical unit"):
            _decimal_constraint(units=(UnitConversion("mV", "0.001"),))
        with self.assertRaisesRegex(ValueError, "exactly one"):
            _decimal_constraint(units=(UnitConversion("V", "2"), UnitConversion("mV", "0.001")))
        with self.assertRaisesRegex(ValueError, "minimum"):
            _decimal_constraint(minimum="6", maximum="5")
        with self.assertRaisesRegex(ValueError, "enum"):
            ParameterConstraint(
                "fixture.enum",
                "ads2025-test-fixture/1",
                TARGET,
                ParameterValueKind.ENUM,
                True,
            )
        with self.assertRaisesRegex(ValueError, "boolean"):
            ParameterConstraint(
                "fixture.bool",
                "ads2025-test-fixture/1",
                TARGET,
                ParameterValueKind.BOOLEAN,
                True,
            )
        with self.assertRaisesRegex(ValueError, "only decimal"):
            ParameterConstraint(
                "fixture.integer",
                "ads2025-test-fixture/1",
                TARGET,
                ParameterValueKind.INTEGER,
                True,
                canonical_unit="V",
                units=(UnitConversion("V", "1"),),
            )

    def test_extreme_integer_decimal_and_conversion_are_bounded_without_rounding(self) -> None:
        precise = _decimal_constraint(maximum=None)
        validator = _validator(precise)
        precise_state = validator.inspect(_snapshot(), precise.name)

        change = validator.validate_change(
            _snapshot(),
            precise.name,
            "1.123456789012345678901234567890123456789 V",
            expected_current_fingerprint=precise_state.fingerprint,
        )

        self.assertEqual(change.proposed.value, "1.123456789012345678901234567890123456789")
        for proposed in ("1e5000 V", "1e1000000 V", "1e-1000000 mV", 10**5000):
            with self.subTest(type=type(proposed).__name__):
                self.assertIs(
                    _error_code(
                        lambda value=proposed: validator.validate_change(
                            _snapshot(),
                            precise.name,
                            value,
                            expected_current_fingerprint=precise_state.fingerprint,
                        )
                    ),
                    ParameterValidationErrorCode.TYPE_MISMATCH,
                )

        with localcontext() as context:
            context.prec = 2
            context.Emax = 9
            context.Emin = -9
            context.traps[Overflow] = True
            context.traps[Underflow] = True
            repeated = validator.validate_change(
                _snapshot(),
                precise.name,
                "1.123456789012345678901234567890123456789 V",
                expected_current_fingerprint=precise_state.fingerprint,
            )
        self.assertEqual(repeated.proposed, change.proposed)

    def test_registry_is_server_owned_bounded_and_default_deny(self) -> None:
        constraint = _decimal_constraint()
        registry = ParameterConstraintRegistry((constraint,))
        validator = ParameterValidator(registry)

        self.assertEqual(tuple(registry), (constraint.name,))
        self.assertIs(
            _error_code(lambda: validator.inspect(_snapshot(), "fixture.not.allowlisted")),
            ParameterValidationErrorCode.CONSTRAINT_NOT_ALLOWED,
        )
        with self.assertRaisesRegex(ValueError, "duplicate parameter constraint name"):
            ParameterConstraintRegistry((constraint, constraint))
        with self.assertRaisesRegex(ValueError, "duplicate parameter constraint target"):
            ParameterConstraintRegistry((constraint, replace(constraint, name="fixture.same.target")))

    def test_public_results_revalidate_invariants_but_are_not_authorization_tokens(self) -> None:
        constraint = _decimal_constraint()
        state = _validator(constraint).inspect(_snapshot(), constraint.name)

        with self.assertRaisesRegex(ValueError, "fingerprint"):
            ParameterState(constraint, state.current, "0" * 64)
        with self.assertRaisesRegex(ValueError, "canonical"):
            NormalizedParameterValue(ParameterValueKind.DECIMAL, "01", "V")
        with self.assertRaises(ParameterValidationError) as out_of_range:
            ParameterState(
                constraint,
                NormalizedParameterValue(ParameterValueKind.DECIMAL, "6", "V"),
                "0" * 64,
            )
        self.assertIs(out_of_range.exception.code, ParameterValidationErrorCode.VALUE_OUT_OF_RANGE)

        read_only = replace(constraint, writable=False)
        read_only_state = _validator(read_only).inspect(_snapshot(), read_only.name)
        with self.assertRaisesRegex(ValueError, "writable"):
            ValidatedParameterChange(
                read_only_state,
                NormalizedParameterValue(ParameterValueKind.DECIMAL, "2", "V"),
            )

        enum_constraint = ParameterConstraint(
            name="fixture.enum",
            provenance="ads2025-test-fixture/1",
            target=TARGET,
            value_kind=ParameterValueKind.ENUM,
            writable=True,
            enum_values=("Auto", "Manual"),
        )
        enum_state = _validator(enum_constraint).inspect(_snapshot("Auto"), enum_constraint.name)
        forged_proposal = NormalizedParameterValue(ParameterValueKind.ENUM, "Forbidden", None)
        with self.assertRaisesRegex(ValueError, "enum"):
            ValidatedParameterChange(enum_state, forged_proposal)


if __name__ == "__main__":
    unittest.main()
