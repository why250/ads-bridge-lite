"""Internal helpers for validating and defensively copying JSON values."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Final, TypeAlias

JSONValue: TypeAlias = None | bool | int | float | str | list["JSONValue"] | dict[str, "JSONValue"]

DEFAULT_MAX_NESTING: Final = 12
DEFAULT_MAX_STRING_CODEPOINTS: Final = 16_384


class JSONModelError(ValueError):
    """A value is outside the bounded JSON data model."""


def copy_json_value(
    value: object,
    *,
    path: str = "value",
    depth: int = 1,
    max_nesting: int = DEFAULT_MAX_NESTING,
    max_string_codepoints: int = DEFAULT_MAX_STRING_CODEPOINTS,
) -> JSONValue:
    """Validate and recursively copy a bounded strict JSON value."""

    if depth > max_nesting:
        raise JSONModelError(f"{path} exceeds the JSON nesting limit.")
    if value is None:
        return None
    if type(value) is bool:
        return bool(value)
    if type(value) is int:
        return int(value)
    if type(value) is float:
        numeric = float(value)
        if not math.isfinite(numeric):
            raise JSONModelError(f"{path} contains a non-finite number.")
        return numeric
    if isinstance(value, str):
        if len(value) > max_string_codepoints:
            raise JSONModelError(f"{path} contains a string above the code-point limit.")
        return value
    if isinstance(value, list):
        return [
            copy_json_value(
                child,
                path=f"{path}[]",
                depth=depth + 1,
                max_nesting=max_nesting,
                max_string_codepoints=max_string_codepoints,
            )
            for child in value
        ]
    if isinstance(value, Mapping):
        copied: dict[str, JSONValue] = {}
        for key, child in value.items():
            if not isinstance(key, str):
                raise JSONModelError(f"{path} object keys must be strings.")
            if len(key) > max_string_codepoints:
                raise JSONModelError(f"{path} contains an object key above the code-point limit.")
            copied[key] = copy_json_value(
                child,
                path=f"{path}.{key}",
                depth=depth + 1,
                max_nesting=max_nesting,
                max_string_codepoints=max_string_codepoints,
            )
        return copied
    raise JSONModelError(f"{path} contains a value outside the JSON data model.")


def copy_json_object(
    value: object,
    *,
    path: str,
    max_nesting: int = DEFAULT_MAX_NESTING,
    max_string_codepoints: int = DEFAULT_MAX_STRING_CODEPOINTS,
) -> dict[str, JSONValue]:
    """Validate and copy a JSON object at a named model boundary."""

    copied = copy_json_value(
        value,
        path=path,
        max_nesting=max_nesting,
        max_string_codepoints=max_string_codepoints,
    )
    if not isinstance(copied, dict):
        raise JSONModelError(f"{path} must be an object.")
    return copied


__all__ = [
    "DEFAULT_MAX_NESTING",
    "DEFAULT_MAX_STRING_CODEPOINTS",
    "JSONModelError",
    "JSONValue",
    "copy_json_object",
    "copy_json_value",
]
