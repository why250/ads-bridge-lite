"""Exact target and value validation for one bounded ADS parameter change."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from decimal import Context, Decimal, DecimalException, InvalidOperation, localcontext
from enum import StrEnum
from types import MappingProxyType
from typing import Final, cast

from ads_bridge._json import JSONValue
from ads_bridge.catalog import CatalogLevel, CatalogReference
from ads_bridge.schematic import ParameterOwnerKind, ParameterSnapshot, SchematicSnapshot

PARAMETER_STATE_SCHEMA: Final = "ads-bridge-parameter-state/1"
PARAMETER_CHANGE_SCHEMA: Final = "ads-bridge-validated-parameter-change/1"
MAX_PARAMETER_NAME_CODEPOINTS: Final = 512
MAX_PARAMETER_VALUE_CODEPOINTS: Final = 4_096
MAX_PARAMETER_UNITS: Final = 32
MAX_PARAMETER_ENUM_VALUES: Final = 256
_CONSTRAINT_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")
_SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")
_DECIMAL_PATTERN: Final = re.compile(
    r"^(?P<number>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"(?: (?P<unit>[^\s]+))?$"
)


class ParameterValueKind(StrEnum):
    """Allowed scalar type for one explicitly constrained parameter."""

    BOOLEAN = "boolean"
    INTEGER = "integer"
    DECIMAL = "decimal"
    ENUM = "enum"
    TEXT = "text"


class ParameterValidationErrorCode(StrEnum):
    """Stable reason an exact parameter change was rejected."""

    TARGET_MISMATCH = "target_mismatch"
    CONSTRAINT_NOT_ALLOWED = "constraint_not_allowed"
    TARGET_NOT_FOUND = "target_not_found"
    PARAMETER_NOT_FOUND = "parameter_not_found"
    PARAMETER_VALUE_UNAVAILABLE = "parameter_value_unavailable"
    PARAMETER_READ_ONLY = "parameter_read_only"
    FINGERPRINT_MISMATCH = "fingerprint_mismatch"
    TYPE_MISMATCH = "type_mismatch"
    UNIT_NOT_ALLOWED = "unit_not_allowed"
    VALUE_OUT_OF_RANGE = "value_out_of_range"
    ENUM_NOT_ALLOWED = "enum_not_allowed"


class ParameterValidationError(RuntimeError):
    """A parameter proposal failed without retaining ADS objects or raw values."""

    def __init__(self, code: ParameterValidationErrorCode, safe_message: str) -> None:
        """Store one stable code and bounded non-secret message."""

        if not isinstance(code, ParameterValidationErrorCode):
            raise TypeError("parameter validation error code must be a ParameterValidationErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("parameter validation error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


def _bounded_text(value: object, *, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum:
        raise ValueError(f"{field} must be a non-empty bounded string")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError(f"{field} must not contain control characters")
    return value


def _decimal(value: object, *, field: str) -> Decimal:
    if not isinstance(value, str) or not value or len(value) > MAX_PARAMETER_VALUE_CODEPOINTS:
        raise ValueError(f"{field} must be a bounded decimal string")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{field} must be a finite decimal string") from exc
    if not parsed.is_finite():
        raise ValueError(f"{field} must be a finite decimal string")
    _require_bounded_decimal(parsed, field=field)
    return parsed


def _require_bounded_decimal(value: Decimal, *, field: str) -> None:
    digits = len(value.as_tuple().digits)
    adjusted = value.adjusted() if not value.is_zero() else 0
    if digits > MAX_PARAMETER_VALUE_CODEPOINTS or not (
        -MAX_PARAMETER_VALUE_CODEPOINTS <= adjusted <= MAX_PARAMETER_VALUE_CODEPOINTS
    ):
        raise ValueError(f"{field} exceeds the decimal precision or exponent bound")


def _canonical_decimal(value: Decimal, *, field: str = "decimal") -> str:
    _require_bounded_decimal(value, field=field)
    if value.is_zero():
        return "0"
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if len(rendered) > MAX_PARAMETER_VALUE_CODEPOINTS:
        raise ValueError(f"{field} exceeds the normalized decimal bound")
    return rendered


def _multiply_exact(left: Decimal, right: Decimal) -> Decimal:
    _require_bounded_decimal(left, field="parameter value")
    _require_bounded_decimal(right, field="unit multiplier")
    precision = len(left.as_tuple().digits) + len(right.as_tuple().digits) + 2
    exact_context = Context(
        prec=max(precision, 2),
        Emax=MAX_PARAMETER_VALUE_CODEPOINTS * 3,
        Emin=-(MAX_PARAMETER_VALUE_CODEPOINTS * 3),
        clamp=0,
        traps=[],
    )
    with localcontext(exact_context):
        result = left * right
    _require_bounded_decimal(result, field="converted parameter value")
    return result


def _bounded_integer_text(value: int, *, error_message: str) -> str:
    if value.bit_length() > MAX_PARAMETER_VALUE_CODEPOINTS * 3:
        raise ValueError(error_message)
    rendered = str(value)
    if len(rendered.removeprefix("-").removeprefix("+")) > MAX_PARAMETER_VALUE_CODEPOINTS:
        raise ValueError(error_message)
    return rendered


@dataclass(frozen=True)
class ParameterTarget:
    """Exact case-sensitive view, instance, and parameter identity."""

    view: CatalogReference
    instance: str
    parameter: str
    instance_definition: CatalogReference

    def __post_init__(self) -> None:
        """Require a complete schematic-view and bounded child identity."""

        if not isinstance(self.view, CatalogReference) or self.view.level is not CatalogLevel.VIEW:
            raise ValueError("parameter target view must be an exact view reference")
        if self.view.view != "schematic":
            raise ValueError("parameter target must identify an exact schematic view")
        if (
            not isinstance(self.instance_definition, CatalogReference)
            or self.instance_definition.level is not CatalogLevel.VIEW
            or self.instance_definition.workspace_path != self.view.workspace_path
        ):
            raise ValueError("parameter target instance_definition must be an exact same-workspace view")
        object.__setattr__(
            self,
            "instance",
            _bounded_text(self.instance, field="target.instance", maximum=MAX_PARAMETER_NAME_CODEPOINTS),
        )
        object.__setattr__(
            self,
            "parameter",
            _bounded_text(self.parameter, field="target.parameter", maximum=MAX_PARAMETER_NAME_CODEPOINTS),
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the exact transport-safe target identity."""

        return {
            "view": self.view.to_dict(),
            "instance": self.instance,
            "parameter": self.parameter,
            "instance_definition": self.instance_definition.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ParameterTarget:
        """Parse one exact transport target without inferring any identity."""

        if set(value) != {"view", "instance", "parameter", "instance_definition"}:
            raise ValueError("parameter target fields do not match the fixed schema")
        view = value["view"]
        instance = value["instance"]
        parameter = value["parameter"]
        instance_definition = value["instance_definition"]
        if not isinstance(view, Mapping) or not isinstance(instance_definition, Mapping):
            raise ValueError("parameter target references must be objects")
        if not isinstance(instance, str) or not isinstance(parameter, str):
            raise ValueError("parameter target child identities must be strings")
        return cls(
            view=CatalogReference.from_dict(view),
            instance=instance,
            parameter=parameter,
            instance_definition=CatalogReference.from_dict(instance_definition),
        )


@dataclass(frozen=True)
class UnitConversion:
    """Case-sensitive input unit and exact multiplier into a canonical unit."""

    unit: str
    multiplier: str

    def __post_init__(self) -> None:
        """Validate a bounded unit token and positive finite multiplier."""

        unit = _bounded_text(self.unit, field="unit.unit", maximum=128)
        if any(character.isspace() for character in unit):
            raise ValueError("unit.unit must not contain whitespace")
        multiplier = _decimal(self.multiplier, field="unit.multiplier")
        if multiplier <= 0:
            raise ValueError("unit.multiplier must be positive")
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "multiplier", _canonical_decimal(multiplier))


