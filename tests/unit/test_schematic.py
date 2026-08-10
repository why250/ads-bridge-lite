"""Unit tests for strict schematic snapshots and read-only ADS adaptation."""

from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.schematic import (  # noqa: E402
    MAX_SCHEMATIC_SCAN_ITEMS,
    SCHEMATIC_SNAPSHOT_SCHEMA,
    AdsSchematicReader,
    InstancePinSnapshot,
    InstanceSnapshot,
    ParameterOwnerKind,
    ParameterSnapshot,
    SchematicReader,
    SchematicReadError,
    SchematicReadErrorCode,
    SchematicSnapshot,
)

WORKSPACE_PATH = "/home/userone/Desktop/MyWorkspace_wrk"
TARGET = CatalogReference(WORKSPACE_PATH, "Lib", "Top", "schematic")


@dataclass
class _Master:
    library_name: str
    cell_name: str
    view_name: str


@dataclass
class _MasterPin:
    term_name: str
    term_number: int


@dataclass
class _Net:
    name: str
    inst_pins: list[object]


class _Parameter:
    def __init__(self, name: str, value: object) -> None:
        self.name = name
        self._value = value
        self.value_reads = 0

    @property
    def value(self) -> object:
        self.value_reads += 1
        return self._value


@dataclass
class _Pin:
    instance: object
    inst_pin_id: str
    master_pin: _MasterPin | None
    net: _Net | None


class _Instance:
    def __init__(self, name: str, master: _Master, parameters: list[_Parameter]) -> None:
        self.inst_name = name
        self.master_lcv_name = master
        self.parameters = parameters
        self.inst_pins: list[_Pin] = []


class _Design:
    is_schematic = True
    lib_name = "Lib"
    cell_name = "Top"
    view_name = "schematic"

    def __init__(self) -> None:
        net_a = _Net("netA", [])
        net_z = _Net("netZ", [])
        resistor = _Instance("R1", _Master("ads_rflib", "R", "schematic"), [_Parameter("R", "50 Ohm")])
        source = _Instance(
            "SRC1",
            _Master("ads_sources", "V_DC", "schematic"),
            [_Parameter("Values", [["1 V", "2 V"]]), _Parameter("Vdc", "1 V")],
        )
        resistor.inst_pins = [
            _Pin(resistor, "2", _MasterPin("n", 2), net_z),
            _Pin(resistor, "1", _MasterPin("p", 1), net_a),
        ]
        source.inst_pins = [_Pin(source, "1", _MasterPin("p", 1), net_a), _Pin(source, "2", None, None)]
        net_a.inst_pins = [resistor.inst_pins[1], source.inst_pins[0]]
        net_z.inst_pins = [resistor.inst_pins[0]]
        self.instances = [source, resistor]
        self.nets = [net_z, net_a]


def _snapshot(*, include_values: bool = True) -> SchematicSnapshot:
    return AdsSchematicReader().read(TARGET, _Design(), include_parameter_values=include_values)


class SchematicModelTests(unittest.TestCase):
    """Verify versioned codec and cross-section invariants."""

    def test_snapshot_round_trip_is_exact_stable_and_versioned(self) -> None:
        snapshot = _snapshot()
        encoded = snapshot.to_dict()

        self.assertEqual(encoded["schema"], SCHEMATIC_SNAPSHOT_SCHEMA)
        self.assertEqual(encoded["counts"], {"instances": 2, "nets": 2, "pins": 4, "parameters": 3})
        self.assertEqual(SchematicSnapshot.from_dict(encoded), snapshot)
        self.assertIsNot(snapshot.to_dict(), encoded)
        self.assertIsNot(snapshot.to_dict()["instances"], encoded["instances"])

    def test_models_reject_invalid_types_fields_and_parent_shapes(self) -> None:
        with self.assertRaisesRegex(ValueError, "exact view"):
            InstanceSnapshot("R1", CatalogReference(WORKSPACE_PATH, "Lib"), 0, 0)
        with self.assertRaisesRegex(ValueError, "both"):
            InstancePinSnapshot("R1", "1", "p", None, None)
        with self.assertRaises(TypeError):
            ParameterSnapshot("instance", "R1", "R", "50")  # type: ignore[arg-type]

        encoded = _snapshot().to_dict()
        encoded["extra"] = None
        with self.assertRaisesRegex(ValueError, "fields"):
            SchematicSnapshot.from_dict(encoded)

    def test_snapshot_rejects_order_duplicates_unknown_links_and_wrong_counts(self) -> None:
        snapshot = _snapshot()
        with self.assertRaisesRegex(ValueError, "order"):
            SchematicSnapshot(
                snapshot.target,
                snapshot.include_parameter_values,
                tuple(reversed(snapshot.instances)),
                snapshot.nets,
                snapshot.pins,
                snapshot.parameters,
            )
        with self.assertRaisesRegex(ValueError, "unknown instance"):
            SchematicSnapshot(
                snapshot.target,
                snapshot.include_parameter_values,
                snapshot.instances,
                snapshot.nets,
                (InstancePinSnapshot("UNKNOWN", "1", None, None, None),),
                snapshot.parameters,
            )

        encoded = snapshot.to_dict()
        counts = encoded["counts"]
        self.assertIsInstance(counts, dict)
        assert isinstance(counts, dict)
        counts["pins"] = 3
        with self.assertRaisesRegex(ValueError, "counts"):
            SchematicSnapshot.from_dict(encoded)

    def test_parameter_value_presence_matches_include_flag(self) -> None:
        included = _snapshot()
        excluded = _snapshot(include_values=False)
        self.assertTrue(all(parameter.value is not None for parameter in included.parameters))
        self.assertTrue(all(parameter.value is None for parameter in excluded.parameters))
        with self.assertRaisesRegex(ValueError, "must not be null"):
            SchematicSnapshot(
                included.target,
                True,
                included.instances,
                included.nets,
                included.pins,
                tuple(
                    ParameterSnapshot(parameter.owner_kind, parameter.owner, parameter.name, None)
                    for parameter in included.parameters
                ),
            )


