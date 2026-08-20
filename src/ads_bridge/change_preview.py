"""Dry-run display of one validated parameter change. Not an execution token."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

from ads_bridge._json import JSONValue
from ads_bridge.parameter_validation import (
    NormalizedParameterValue,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValidator,
    ValidatedParameterChange,
)
from ads_bridge.schematic import SchematicSnapshot

CHANGE_PREVIEW_SCHEMA: Final = "ads-bridge-change-preview/1"
_OPERATION_NAME_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")
_CONSTRAINT_NAME_PATTERN: Final = _OPERATION_NAME_PATTERN


@dataclass(frozen=True)
class ChangePreview:
    """Current and proposed values for display only."""

    operation: str
    constraint_name: str
    constraint_provenance: str
    target: ParameterTarget
    current: NormalizedParameterValue
    proposed: NormalizedParameterValue

    def __post_init__(self) -> None:
        """Reject malformed preview objects."""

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
        if not isinstance(self.target, ParameterTarget):
            raise TypeError("preview target must be a ParameterTarget")
        if not isinstance(self.current, NormalizedParameterValue) or not isinstance(
            self.proposed, NormalizedParameterValue
        ):
            raise TypeError("preview current and proposed values must be normalized")

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the dry-run display payload."""

        return {
            "schema": CHANGE_PREVIEW_SCHEMA,
            "operation": self.operation,
            "constraint_name": self.constraint_name,
            "constraint_provenance": self.constraint_provenance,
            "target": self.target.to_dict(),
            "current": self.current.to_dict(),
            "proposed": self.proposed.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ChangePreview:
        """Parse one dry-run preview object."""

        expected = {
            "schema",
            "operation",
            "constraint_name",
            "constraint_provenance",
            "target",
            "current",
            "proposed",
        }
        if set(value) != expected or value["schema"] != CHANGE_PREVIEW_SCHEMA:
            raise ValueError("preview fields do not match the fixed schema")
        operation = value["operation"]
        constraint_name = value["constraint_name"]
        provenance = value["constraint_provenance"]
        target = value["target"]
        current = value["current"]
        proposed = value["proposed"]
        if not all(isinstance(item, str) for item in (operation, constraint_name, provenance)):
            raise ValueError("preview string field has an invalid type")
        if not isinstance(target, Mapping) or not isinstance(current, Mapping) or not isinstance(proposed, Mapping):
            raise ValueError("preview nested model must be an object")
        return cls(
            operation=cast(str, operation),
            constraint_name=cast(str, constraint_name),
            constraint_provenance=cast(str, provenance),
            target=ParameterTarget.from_dict(cast(Mapping[str, object], target)),
            current=NormalizedParameterValue.from_dict(cast(Mapping[str, object], current)),
            proposed=NormalizedParameterValue.from_dict(cast(Mapping[str, object], proposed)),
        )


class ChangePreviewService:
    """Build a value-only preview from a validated change."""

    def __init__(self, registry: ParameterConstraintRegistry) -> None:
        """Bind preview creation to one server-owned constraint registry."""

        if not isinstance(registry, ParameterConstraintRegistry):
            raise TypeError("preview service requires a server-owned constraint registry")
        self._validator = ParameterValidator(registry)

    def create(self, change: ValidatedParameterChange, *, operation: str) -> ChangePreview:
        """Return current and proposed values. This does not authorize a write."""

        if not isinstance(change, ValidatedParameterChange):
            raise TypeError("preview requires a ValidatedParameterChange")
        return ChangePreview(
            operation=operation,
            constraint_name=change.state.constraint_name,
            constraint_provenance=change.state.constraint.provenance,
            target=change.state.target,
            current=change.state.current,
            proposed=change.proposed,
        )

    def preview_proposal(
        self,
        snapshot: SchematicSnapshot,
        constraint_name: str,
        proposed: bool | int | str,
        *,
        operation: str,
    ) -> ChangePreview:
        """Validate a proposal against a fresh snapshot and return the display preview."""

        change = self._validator.validate_change(snapshot, constraint_name, proposed)
        return self.create(change, operation=operation)


__all__ = [
    "CHANGE_PREVIEW_SCHEMA",
    "ChangePreview",
    "ChangePreviewService",
]
