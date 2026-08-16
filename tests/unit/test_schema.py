"""Unit tests for strict protocol object schemas."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from uuid import uuid4

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.schema import (  # noqa: E402
    BooleanSchema,
    EnumStringSchema,
    IntegerSchema,
    NullableSchema,
    ObjectSchema,
    SchemaValidationError,
    StringFormat,
    StringSchema,
)


class SchemaTests(unittest.TestCase):
    """Verify exact fields, primitive types, ranges, and UUID format."""

    def test_object_schema_validates_required_fields_and_types(self) -> None:
        schema = ObjectSchema(
            properties={
                "count": IntegerSchema(1, 5),
                "enabled": BooleanSchema(),
            }
        )

        schema.validate({"count": 3, "enabled": True}, path="payload")
        for invalid in (
            {"count": 3},
            {"count": True, "enabled": True},
            {"count": 6, "enabled": True},
            {"count": 3, "enabled": 1},
            {"count": 3, "enabled": True, "extra": None},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(SchemaValidationError):
                schema.validate(invalid, path="payload")

    def test_optional_canonical_uuid_field(self) -> None:
        schema = ObjectSchema(
            properties={"id": StringSchema(36, StringFormat.CANONICAL_UUID)},
            required=frozenset(),
        )
        request_id = str(uuid4())

        schema.validate({}, path="target")
        schema.validate({"id": request_id}, path="target")
        with self.assertRaisesRegex(SchemaValidationError, "canonical lowercase UUID"):
            schema.validate({"id": request_id.upper()}, path="target")

    def test_schema_configuration_is_defensive_and_immutable(self) -> None:
        properties = {"enabled": BooleanSchema()}
        schema = ObjectSchema(properties=properties)
        properties["other"] = BooleanSchema()

        self.assertEqual(set(schema.properties), {"enabled"})
        with self.assertRaises(TypeError):
            schema.properties["other"] = BooleanSchema()  # type: ignore[index]

    def test_nullable_schema_accepts_only_null_or_its_nested_schema(self) -> None:
        schema = NullableSchema(StringSchema(4))

        schema.validate(None, path="payload.value")
        schema.validate("text", path="payload.value")
        with self.assertRaises(SchemaValidationError):
            schema.validate(1, path="payload.value")
        with self.assertRaises(TypeError):
            NullableSchema(object())  # type: ignore[arg-type]

    def test_enum_string_schema_accepts_only_declared_values(self) -> None:
        schema = EnumStringSchema(frozenset({"ael", "python"}))

        schema.validate("ael", path="payload.language")
        schema.validate("python", path="payload.language")
        for invalid in ("AEL", "", 1, None):
            with self.subTest(invalid=invalid), self.assertRaises(SchemaValidationError):
                schema.validate(invalid, path="payload.language")

        with self.assertRaises(ValueError):
            EnumStringSchema(frozenset())


if __name__ == "__main__":
    unittest.main()
