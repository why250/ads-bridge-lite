"""Unit tests for the immutable fixed operation registry."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.operations import (  # noqa: E402
    DEFAULT_OPERATION_REGISTRY,
    OperationRegistry,
    OperationSpec,
    RiskLevel,
)
from ads_bridge.schema import EMPTY_OBJECT_SCHEMA  # noqa: E402


class OperationRegistryTests(unittest.TestCase):
    """Verify the fixed read-only registry and construction invariants."""

    def test_default_registry_contains_only_frozen_read_and_runtime_control_operations(self) -> None:
        self.assertEqual(
            DEFAULT_OPERATION_REGISTRY.names,
            (
                "health",
                "capabilities",
                "runtime.status",
                "runtime.activate",
                "runtime.rollback",
                "session.inspect",
                "catalog.list",
                "schematic.inspect_active",
                "schematic.inspect",
            ),
        )
        self.assertTrue(
            all(
                spec.risk
                is (RiskLevel.RUN if spec.name in {"runtime.activate", "runtime.rollback"} else RiskLevel.READ)
                for spec in DEFAULT_OPERATION_REGISTRY.values()
            )
        )
        self.assertNotIn("raw.python", DEFAULT_OPERATION_REGISTRY)
        self.assertNotIn("raw.ael", DEFAULT_OPERATION_REGISTRY)

    def test_registry_is_immutable_and_rejects_duplicates(self) -> None:
        health = DEFAULT_OPERATION_REGISTRY["health"]
        with self.assertRaises(TypeError):
            DEFAULT_OPERATION_REGISTRY["other"] = health  # type: ignore[index]
        with self.assertRaisesRegex(ValueError, "duplicate operation"):
            OperationRegistry((health, health))

    def test_session_snapshot_operation_metadata_remains_read_only_and_exact(self) -> None:
        session = DEFAULT_OPERATION_REGISTRY["session.inspect"]

        self.assertIs(session.risk, RiskLevel.READ)
        self.assertEqual(session.default_deadline_ms, 5_000)
        self.assertTrue(session.dispatcher_required)
        session.payload_schema.validate({}, path="payload")
        with self.assertRaises(ValueError):
            session.payload_schema.validate({"extra": None}, path="payload")

    def test_m3_read_payload_schemas_are_nested_exact_and_bounded(self) -> None:
        catalog = DEFAULT_OPERATION_REGISTRY["catalog.list"]
        catalog_payload = {
            "scope": {
                "workspace_path": "/workspace",
                "library": "Lib",
                "cell": None,
                "view": None,
            },
            "filter": {"name_prefix": None, "view_type_name": None},
            "max_items": 100,
            "cursor": None,
        }
        catalog.payload_schema.validate(catalog_payload, path="payload")
        with self.assertRaises(ValueError):
            catalog.payload_schema.validate({**catalog_payload, "extra": None}, path="payload")

        schematic = DEFAULT_OPERATION_REGISTRY["schematic.inspect"]
        schematic_payload = {
            "target": None,
            "include_parameter_values": False,
            "filter": {
                "instance_prefix": None,
                "net_prefix": None,
                "pin_id_prefix": None,
                "parameter_name_prefix": None,
            },
            "max_items_per_section": 100,
            "cursor": None,
        }
        schematic.payload_schema.validate(schematic_payload, path="payload")
        invalid_schematic_payload = {
            "target": None,
            "include_parameter_values": False,
            "filter": {
                "instance_prefix": None,
                "net_prefix": None,
                "pin_id_prefix": None,
                "parameter_name_prefix": None,
                "extra": None,
            },
            "max_items_per_section": 100,
            "cursor": None,
        }
        with self.assertRaises(ValueError):
            schematic.payload_schema.validate(invalid_schematic_payload, path="payload")

    def test_operation_metadata_is_validated_at_construction(self) -> None:
        with self.assertRaisesRegex(ValueError, "lowercase dotted"):
            OperationSpec("Raw.Python", RiskLevel.READ, 1_000, False, EMPTY_OBJECT_SCHEMA)
        with self.assertRaisesRegex(ValueError, "deadline"):
            OperationSpec("probe", RiskLevel.READ, 99, False, EMPTY_OBJECT_SCHEMA)


if __name__ == "__main__":
    unittest.main()
