"""Immutable operation metadata and the fixed M1 protocol registry."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from ads_bridge.schema import EMPTY_OBJECT_SCHEMA, BooleanSchema, IntegerSchema, ObjectSchema, ValueSchema

MIN_DEADLINE_MS: Final = 100
MAX_DEADLINE_MS: Final = 30_000
MAX_SCHEMATIC_ITEMS: Final = 500
_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")


class RiskLevel(StrEnum):
    """Risk level asserted by a request and enforced by the registry."""

    READ = "read"
    WRITE = "write"
    RUN = "run"


@dataclass(frozen=True)
class OperationSpec:
    """Static metadata and payload schema for one allowed operation."""

    name: str
    risk: RiskLevel
    default_deadline_ms: int
    dispatcher_required: bool
    payload_schema: ValueSchema

    def __post_init__(self) -> None:
        """Validate registry metadata at construction time."""

        if (
            not isinstance(self.name, str)
            or len(self.name) > 128
            or _OPERATION_NAME_PATTERN.fullmatch(self.name) is None
        ):
            raise ValueError("operation name must use bounded lowercase dotted identifier form")
        if not isinstance(self.risk, RiskLevel):
            raise TypeError("operation risk must be a RiskLevel")
        if (
            type(self.default_deadline_ms) is not int
            or not MIN_DEADLINE_MS <= self.default_deadline_ms <= MAX_DEADLINE_MS
        ):
            raise ValueError("operation default deadline is outside the protocol bounds")
        if type(self.dispatcher_required) is not bool:
            raise TypeError("dispatcher_required must be a boolean")
        if not callable(getattr(self.payload_schema, "validate", None)):
            raise TypeError("payload_schema must implement validate")


class OperationRegistry(Mapping[str, OperationSpec]):
    """Read-only mapping of exact operation names to static specifications."""

    def __init__(self, operations: Iterable[OperationSpec]) -> None:
        """Build an immutable registry and reject duplicate operation names."""

        indexed: dict[str, OperationSpec] = {}
        for operation in operations:
            if not isinstance(operation, OperationSpec):
                raise TypeError("operation registry entries must be OperationSpec instances")
            if operation.name in indexed:
                raise ValueError(f"duplicate operation in registry: {operation.name}")
            indexed[operation.name] = operation
        self._operations: Mapping[str, OperationSpec] = MappingProxyType(indexed)

    def __getitem__(self, name: str) -> OperationSpec:
        """Return the specification for an exact operation name."""

        return self._operations[name]

    def __iter__(self) -> Iterator[str]:
        """Iterate over operation names in declared order."""

        return iter(self._operations)

    def __len__(self) -> int:
        """Return the number of fixed operations."""

        return len(self._operations)

    @property
    def names(self) -> tuple[str, ...]:
        """Return operation names in declared order."""

        return tuple(self._operations)


_SCHEMATIC_INSPECT_SCHEMA = ObjectSchema(
    properties={
        "max_items_per_section": IntegerSchema(1, MAX_SCHEMATIC_ITEMS),
        "include_parameter_values": BooleanSchema(),
    }
)

DEFAULT_OPERATION_REGISTRY = OperationRegistry(
    (
        OperationSpec("health", RiskLevel.READ, 3_000, True, EMPTY_OBJECT_SCHEMA),
        OperationSpec("capabilities", RiskLevel.READ, 3_000, False, EMPTY_OBJECT_SCHEMA),
        OperationSpec("session.inspect", RiskLevel.READ, 5_000, True, EMPTY_OBJECT_SCHEMA),
        OperationSpec(
            "schematic.inspect_active",
            RiskLevel.READ,
            15_000,
            True,
            _SCHEMATIC_INSPECT_SCHEMA,
        ),
    )
)


__all__ = [
    "DEFAULT_OPERATION_REGISTRY",
    "MAX_DEADLINE_MS",
    "MAX_SCHEMATIC_ITEMS",
    "MIN_DEADLINE_MS",
    "OperationRegistry",
    "OperationSpec",
    "RiskLevel",
]
