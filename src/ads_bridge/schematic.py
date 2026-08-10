"""Strict schematic snapshots and read-only ADS design-object adaptation."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol, cast, runtime_checkable

from ads_bridge._json import JSONValue
from ads_bridge.catalog import CatalogLevel, CatalogReference

SCHEMATIC_SNAPSHOT_SCHEMA: Final = "ads-bridge-schematic-snapshot/1"
MAX_SCHEMATIC_TEXT_CODEPOINTS: Final = 4_096
MAX_SCHEMATIC_SCAN_ITEMS: Final = 10_000
_MAX_NAME_CODEPOINTS: Final = 512
_MIN_SIGNED_INTEGER: Final = -(2**31)
_MAX_SIGNED_INTEGER: Final = 2**31 - 1


class ParameterOwnerKind(StrEnum):
    """Object kinds that may own a reported schematic parameter."""

    INSTANCE = "instance"


class SchematicReadErrorCode(StrEnum):
    """Stable, non-secret failure codes for read-only schematic adaptation."""

    TARGET_NOT_SCHEMATIC = "target_not_schematic"
    TARGET_MISMATCH = "target_mismatch"
    INVALID_ADS_DATA = "invalid_ads_data"
    ITEM_LIMIT_EXCEEDED = "item_limit_exceeded"


class SchematicReadError(RuntimeError):
    """A schematic read failed without retaining ADS objects or target text."""

    def __init__(self, code: SchematicReadErrorCode, safe_message: str) -> None:
        """Store a stable error code and bounded public message."""

        if not isinstance(code, SchematicReadErrorCode):
            raise TypeError("schematic read error code must be a SchematicReadErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("schematic read error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


def _text(value: object, *, field: str, maximum: int = MAX_SCHEMATIC_TEXT_CODEPOINTS) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum:
        raise ValueError(f"{field} must be a non-empty bounded string")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError(f"{field} must not contain control characters")
    return value


def _optional_text(value: object, *, field: str, maximum: int = MAX_SCHEMATIC_TEXT_CODEPOINTS) -> str | None:
    if value is None:
        return None
    return _text(value, field=field, maximum=maximum)


def _parameter_text(value: object) -> str:
    if not isinstance(value, str) or len(value) > MAX_SCHEMATIC_TEXT_CODEPOINTS:
        raise ValueError("parameter.value must be a bounded string")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("parameter.value must not contain control characters")
    return value


def _optional_parameter_text(value: object) -> str | None:
    if value is None:
        return None
    return _parameter_text(value)


def _count(value: object, *, field: str) -> int:
    if type(value) is not int or not 0 <= value <= MAX_SCHEMATIC_SCAN_ITEMS:
        raise ValueError(f"{field} must be an integer in 0..{MAX_SCHEMATIC_SCAN_ITEMS}")
    return int(value)


def _optional_signed_integer(value: object, *, field: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not _MIN_SIGNED_INTEGER <= value <= _MAX_SIGNED_INTEGER:
        raise ValueError(f"{field} must be null or a bounded integer")
    return int(value)


def _exact_mapping(value: object, *, field: str, expected: set[str]) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != expected:
        raise ValueError(f"{field} fields do not match the schema")
    return value


@dataclass(frozen=True)
class InstanceSnapshot:
    """Stable instance identity, master LCV, and child counts."""

    name: str
    definition: CatalogReference
    parameter_count: int
    instance_pin_count: int

    def __post_init__(self) -> None:
        """Validate exact master identity and bounded counts."""

        name = _text(self.name, field="instance.name", maximum=_MAX_NAME_CODEPOINTS)
        if not isinstance(self.definition, CatalogReference) or self.definition.level is not CatalogLevel.VIEW:
            raise ValueError("instance.definition must be an exact view reference")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "parameter_count", _count(self.parameter_count, field="instance.parameter_count"))
        object.__setattr__(
            self, "instance_pin_count", _count(self.instance_pin_count, field="instance.instance_pin_count")
        )

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> InstanceSnapshot:
        """Parse one exact instance snapshot."""

        parsed = _exact_mapping(
            value,
            field="instance",
            expected={"name", "definition", "parameter_count", "instance_pin_count"},
        )
        definition = parsed["definition"]
        if not isinstance(definition, Mapping):
            raise ValueError("instance.definition must be an object")
        return cls(
            name=parsed["name"],  # type: ignore[arg-type]
            definition=CatalogReference.from_dict(definition),
            parameter_count=parsed["parameter_count"],  # type: ignore[arg-type]
            instance_pin_count=parsed["instance_pin_count"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact instance object."""

        return {
            "name": self.name,
            "definition": self.definition.to_dict(),
            "parameter_count": self.parameter_count,
            "instance_pin_count": self.instance_pin_count,
        }