@dataclass(frozen=True)
class ParameterConstraint:
    """Exact allowlist rule for one parameter target and value domain."""

    name: str
    provenance: str
    target: ParameterTarget
    value_kind: ParameterValueKind
    writable: bool
    canonical_unit: str | None = None
    units: tuple[UnitConversion, ...] = ()
    minimum: str | None = None
    maximum: str | None = None
    enum_values: tuple[str, ...] = ()
    boolean_values: tuple[str, ...] = ()
    max_text_codepoints: int = MAX_PARAMETER_VALUE_CODEPOINTS

    def __post_init__(self) -> None:
        """Reject generic, ambiguous, or internally inconsistent constraints."""

        if (
            not isinstance(self.name, str)
            or len(self.name) > 128
            or _CONSTRAINT_NAME_PATTERN.fullmatch(self.name) is None
        ):
            raise ValueError("constraint name must use bounded lowercase dotted identifier form")
        object.__setattr__(
            self,
            "provenance",
            _bounded_text(self.provenance, field="constraint.provenance", maximum=512),
        )
        if not isinstance(self.target, ParameterTarget):
            raise TypeError("constraint target must be a ParameterTarget")
        if not isinstance(self.value_kind, ParameterValueKind):
            raise TypeError("constraint value_kind must be a ParameterValueKind")
        if type(self.writable) is not bool:
            raise TypeError("constraint writable must be a boolean")
        if (
            type(self.max_text_codepoints) is not int
            or not 1 <= self.max_text_codepoints <= MAX_PARAMETER_VALUE_CODEPOINTS
        ):
            raise ValueError("constraint max_text_codepoints is outside the allowed bounds")
        if not isinstance(self.units, tuple) or not all(isinstance(item, UnitConversion) for item in self.units):
            raise TypeError("constraint units must be a tuple of UnitConversion values")
        if len(self.units) > MAX_PARAMETER_UNITS or len({item.unit for item in self.units}) != len(self.units):
            raise ValueError("constraint units must be bounded and unique")
        if not isinstance(self.enum_values, tuple) or not all(isinstance(item, str) for item in self.enum_values):
            raise TypeError("constraint enum_values must be a tuple of strings")
        if len(self.enum_values) > MAX_PARAMETER_ENUM_VALUES or len(set(self.enum_values)) != len(self.enum_values):
            raise ValueError("constraint enum_values must be bounded and unique")
        if not isinstance(self.boolean_values, tuple) or not all(isinstance(item, str) for item in self.boolean_values):
            raise TypeError("constraint boolean_values must be a tuple of strings")

        numeric = self.value_kind in {ParameterValueKind.INTEGER, ParameterValueKind.DECIMAL}
        if self.canonical_unit is None:
            if self.units:
                raise ValueError("unit conversions require a canonical unit")
        else:
            canonical_unit = _bounded_text(self.canonical_unit, field="constraint.canonical_unit", maximum=128)
            if self.value_kind is not ParameterValueKind.DECIMAL:
                raise ValueError("only decimal constraints may declare units")
            if canonical_unit not in {item.unit for item in self.units}:
                raise ValueError("constraint units must include the canonical unit")
            canonical = next(item for item in self.units if item.unit == canonical_unit)
            if canonical.multiplier != "1":
                raise ValueError("canonical unit multiplier must be exactly one")
            object.__setattr__(self, "canonical_unit", canonical_unit)

        minimum = None if self.minimum is None else _decimal(self.minimum, field="constraint.minimum")
        maximum = None if self.maximum is None else _decimal(self.maximum, field="constraint.maximum")
        if not numeric and (minimum is not None or maximum is not None):
            raise ValueError("only numeric constraints may declare a range")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("constraint minimum must not exceed maximum")
        if self.value_kind is ParameterValueKind.INTEGER and any(
            value is not None and value != value.to_integral_value() for value in (minimum, maximum)
        ):
            raise ValueError("integer constraint bounds must be integral")
        object.__setattr__(self, "minimum", None if minimum is None else _canonical_decimal(minimum))
        object.__setattr__(self, "maximum", None if maximum is None else _canonical_decimal(maximum))

        if self.value_kind is ParameterValueKind.ENUM:
            if not self.enum_values:
                raise ValueError("enum constraints require at least one allowed value")
            for value in self.enum_values:
                _bounded_text(value, field="constraint.enum_values[]", maximum=self.max_text_codepoints)
        elif self.enum_values:
            raise ValueError("only enum constraints may declare enum_values")
        if self.value_kind is ParameterValueKind.BOOLEAN:
            if len(self.boolean_values) != 2 or self.boolean_values[0] == self.boolean_values[1]:
                raise ValueError("boolean constraints require distinct true and false tokens")
            for value in self.boolean_values:
                _bounded_text(value, field="constraint.boolean_values[]", maximum=self.max_text_codepoints)
        elif self.boolean_values:
            raise ValueError("only boolean constraints may declare boolean_values")

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the complete constraint semantics used by state fingerprints."""

        return {
            "name": self.name,
            "provenance": self.provenance,
            "target": self.target.to_dict(),
            "value_kind": self.value_kind.value,
            "writable": self.writable,
            "canonical_unit": self.canonical_unit,
            "units": [{"unit": item.unit, "multiplier": item.multiplier} for item in self.units],
            "minimum": self.minimum,
            "maximum": self.maximum,
            "enum_values": list(self.enum_values),
            "boolean_values": list(self.boolean_values),
            "max_text_codepoints": self.max_text_codepoints,
        }


class ParameterConstraintRegistry(Mapping[str, ParameterConstraint]):
    """Immutable server-owned allowlist of exact parameter constraints."""

    def __init__(self, constraints: Iterable[ParameterConstraint]) -> None:
        """Freeze exact constraints and reject duplicate names or targets."""

        indexed: dict[str, ParameterConstraint] = {}
        targets: set[ParameterTarget] = set()
        for constraint in constraints:
            if not isinstance(constraint, ParameterConstraint):
                raise TypeError("constraint registry entries must be ParameterConstraint instances")
            if constraint.name in indexed:
                raise ValueError(f"duplicate parameter constraint name: {constraint.name}")
            if constraint.target in targets:
                raise ValueError("duplicate parameter constraint target")
            indexed[constraint.name] = constraint
            targets.add(constraint.target)
        self._constraints: Mapping[str, ParameterConstraint] = MappingProxyType(indexed)

    def __getitem__(self, name: str) -> ParameterConstraint:
        """Return one exact allowlisted constraint by name."""

        return self._constraints[name]

    def __iter__(self) -> Iterator[str]:
        """Iterate constraint names in declaration order."""

        return iter(self._constraints)

    def __len__(self) -> int:
        """Return the number of allowlisted constraints."""

        return len(self._constraints)


@dataclass(frozen=True)
class NormalizedParameterValue:
    """Canonical scalar value produced only after constraint validation."""

    kind: ParameterValueKind
    value: bool | int | str
    unit: str | None

    def __post_init__(self) -> None:
        """Validate the stable JSON-safe normalized representation."""

        if not isinstance(self.kind, ParameterValueKind):
            raise TypeError("normalized value kind must be a ParameterValueKind")
        if self.kind is ParameterValueKind.BOOLEAN:
            valid_value = type(self.value) is bool
        elif self.kind is ParameterValueKind.INTEGER:
            valid_value = type(self.value) is int
        else:
            valid_value = isinstance(self.value, str)
        if not valid_value:
            raise TypeError("normalized value does not match its kind")
        if type(self.value) is int:
            _bounded_integer_text(self.value, error_message="normalized integer exceeds the value bound")
        if isinstance(self.value, str):
            if len(self.value) > MAX_PARAMETER_VALUE_CODEPOINTS or any(
                ord(character) < 32 or ord(character) == 127 for character in self.value
            ):
                raise ValueError("normalized.value must be a bounded string without control characters")
            if self.kind is not ParameterValueKind.TEXT and not self.value:
                raise ValueError("normalized non-text values must not be empty")
            if self.kind is ParameterValueKind.DECIMAL:
                parsed = _decimal(self.value, field="normalized decimal value")
                if _canonical_decimal(parsed, field="normalized decimal value") != self.value:
                    raise ValueError("normalized decimal value is not canonical")
        if self.unit is not None:
            _bounded_text(self.unit, field="normalized.unit", maximum=128)
        if self.kind is not ParameterValueKind.DECIMAL and self.unit is not None:
            raise ValueError("only normalized decimal values may carry a unit")

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a stable normalized value object."""

        return {"kind": self.kind.value, "value": self.value, "unit": self.unit}

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> NormalizedParameterValue:
        """Parse one exact normalized scalar returned by the Bridge."""

        if set(value) != {"kind", "value", "unit"}:
            raise ValueError("normalized parameter fields do not match the fixed schema")
        kind_value = value["kind"]
        unit = value["unit"]
        if not isinstance(kind_value, str):
            raise ValueError("normalized parameter kind must be a string")
        if unit is not None and not isinstance(unit, str):
            raise ValueError("normalized parameter unit must be a string or null")
        try:
            kind = ParameterValueKind(kind_value)
        except ValueError as exc:
            raise ValueError("normalized parameter kind is unsupported") from exc
        scalar = value["value"]
        if type(scalar) not in {bool, int, str}:
            raise ValueError("normalized parameter value must be a scalar")
        return cls(kind=kind, value=cast(bool | int | str, scalar), unit=unit)


