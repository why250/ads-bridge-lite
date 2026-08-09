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

    def test_default_registry_contains_only_the_frozen_read_operations(self) -> None:
        self.assertEqual(
            DEFAULT_OPERATION_REGISTRY.names,
            ("health", "capabilities", "session.inspect", "schematic.inspect_active"),
        )
        self.assertTrue(all(spec.risk is RiskLevel.READ for spec in DEFAULT_OPERATION_REGISTRY.values()))
        self.assertNotIn("raw.python", DEFAULT_OPERATION_REGISTRY)
        self.assertNotIn("raw.ael", DEFAULT_OPERATION_REGISTRY)

    def test_registry_is_immutable_and_rejects_duplicates(self) -> None:
        health = DEFAULT_OPERATION_REGISTRY["health"]
        with self.assertRaises(TypeError):
            DEFAULT_OPERATION_REGISTRY["other"] = health  # type: ignore[index]
        with self.assertRaisesRegex(ValueError, "duplicate operation"):
            OperationRegistry((health, health))

    def test_operation_metadata_is_validated_at_construction(self) -> None:
        with self.assertRaisesRegex(ValueError, "lowercase dotted"):
            OperationSpec("Raw.Python", RiskLevel.READ, 1_000, False, EMPTY_OBJECT_SCHEMA)
        with self.assertRaisesRegex(ValueError, "deadline"):
            OperationSpec("probe", RiskLevel.READ, 99, False, EMPTY_OBJECT_SCHEMA)


if __name__ == "__main__":
    unittest.main()