@dataclass(frozen=True)
class NetSnapshot:
    """Stable net identity and connected instance-pin count."""

    name: str
    instance_pin_count: int

    def __post_init__(self) -> None:
        """Validate bounded net identity and count."""

        object.__setattr__(self, "name", _text(self.name, field="net.name", maximum=_MAX_NAME_CODEPOINTS))
        object.__setattr__(self, "instance_pin_count", _count(self.instance_pin_count, field="net.instance_pin_count"))

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> NetSnapshot:
        """Parse one exact net snapshot."""

        parsed = _exact_mapping(value, field="net", expected={"name", "instance_pin_count"})
        return cls(
            name=parsed["name"],  # type: ignore[arg-type]
            instance_pin_count=parsed["instance_pin_count"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact net object."""

        return {"name": self.name, "instance_pin_count": self.instance_pin_count}


@dataclass(frozen=True)
class InstancePinSnapshot:
    """Stable instance-pin connectivity without an ADS object handle."""

    instance: str
    pin_id: str
    terminal_name: str | None
    terminal_number: int | None
    net: str | None

    def __post_init__(self) -> None:
        """Validate bounded pin, terminal, and net identities."""

        object.__setattr__(self, "instance", _text(self.instance, field="pin.instance", maximum=_MAX_NAME_CODEPOINTS))
        object.__setattr__(self, "pin_id", _text(self.pin_id, field="pin.pin_id", maximum=_MAX_NAME_CODEPOINTS))
        object.__setattr__(
            self,
            "terminal_name",
            _optional_text(self.terminal_name, field="pin.terminal_name", maximum=_MAX_NAME_CODEPOINTS),
        )
        object.__setattr__(
            self,
            "terminal_number",
            _optional_signed_integer(self.terminal_number, field="pin.terminal_number"),
        )
        object.__setattr__(self, "net", _optional_text(self.net, field="pin.net", maximum=_MAX_NAME_CODEPOINTS))
        if (self.terminal_name is None) != (self.terminal_number is None):
            raise ValueError("pin terminal name and number must both be present or both be null")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> InstancePinSnapshot:
        """Parse one exact instance-pin snapshot."""

        parsed = _exact_mapping(
            value,
            field="pin",
            expected={"instance", "pin_id", "terminal_name", "terminal_number", "net"},
        )
        return cls(
            instance=parsed["instance"],  # type: ignore[arg-type]
            pin_id=parsed["pin_id"],  # type: ignore[arg-type]
            terminal_name=parsed["terminal_name"],  # type: ignore[arg-type]
            terminal_number=parsed["terminal_number"],  # type: ignore[arg-type]
            net=parsed["net"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact instance-pin object."""

        return {
            "instance": self.instance,
            "pin_id": self.pin_id,
            "terminal_name": self.terminal_name,
            "terminal_number": self.terminal_number,
            "net": self.net,
        }


@dataclass(frozen=True)
class ParameterSnapshot:
    """Stable owner, name, and optional unevaluated ADS parameter value."""

    owner_kind: ParameterOwnerKind
    owner: str
    name: str
    value: str | None

    def __post_init__(self) -> None:
        """Validate fixed owner kind and bounded text."""

        if not isinstance(self.owner_kind, ParameterOwnerKind):
            raise TypeError("parameter.owner_kind must be a ParameterOwnerKind")
        object.__setattr__(self, "owner", _text(self.owner, field="parameter.owner", maximum=_MAX_NAME_CODEPOINTS))
        object.__setattr__(self, "name", _text(self.name, field="parameter.name", maximum=_MAX_NAME_CODEPOINTS))
        object.__setattr__(self, "value", _optional_parameter_text(self.value))

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> ParameterSnapshot:
        """Parse one exact parameter snapshot."""

        parsed = _exact_mapping(value, field="parameter", expected={"owner_kind", "owner", "name", "value"})
        owner_kind_value = parsed["owner_kind"]
        if not isinstance(owner_kind_value, str):
            raise ValueError("parameter.owner_kind is unsupported") from None
        try:
            owner_kind = ParameterOwnerKind(owner_kind_value)
        except ValueError:
            raise ValueError("parameter.owner_kind is unsupported") from None
        return cls(
            owner_kind=owner_kind,
            owner=parsed["owner"],  # type: ignore[arg-type]
            name=parsed["name"],  # type: ignore[arg-type]
            value=parsed["value"],  # type: ignore[arg-type]
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh exact parameter object."""

        return {
            "owner_kind": self.owner_kind.value,
            "owner": self.owner,
            "name": self.name,
            "value": self.value,
        }


@dataclass(frozen=True)
class SchematicSnapshot:
    """Stable complete schematic read within the pre-pagination hard limit."""

    target: CatalogReference
    include_parameter_values: bool
    instances: tuple[InstanceSnapshot, ...]
    nets: tuple[NetSnapshot, ...]
    pins: tuple[InstancePinSnapshot, ...]
    parameters: tuple[ParameterSnapshot, ...]

    def __post_init__(self) -> None:
        """Enforce exact target, stable order, uniqueness, and connectivity invariants."""

        if not isinstance(self.target, CatalogReference) or self.target.level is not CatalogLevel.VIEW:
            raise ValueError("schematic target must be an exact view reference")
        if type(self.include_parameter_values) is not bool:
            raise TypeError("include_parameter_values must be a boolean")
        self._require_tuple(self.instances, InstanceSnapshot, "instances")
        self._require_tuple(self.nets, NetSnapshot, "nets")
        self._require_tuple(self.pins, InstancePinSnapshot, "pins")
        self._require_tuple(self.parameters, ParameterSnapshot, "parameters")
        for name, values in (
            ("instances", self.instances),
            ("nets", self.nets),
            ("pins", self.pins),
            ("parameters", self.parameters),
        ):
            if len(values) > MAX_SCHEMATIC_SCAN_ITEMS:
                raise ValueError(f"schematic {name} exceed the scan limit")

        instance_keys = tuple(instance.name for instance in self.instances)
        net_keys = tuple(net.name for net in self.nets)
        pin_keys = tuple(f"{pin.instance}\0{pin.pin_id}" for pin in self.pins)
        parameter_keys = tuple(
            f"{parameter.owner_kind.value}\0{parameter.owner}\0{parameter.name}" for parameter in self.parameters
        )
        self._require_sorted_unique(instance_keys, "instances")
        self._require_sorted_unique(net_keys, "nets")
        self._require_sorted_unique(pin_keys, "pins")
        self._require_sorted_unique(parameter_keys, "parameters")

        instance_names = set(instance_keys)
        net_names = set(net_keys)
        if any(instance.definition.workspace_path != self.target.workspace_path for instance in self.instances):
            raise ValueError("instance definition workspace does not match the schematic target")
        if any(
            pin.instance not in instance_names or (pin.net is not None and pin.net not in net_names)
            for pin in self.pins
        ):
            raise ValueError("pin references an unknown instance or net")
        if any(parameter.owner not in instance_names for parameter in self.parameters):
            raise ValueError("parameter references an unknown owner")
        if self.include_parameter_values:
            if any(parameter.value is None for parameter in self.parameters):
                raise ValueError("included parameter values must not be null")
        elif any(parameter.value is not None for parameter in self.parameters):
            raise ValueError("excluded parameter values must be null")

        parameter_counts = dict.fromkeys(instance_names, 0)
        pin_counts = dict.fromkeys(instance_names, 0)
        net_pin_counts = dict.fromkeys(net_names, 0)
        for parameter in self.parameters:
            parameter_counts[parameter.owner] += 1
        for pin in self.pins:
            pin_counts[pin.instance] += 1
            if pin.net is not None:
                net_pin_counts[pin.net] += 1
        if any(
            instance.parameter_count != parameter_counts[instance.name]
            or instance.instance_pin_count != pin_counts[instance.name]
            for instance in self.instances
        ):
            raise ValueError("instance child counts do not match the schematic sections")
        if any(net.instance_pin_count != net_pin_counts[net.name] for net in self.nets):
            raise ValueError("net instance-pin counts do not match the pin section")

    @staticmethod
    def _require_tuple(value: object, item_type: type[object], field: str) -> None:
        if not isinstance(value, tuple) or any(not isinstance(item, item_type) for item in value):
            raise TypeError(f"schematic {field} must be a tuple of the expected model")

    @staticmethod
    def _require_sorted_unique(values: tuple[str, ...], field: str) -> None:
        if values != tuple(sorted(values)):
            raise ValueError(f"schematic {field} must use stable case-sensitive order")
        if len(set(values)) != len(values):
            raise ValueError(f"schematic {field} must be unique")

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> SchematicSnapshot:
        """Parse one exact versioned schematic snapshot."""

        parsed = _exact_mapping(
            value,
            field="schematic",
            expected={
                "schema",
                "target",
                "include_parameter_values",
                "counts",
                "instances",
                "nets",
                "pins",
                "parameters",
            },
        )
        if parsed["schema"] != SCHEMATIC_SNAPSHOT_SCHEMA:
            raise ValueError("schematic snapshot schema is unsupported")
        target = parsed["target"]
        counts = parsed["counts"]
        if not isinstance(target, Mapping):
            raise ValueError("schematic target must be an object")
        count_values = _exact_mapping(
            counts, field="schematic counts", expected={"instances", "nets", "pins", "parameters"}
        )

        def model_list(field: str) -> list[Mapping[str, object]]:
            items = parsed[field]
            if not isinstance(items, list) or any(not isinstance(item, Mapping) for item in items):
                raise ValueError(f"schematic {field} must be an object list")
            return cast(list[Mapping[str, object]], items)

        instance_values = model_list("instances")
        net_values = model_list("nets")
        pin_values = model_list("pins")
        parameter_values = model_list("parameters")
        expected_counts = {
            "instances": len(instance_values),
            "nets": len(net_values),
            "pins": len(pin_values),
            "parameters": len(parameter_values),
        }
        if any(
            type(count_values[name]) is not int or count_values[name] != count
            for name, count in expected_counts.items()
        ):
            raise ValueError("schematic counts must match the complete sections")
        return cls(
            target=CatalogReference.from_dict(target),
            include_parameter_values=parsed["include_parameter_values"],  # type: ignore[arg-type]
            instances=tuple(InstanceSnapshot.from_dict(item) for item in instance_values),
            nets=tuple(NetSnapshot.from_dict(item) for item in net_values),
            pins=tuple(InstancePinSnapshot.from_dict(item) for item in pin_values),
            parameters=tuple(ParameterSnapshot.from_dict(item) for item in parameter_values),
        )

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a fresh JSON object matching the schematic schema."""

        return {
            "schema": SCHEMATIC_SNAPSHOT_SCHEMA,
            "target": self.target.to_dict(),
            "include_parameter_values": self.include_parameter_values,
            "counts": {
                "instances": len(self.instances),
                "nets": len(self.nets),
                "pins": len(self.pins),
                "parameters": len(self.parameters),
            },
            "instances": [item.to_dict() for item in self.instances],
            "nets": [item.to_dict() for item in self.nets],
            "pins": [item.to_dict() for item in self.pins],
            "parameters": [item.to_dict() for item in self.parameters],
        }


@runtime_checkable
class SchematicReader(Protocol):
    """Read an already resolved exact schematic design without opening it."""

    def read(
        self,
        target: CatalogReference,
        design: object,
        *,
        include_parameter_values: bool,
    ) -> SchematicSnapshot:
        """Return a stable bounded snapshot of one exact design object."""


class AdsSchematicReader:
    """Adapt documented ADS ``db_uu.Design`` read-only properties."""

    def read(
        self,
        target: CatalogReference,
        design: object,
        *,
        include_parameter_values: bool,
    ) -> SchematicSnapshot:
        """Read one caller-resolved design after exact identity checks."""

        if not isinstance(target, CatalogReference) or target.level is not CatalogLevel.VIEW:
            raise ValueError("schematic read target must be an exact view reference")
        if type(include_parameter_values) is not bool:
            raise TypeError("include_parameter_values must be a boolean")
        try:
            is_schematic = self._attribute(design, "is_schematic")
            if type(is_schematic) is not bool:
                raise TypeError("is_schematic is not a boolean")
            if not is_schematic:
                raise SchematicReadError(
                    SchematicReadErrorCode.TARGET_NOT_SCHEMATIC,
                    "The exact ADS design target is not a schematic.",
                )
            identity = (
                self._name(design, "lib_name"),
                self._name(design, "cell_name"),
                self._name(design, "view_name"),
            )
            if identity != (target.library, target.cell, target.view):
                raise SchematicReadError(
                    SchematicReadErrorCode.TARGET_MISMATCH,
                    "The resolved ADS design does not match the exact target.",
                )
            return self._read_sections(target, design, include_parameter_values=include_parameter_values)
        except SchematicReadError:
            raise
        except BaseException as exc:
            raise SchematicReadError(
                SchematicReadErrorCode.INVALID_ADS_DATA,
                "ADS returned invalid data while reading the exact schematic.",
            ) from exc

    def _read_sections(
        self,
        target: CatalogReference,
        design: object,
        *,
        include_parameter_values: bool,
    ) -> SchematicSnapshot:
        instance_objects = self._bounded_iterable(self._attribute(design, "instances"), "instances")
        net_objects = self._bounded_iterable(self._attribute(design, "nets"), "nets")
        pins: list[InstancePinSnapshot] = []
        parameters: list[ParameterSnapshot] = []
        instances: list[InstanceSnapshot] = []
        for instance in instance_objects:
            instance_name = self._name(instance, "inst_name")
            definition = self._master_reference(target.workspace_path, self._attribute(instance, "master_lcv_name"))
            instance_pins = self._bounded_iterable(self._attribute(instance, "inst_pins"), "pins")
            instance_parameters = self._bounded_indexed(self._attribute(instance, "parameters"), "parameters")
            if len(pins) + len(instance_pins) > MAX_SCHEMATIC_SCAN_ITEMS:
                self._limit("pins")
            if len(parameters) + len(instance_parameters) > MAX_SCHEMATIC_SCAN_ITEMS:
                self._limit("parameters")
            pins.extend(self._pin_snapshot(instance_name, pin) for pin in instance_pins)
            parameters.extend(
                self._parameter_snapshot(instance_name, parameter, include_value=include_parameter_values)
                for parameter in instance_parameters
            )
            instances.append(
                InstanceSnapshot(
                    instance_name,
                    definition,
                    parameter_count=len(instance_parameters),
                    instance_pin_count=len(instance_pins),
                )
            )
        nets = [
            NetSnapshot(
                self._name(net, "name"),
                instance_pin_count=self._bounded_length(self._attribute(net, "inst_pins"), "pins"),
            )
            for net in net_objects
        ]
        return SchematicSnapshot(
            target=target,
            include_parameter_values=include_parameter_values,
            instances=tuple(sorted(instances, key=lambda item: item.name)),
            nets=tuple(sorted(nets, key=lambda item: item.name)),
            pins=tuple(sorted(pins, key=lambda item: (item.instance, item.pin_id))),
            parameters=tuple(sorted(parameters, key=lambda item: (item.owner_kind.value, item.owner, item.name))),
        )

    @classmethod
    def _master_reference(cls, workspace_path: str, master: object) -> CatalogReference:
        return CatalogReference(
            workspace_path,
            library=cls._name(master, "library_name"),
            cell=cls._name(master, "cell_name"),
            view=cls._name(master, "view_name"),
        )

    @classmethod
    def _pin_snapshot(cls, instance_name: str, pin: object) -> InstancePinSnapshot:
        pin_instance = cls._attribute(pin, "instance")
        if cls._name(pin_instance, "inst_name") != instance_name:
            raise SchematicReadError(
                SchematicReadErrorCode.INVALID_ADS_DATA,
                "ADS returned an instance pin owned by a different instance.",
            )
        master_pin = cls._attribute(pin, "master_pin")
        terminal_name: str | None = None
        terminal_number: int | None = None
        if master_pin is not None:
            terminal_name = cls._name(master_pin, "term_name")
            raw_terminal_number = cls._attribute(master_pin, "term_number")
            if type(raw_terminal_number) is not int:
                raise TypeError("terminal number is not an integer")
            terminal_number = int(raw_terminal_number)
        net = cls._attribute(pin, "net")
        net_name = None if net is None else cls._name(net, "name")
        return InstancePinSnapshot(
            instance=instance_name,
            pin_id=cls._name(pin, "inst_pin_id"),
            terminal_name=terminal_name,
            terminal_number=terminal_number,
            net=net_name,
        )

    @classmethod
    def _parameter_snapshot(cls, owner: str, parameter: object, *, include_value: bool) -> ParameterSnapshot:
        value = None
        if include_value:
            value = cls._parameter_value(cls._attribute(parameter, "value"))
        return ParameterSnapshot(
            owner_kind=ParameterOwnerKind.INSTANCE,
            owner=owner,
            name=cls._name(parameter, "name"),
            value=value,
        )

    @staticmethod
    def _parameter_value(value: object) -> str:
        if isinstance(value, str):
            return _parameter_text(value)
        if isinstance(value, list):

            def validate(child: object, depth: int = 1) -> object:
                if isinstance(child, str):
                    return _parameter_text(child)
                if isinstance(child, list):
                    if depth > 2:
                        raise ValueError("parameter value nesting exceeds the documented shape")
                    return [validate(item, depth + 1) for item in child]
                raise TypeError("parameter list contains a non-string value")

            encoded = json.dumps(validate(value), ensure_ascii=False, separators=(",", ":"))
            return _parameter_text(encoded)
        raise TypeError("parameter value is outside the documented ADS type")

    @staticmethod
    def _attribute(value: object, name: str) -> object:
        try:
            return getattr(value, name)
        except BaseException as exc:
            raise SchematicReadError(
                SchematicReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a documented schematic property.",
            ) from exc

    @classmethod
    def _name(cls, value: object, attribute: str) -> str:
        try:
            return _text(cls._attribute(value, attribute), field="ADS schematic name", maximum=_MAX_NAME_CODEPOINTS)
        except SchematicReadError:
            raise
        except BaseException as exc:
            raise SchematicReadError(
                SchematicReadErrorCode.INVALID_ADS_DATA,
                "ADS returned an invalid schematic name.",
            ) from exc

    @classmethod
    def _bounded_iterable(cls, collection: object, section: str) -> tuple[object, ...]:
        try:
            values: list[object] = []
            for item in iter(cast(Iterable[object], collection)):
                if len(values) >= MAX_SCHEMATIC_SCAN_ITEMS:
                    cls._limit(section)
                values.append(item)
            return tuple(values)
        except SchematicReadError:
            raise
        except BaseException as exc:
            raise SchematicReadError(
                SchematicReadErrorCode.INVALID_ADS_DATA,
                "ADS could not enumerate a documented schematic collection.",
            ) from exc

    @classmethod
    def _bounded_indexed(cls, collection: object, section: str) -> tuple[object, ...]:
        count = cls._bounded_length(collection, section)
        try:
            indexed = cast(Sequence[object], collection)
            return tuple(indexed[index] for index in range(count))
        except BaseException as exc:
            raise SchematicReadError(
                SchematicReadErrorCode.INVALID_ADS_DATA,
                "ADS could not index a documented parameter collection.",
            ) from exc

    @classmethod
    def _bounded_length(cls, collection: object, section: str) -> int:
        try:
            count = len(cast(Sequence[object], collection))
        except BaseException as exc:
            raise SchematicReadError(
                SchematicReadErrorCode.INVALID_ADS_DATA,
                "ADS did not provide a valid schematic collection size.",
            ) from exc
        if count > MAX_SCHEMATIC_SCAN_ITEMS:
            cls._limit(section)
        return count

    @staticmethod
    def _limit(section: str) -> None:
        raise SchematicReadError(
            SchematicReadErrorCode.ITEM_LIMIT_EXCEEDED,
            f"The ADS schematic {section} section exceeds the bounded scan limit.",
        )


__all__ = [
    "MAX_SCHEMATIC_TEXT_CODEPOINTS",
    "MAX_SCHEMATIC_SCAN_ITEMS",
    "SCHEMATIC_SNAPSHOT_SCHEMA",
    "AdsSchematicReader",
    "InstancePinSnapshot",
    "InstanceSnapshot",
    "NetSnapshot",
    "ParameterOwnerKind",
    "ParameterSnapshot",
    "SchematicReadError",
    "SchematicReadErrorCode",
    "SchematicReader",
    "SchematicSnapshot",
]