@dataclass(frozen=True)
class ParameterState:
    """Validated current value and its exact target-bound fingerprint."""

    constraint: ParameterConstraint
    current: NormalizedParameterValue
    fingerprint: str

    def __post_init__(self) -> None:
        """Validate an immutable current-state result."""

        if not isinstance(self.constraint, ParameterConstraint) or not isinstance(
            self.current, NormalizedParameterValue
        ):
            raise TypeError("state constraint and current value are invalid")
        if not isinstance(self.fingerprint, str) or _SHA256_PATTERN.fullmatch(self.fingerprint) is None:
            raise ValueError("state fingerprint must be a lowercase SHA-256")
        _validate_normalized_value(self.current, self.constraint)
        if self.fingerprint != _parameter_fingerprint(self.constraint, self.current):
            raise ValueError("state fingerprint does not match the complete constraint and current value")

    @property
    def constraint_name(self) -> str:
        """Return the exact server-owned constraint name."""

        return self.constraint.name

    @property
    def target(self) -> ParameterTarget:
        """Return the exact target bound by the server-owned constraint."""

        return self.constraint.target

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable current-state schema."""

        return {
            "schema": PARAMETER_STATE_SCHEMA,
            "constraint_name": self.constraint.name,
            "constraint_provenance": self.constraint.provenance,
            "target": self.target.to_dict(),
            "current": self.current.to_dict(),
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True)
class ValidatedParameterChange:
    """A normalized proposal bound to one validated current fingerprint."""

    state: ParameterState
    proposed: NormalizedParameterValue

    def __post_init__(self) -> None:
        """Require matching normalized types before later preview/execution stages."""

        if not isinstance(self.state, ParameterState) or not isinstance(self.proposed, NormalizedParameterValue):
            raise TypeError("validated change state and proposed value are invalid")
        if self.state.current.kind is not self.proposed.kind:
            raise ValueError("validated current and proposed value kinds differ")
        if self.proposed.kind is not self.state.constraint.value_kind:
            raise ValueError("validated proposed value does not match the constraint kind")
        if not self.state.constraint.writable:
            raise ValueError("validated changes require a writable server-owned constraint")
        _validate_normalized_value(self.state.current, self.state.constraint)
        _validate_normalized_value(self.proposed, self.state.constraint)

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the stable validated-change schema."""

        return {
            "schema": PARAMETER_CHANGE_SCHEMA,
            "constraint_name": self.state.constraint_name,
            "constraint_provenance": self.state.constraint.provenance,
            "target": self.state.target.to_dict(),
            "current": self.state.current.to_dict(),
            "proposed": self.proposed.to_dict(),
            "expected_current_fingerprint": self.state.fingerprint,
        }


