"""Small strict schemas for validating bounded protocol objects."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol
from uuid import UUID


class SchemaValidationError(ValueError):
    """A value failed a schema without retaining the rejected value."""

    def __init__(self, path: str, message: str) -> None:
        """Initialize a validation error with a safe structural path."""

        safe_message = message[:512]
        super().__init__(f"{path}: {safe_message}")
        self.path = path
        self.safe_message = safe_message


class ValueSchema(Protocol):
    """Structural interface implemented by protocol value schemas."""

    def validate(self, value: object, *, path: str) -> None:
        """Validate one value or raise ``SchemaValidationError``."""


@dataclass(frozen=True)
class BooleanSchema:
    """Schema accepting only a JSON boolean."""

    def validate(self, value: object, *, path: str) -> None:
        """Validate that ``value`` is exactly a boolean."""

        if type(value) is not bool:
            raise SchemaValidationError(path, "must be a boolean.")


@dataclass(frozen=True)
class IntegerSchema:
    """Schema accepting an integer within inclusive bounds."""

    minimum: int
    maximum: int

    def __post_init__(self) -> None:
        """Reject invalid schema bounds when the schema is constructed."""

        if type(self.minimum) is not int or type(self.maximum) is not int:
            raise TypeError("integer schema bounds must be integers")
        if self.minimum > self.maximum:
            raise ValueError("integer schema minimum cannot exceed maximum")

    def validate(self, value: object, *, path: str) -> None:
        """Validate that ``value`` is a non-boolean bounded integer."""

        if type(value) is not int or not self.minimum <= value <= self.maximum:
            raise SchemaValidationError(path, f"must be an integer in {self.minimum}..{self.maximum}.")


class StringFormat(StrEnum):
    """Additional formats understood by ``StringSchema``."""

    PLAIN = "plain"
    CANONICAL_UUID = "canonical_uuid"
    SHA256 = "sha256"


@dataclass(frozen=True)
class StringSchema:
    """Schema accepting a bounded string and an optional fixed format."""

    max_length: int
    format: StringFormat = StringFormat.PLAIN

    def __post_init__(self) -> None:
        """Reject invalid schema configuration."""

        if type(self.max_length) is not int or self.max_length < 1:
            raise ValueError("string schema max_length must be a positive integer")
        if not isinstance(self.format, StringFormat):
            raise TypeError("string schema format must be a StringFormat")

    def validate(self, value: object, *, path: str) -> None:
        """Validate the string length and configured format."""

        if not isinstance(value, str) or len(value) > self.max_length:
            raise SchemaValidationError(path, f"must be a string of at most {self.max_length} code points.")
        if self.format is StringFormat.CANONICAL_UUID:
            try:
                parsed = UUID(value)
            except (AttributeError, ValueError):
                raise SchemaValidationError(path, "must be a canonical lowercase UUID.") from None
            if str(parsed) != value:
                raise SchemaValidationError(path, "must be a canonical lowercase UUID.")
        elif self.format is StringFormat.SHA256:
            if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
                raise SchemaValidationError(path, "must be a lowercase SHA-256 digest.")


@dataclass(frozen=True)
class LiteralStringSchema:
    """Schema accepting exactly one fixed string value."""

    expected: str

    def __post_init__(self) -> None:
        """Require a non-empty literal suitable for a protocol field."""

        if not isinstance(self.expected, str) or not self.expected:
            raise ValueError("literal string schema expected value must be a non-empty string")

    def validate(self, value: object, *, path: str) -> None:
        """Validate that ``value`` equals the configured literal."""

        if value != self.expected or not isinstance(value, str):
            raise SchemaValidationError(path, f"must be {self.expected!r}.")


@dataclass(frozen=True)
class EnumStringSchema:
    """Schema accepting one value from a fixed non-empty string set."""

    allowed: frozenset[str]

    def __post_init__(self) -> None:
        """Freeze and validate the allowed string values."""

        allowed = frozenset(self.allowed)
        if not allowed or any(not isinstance(value, str) or not value for value in allowed):
            raise ValueError("enum string schema values must be non-empty strings")
        object.__setattr__(self, "allowed", allowed)

    def validate(self, value: object, *, path: str) -> None:
        """Validate that ``value`` belongs to the configured string set."""

        if not isinstance(value, str) or value not in self.allowed:
            choices = ", ".join(repr(choice) for choice in sorted(self.allowed))
            raise SchemaValidationError(path, f"must be one of: {choices}.")


@dataclass(frozen=True)
class NullableSchema:
    """Schema accepting JSON null or one nested value schema."""

    value_schema: ValueSchema

    def __post_init__(self) -> None:
        """Require one usable nested schema."""

        if not callable(getattr(self.value_schema, "validate", None)):
            raise TypeError("nullable value_schema must implement validate")

    def validate(self, value: object, *, path: str) -> None:
        """Accept null or delegate to the nested schema."""

        if value is not None:
            self.value_schema.validate(value, path=path)


@dataclass(frozen=True)
class ObjectSchema:
    """Schema for a JSON object with fixed properties and no unknown fields."""

    properties: Mapping[str, ValueSchema]
    required: frozenset[str] | None = None

    def __post_init__(self) -> None:
        """Freeze a defensive copy and validate required property names."""

        properties = dict(self.properties)
        if any(not isinstance(name, str) or not name for name in properties):
            raise ValueError("object schema property names must be non-empty strings")
        required = frozenset(properties) if self.required is None else frozenset(self.required)
        unknown_required = required.difference(properties)
        if unknown_required:
            raise ValueError("object schema required names must exist in properties")
        object.__setattr__(self, "properties", MappingProxyType(properties))
        object.__setattr__(self, "required", required)

    def validate(self, value: object, *, path: str) -> None:
        """Validate exact fields and recursively validate each present value."""

        if not isinstance(value, dict):
            raise SchemaValidationError(path, "must be an object.")

        actual = set(value)
        expected = set(self.properties)
        if not all(isinstance(name, str) for name in actual):
            raise SchemaValidationError(path, "field names must be strings.")
        required = self.required
        if required is None:  # pragma: no cover - guarded by __post_init__
            raise RuntimeError("object schema required fields were not initialized")
        missing = required.difference(actual)
        unexpected = actual.difference(expected)
        if missing:
            raise SchemaValidationError(path, f"is missing required fields: {', '.join(sorted(missing))}.")
        if unexpected:
            raise SchemaValidationError(path, "contains fields outside the fixed schema.")

        for name, field_schema in self.properties.items():
            if name in value:
                field_schema.validate(value[name], path=f"{path}.{name}")


EMPTY_OBJECT_SCHEMA = ObjectSchema(properties={})


__all__ = [
    "BooleanSchema",
    "EMPTY_OBJECT_SCHEMA",
    "EnumStringSchema",
    "IntegerSchema",
    "LiteralStringSchema",
    "NullableSchema",
    "ObjectSchema",
    "SchemaValidationError",
    "StringFormat",
    "StringSchema",
    "ValueSchema",
]