class AdsSchematicReaderTests(unittest.TestCase):
    """Verify documented ADS properties are read without target guessing."""

    def test_reader_implements_protocol_sorts_sections_and_preserves_connectivity(self) -> None:
        reader = AdsSchematicReader()
        self.assertIsInstance(reader, SchematicReader)

        snapshot = reader.read(TARGET, _Design(), include_parameter_values=True)

        self.assertEqual([instance.name for instance in snapshot.instances], ["R1", "SRC1"])
        self.assertEqual([net.name for net in snapshot.nets], ["netA", "netZ"])
        self.assertEqual(
            [(pin.instance, pin.pin_id, pin.terminal_name, pin.net) for pin in snapshot.pins],
            [("R1", "1", "p", "netA"), ("R1", "2", "n", "netZ"), ("SRC1", "1", "p", "netA"), ("SRC1", "2", None, None)],
        )
        self.assertEqual(
            [(parameter.owner, parameter.name, parameter.value) for parameter in snapshot.parameters],
            [("R1", "R", "50 Ohm"), ("SRC1", "Values", '[["1 V","2 V"]]'), ("SRC1", "Vdc", "1 V")],
        )
        self.assertTrue(all(parameter.owner_kind is ParameterOwnerKind.INSTANCE for parameter in snapshot.parameters))

    def test_excluded_parameter_values_are_not_accessed(self) -> None:
        design = _Design()
        parameters = [parameter for instance in design.instances for parameter in instance.parameters]

        snapshot = AdsSchematicReader().read(TARGET, design, include_parameter_values=False)

        self.assertTrue(all(parameter.value is None for parameter in snapshot.parameters))
        self.assertEqual([parameter.value_reads for parameter in parameters], [0, 0, 0])

    def test_documented_empty_parameter_strings_are_preserved(self) -> None:
        design = _Design()
        design.instances[0].parameters.extend([_Parameter("Empty", ""), _Parameter("EmptyListValues", ["", [""]])])

        snapshot = AdsSchematicReader().read(TARGET, design, include_parameter_values=True)

        values = {parameter.name: parameter.value for parameter in snapshot.parameters if parameter.owner == "SRC1"}
        self.assertEqual(values["Empty"], "")
        self.assertEqual(values["EmptyListValues"], '["",[""]]')
        self.assertEqual(SchematicSnapshot.from_dict(snapshot.to_dict()), snapshot)

    def test_non_schematic_and_mismatched_targets_fail_closed(self) -> None:
        design = _Design()
        design.is_schematic = False
        with self.assertRaises(SchematicReadError) as not_schematic:
            AdsSchematicReader().read(TARGET, design, include_parameter_values=True)
        self.assertEqual(not_schematic.exception.code, SchematicReadErrorCode.TARGET_NOT_SCHEMATIC)

        design.is_schematic = True
        with self.assertRaises(SchematicReadError) as mismatch:
            AdsSchematicReader().read(
                CatalogReference(WORKSPACE_PATH, "lib", "Top", "schematic"),
                design,
                include_parameter_values=True,
            )
        self.assertEqual(mismatch.exception.code, SchematicReadErrorCode.TARGET_MISMATCH)

    def test_invalid_ads_data_and_section_limit_fail_closed(self) -> None:
        design = _Design()
        design.instances[0].__dict__["master_lcv_name"] = object()
        with self.assertRaises(SchematicReadError) as invalid:
            AdsSchematicReader().read(TARGET, design, include_parameter_values=True)
        self.assertEqual(invalid.exception.code, SchematicReadErrorCode.INVALID_ADS_DATA)

        pageable = _Design()
        pageable.instances = [
            _Instance(f"P{index:03d}", _Master("Lib", "Sub", "schematic"), []) for index in range(501)
        ]
        pageable.nets = []
        self.assertEqual(
            len(AdsSchematicReader().read(TARGET, pageable, include_parameter_values=True).instances),
            501,
        )

        oversized = _Design()
        oversized.instances = [
            _Instance(f"X{index:03d}", _Master("Lib", "Sub", "schematic"), [])
            for index in range(MAX_SCHEMATIC_SCAN_ITEMS + 1)
        ]
        with self.assertRaises(SchematicReadError) as limited:
            AdsSchematicReader().read(TARGET, oversized, include_parameter_values=True)
        self.assertEqual(limited.exception.code, SchematicReadErrorCode.ITEM_LIMIT_EXCEEDED)

    def test_duplicate_ads_names_are_rejected_by_snapshot_invariants(self) -> None:
        design = _Design()
        design.instances[1].inst_name = design.instances[0].inst_name
        with self.assertRaises(SchematicReadError) as duplicate:
            AdsSchematicReader().read(TARGET, design, include_parameter_values=True)
        self.assertEqual(duplicate.exception.code, SchematicReadErrorCode.INVALID_ADS_DATA)


if __name__ == "__main__":
    unittest.main()