class ParameterValidator:
    """Validate exact snapshot state and proposals without accessing ADS."""

    def __init__(self, registry: ParameterConstraintRegistry) -> None:
        """Bind validation to one immutable server-owned constraint registry."""

        if not isinstance(registry, ParameterConstraintRegistry):
            raise TypeError("parameter validator requires a ParameterConstraintRegistry")
        self._registry = registry

    def _constraint(self, constraint_name: str) -> ParameterConstraint:
        if not isinstance(constraint_name, str):
            raise TypeError("constraint_name must be a string")
        try:
            return self._registry[constraint_name]
        except KeyError:
            raise ParameterValidationError(
                ParameterValidationErrorCode.CONSTRAINT_NOT_ALLOWED,
                "The parameter constraint is not in the server-owned allowlist.",
            ) from None

    def inspect(self, snapshot: SchematicSnapshot, constraint_name: str) -> ParameterState:
        """Resolve one exact parameter and normalize its current snapshot value."""

        if not isinstance(snapshot, SchematicSnapshot):
            raise TypeError("parameter inspection requires a SchematicSnapshot")
        constraint = self._constraint(constraint_name)
        parameter = self._resolve_parameter(snapshot, constraint.target)
        if parameter.value is None:
            raise ParameterValidationError(
                ParameterValidationErrorCode.PARAMETER_VALUE_UNAVAILABLE,
                "The current parameter value was not included in the snapshot.",
            )
        current = self._normalize(parameter.value, constraint)
        fingerprint = _parameter_fingerprint(constraint, current)
        return ParameterState(constraint, current, fingerprint)

    def validate_change(
        self,
        snapshot: SchematicSnapshot,
        constraint_name: str,
        proposed: object,
        *,
        expected_current_fingerprint: str,
    ) -> ValidatedParameterChange:
        """Validate target, current CAS fingerprint, writability, and proposal."""

        if (
            not isinstance(expected_current_fingerprint, str)
            or _SHA256_PATTERN.fullmatch(expected_current_fingerprint) is None
        ):
            raise ValueError("expected_current_fingerprint must be a lowercase SHA-256")
        constraint = self._constraint(constraint_name)
        state = self.inspect(snapshot, constraint_name)
        if state.fingerprint != expected_current_fingerprint:
            raise ParameterValidationError(
                ParameterValidationErrorCode.FINGERPRINT_MISMATCH,
                "The current parameter fingerprint changed before validation.",
            )
        if not constraint.writable:
            raise ParameterValidationError(
                ParameterValidationErrorCode.PARAMETER_READ_ONLY,
                "The exact parameter constraint is read-only.",
            )
        normalized = self._normalize(proposed, constraint)
        return ValidatedParameterChange(state, normalized)

    @staticmethod
    def _resolve_parameter(snapshot: SchematicSnapshot, target: ParameterTarget) -> ParameterSnapshot:
        if snapshot.target != target.view:
            raise ParameterValidationError(
                ParameterValidationErrorCode.TARGET_MISMATCH,
                "The snapshot view does not match the exact parameter target.",
            )
        instance = next((item for item in snapshot.instances if item.name == target.instance), None)
        if instance is None:
            raise ParameterValidationError(
                ParameterValidationErrorCode.TARGET_NOT_FOUND,
                "The exact target instance does not exist in the snapshot.",
            )
        if instance.definition != target.instance_definition:
            raise ParameterValidationError(
                ParameterValidationErrorCode.TARGET_MISMATCH,
                "The target instance master identity changed.",
            )
        matches = tuple(
            parameter
            for parameter in snapshot.parameters
            if parameter.owner_kind is ParameterOwnerKind.INSTANCE
            and parameter.owner == target.instance
            and parameter.name == target.parameter
        )
        if len(matches) != 1:
            raise ParameterValidationError(
                ParameterValidationErrorCode.PARAMETER_NOT_FOUND,
                "The exact target parameter does not exist in the snapshot.",
            )
        return matches[0]

    @staticmethod
    def _normalize(value: object, constraint: ParameterConstraint) -> NormalizedParameterValue:
        kind = constraint.value_kind
        if kind is ParameterValueKind.BOOLEAN:
            if type(value) is bool:
                normalized = bool(value)
            elif isinstance(value, str) and value in constraint.boolean_values:
                normalized = value == constraint.boolean_values[0]
            else:
                raise ParameterValidationError(
                    ParameterValidationErrorCode.TYPE_MISMATCH,
                    "The parameter value must be a boolean.",
                )
            return NormalizedParameterValue(kind, normalized, None)
        if kind is ParameterValueKind.INTEGER:
            return ParameterValidator._normalize_integer(value, constraint)
        if kind is ParameterValueKind.DECIMAL:
            return ParameterValidator._normalize_decimal(value, constraint)
        if (
            not isinstance(value, str)
            or len(value) > constraint.max_text_codepoints
            or any(ord(character) < 32 or ord(character) == 127 for character in value)
        ):
            raise ParameterValidationError(
                ParameterValidationErrorCode.TYPE_MISMATCH,
                "The parameter value must be a bounded text string.",
            )
        if kind is ParameterValueKind.ENUM and value not in constraint.enum_values:
            raise ParameterValidationError(
                ParameterValidationErrorCode.ENUM_NOT_ALLOWED,
                "The parameter value is not in the exact allowed enumeration.",
            )
        return NormalizedParameterValue(kind, value, None)

    @staticmethod
    def _normalize_integer(value: object, constraint: ParameterConstraint) -> NormalizedParameterValue:
        if type(value) is int or (
            isinstance(value, str)
            and len(value.removeprefix("-").removeprefix("+")) <= MAX_PARAMETER_VALUE_CODEPOINTS
            and re.fullmatch(r"[+-]?\d+", value) is not None
        ):
            parsed = int(value)
        else:
            raise ParameterValidationError(
                ParameterValidationErrorCode.TYPE_MISMATCH,
                "The parameter value must be an exact integer.",
            )
        try:
            _bounded_integer_text(parsed, error_message="parameter integer exceeds the value bound")
        except ValueError:
            raise ParameterValidationError(
                ParameterValidationErrorCode.TYPE_MISMATCH,
                "The parameter integer exceeds the allowed value bound.",
            ) from None
        ParameterValidator._check_range(Decimal(parsed), constraint)
        return NormalizedParameterValue(ParameterValueKind.INTEGER, parsed, None)

    @staticmethod
    def _normalize_decimal(value: object, constraint: ParameterConstraint) -> NormalizedParameterValue:
        if type(value) is int:
            try:
                number_text = _bounded_integer_text(value, error_message="parameter integer exceeds the value bound")
            except ValueError:
                raise ParameterValidationError(
                    ParameterValidationErrorCode.TYPE_MISMATCH,
                    "The parameter integer exceeds the allowed value bound.",
                ) from None
            unit = None
        elif isinstance(value, str) and len(value) <= MAX_PARAMETER_VALUE_CODEPOINTS:
            match = _DECIMAL_PATTERN.fullmatch(value)
            if match is None:
                raise ParameterValidationError(
                    ParameterValidationErrorCode.TYPE_MISMATCH,
                    "The parameter value must be an exact decimal with an optional unit.",
                )
            number_text = match.group("number")
            unit = match.group("unit")
        else:
            raise ParameterValidationError(
                ParameterValidationErrorCode.TYPE_MISMATCH,
                "The parameter value must be an exact decimal with an optional unit.",
            )
        try:
            numeric = Decimal(number_text)
        except InvalidOperation:
            numeric = Decimal("NaN")
        if not numeric.is_finite():
            raise ParameterValidationError(
                ParameterValidationErrorCode.TYPE_MISMATCH,
                "The parameter value must be a finite decimal.",
            )

        if constraint.canonical_unit is None:
            if unit is not None:
                raise ParameterValidationError(
                    ParameterValidationErrorCode.UNIT_NOT_ALLOWED,
                    "This parameter does not accept a unit.",
                )
            canonical = numeric
        else:
            if unit is None:
                raise ParameterValidationError(
                    ParameterValidationErrorCode.UNIT_NOT_ALLOWED,
                    "This parameter requires an explicit allowed unit.",
                )
            conversion = next((item for item in constraint.units if item.unit == unit), None)
            if conversion is None:
                raise ParameterValidationError(
                    ParameterValidationErrorCode.UNIT_NOT_ALLOWED,
                    "The parameter unit is not in the exact allowed unit set.",
                )
            try:
                canonical = _multiply_exact(numeric, Decimal(conversion.multiplier))
            except (DecimalException, ValueError):
                raise ParameterValidationError(
                    ParameterValidationErrorCode.TYPE_MISMATCH,
                    "The converted parameter value exceeds the allowed numeric bound.",
                ) from None
        ParameterValidator._check_range(canonical, constraint)
        try:
            normalized = _canonical_decimal(canonical, field="parameter value")
        except ValueError:
            raise ParameterValidationError(
                ParameterValidationErrorCode.TYPE_MISMATCH,
                "The parameter value exceeds the allowed numeric bound.",
            ) from None
        return NormalizedParameterValue(
            ParameterValueKind.DECIMAL,
            normalized,
            constraint.canonical_unit,
        )

    @staticmethod
    def _check_range(value: Decimal, constraint: ParameterConstraint) -> None:
        minimum = None if constraint.minimum is None else Decimal(constraint.minimum)
        maximum = None if constraint.maximum is None else Decimal(constraint.maximum)
        if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
            raise ParameterValidationError(
                ParameterValidationErrorCode.VALUE_OUT_OF_RANGE,
                "The parameter value is outside the exact allowed range.",
            )


def _validate_normalized_value(value: NormalizedParameterValue, constraint: ParameterConstraint) -> None:
    if value.kind is not constraint.value_kind:
        raise ValueError("normalized value kind does not match the constraint")
    if value.kind is ParameterValueKind.DECIMAL:
        if value.unit != constraint.canonical_unit or not isinstance(value.value, str):
            raise ValueError("normalized decimal unit does not match the constraint")
        ParameterValidator._check_range(Decimal(value.value), constraint)
    elif value.unit is not None:
        raise ValueError("normalized non-decimal value must not carry a unit")
    if value.kind is ParameterValueKind.INTEGER:
        if type(value.value) is not int:
            raise ValueError("normalized integer value is invalid")
        ParameterValidator._check_range(Decimal(value.value), constraint)
    elif value.kind is ParameterValueKind.ENUM:
        if not isinstance(value.value, str) or value.value not in constraint.enum_values:
            raise ValueError("normalized enum value is outside the constraint")
    elif value.kind is ParameterValueKind.TEXT:
        if not isinstance(value.value, str) or len(value.value) > constraint.max_text_codepoints:
            raise ValueError("normalized text value is outside the constraint")


def _parameter_fingerprint(
    constraint: ParameterConstraint,
    current: NormalizedParameterValue,
) -> str:
    payload = {
        "schema": PARAMETER_STATE_SCHEMA,
        "constraint": constraint.to_dict(),
        "current": current.to_dict(),
    }
    encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "MAX_PARAMETER_ENUM_VALUES",
    "MAX_PARAMETER_NAME_CODEPOINTS",
    "MAX_PARAMETER_UNITS",
    "MAX_PARAMETER_VALUE_CODEPOINTS",
    "PARAMETER_CHANGE_SCHEMA",
    "PARAMETER_STATE_SCHEMA",
    "NormalizedParameterValue",
    "ParameterConstraint",
    "ParameterConstraintRegistry",
    "ParameterState",
    "ParameterTarget",
    "ParameterValidationError",
    "ParameterValidationErrorCode",
    "ParameterValidator",
    "ParameterValueKind",
    "UnitConversion",
    "ValidatedParameterChange",
]
