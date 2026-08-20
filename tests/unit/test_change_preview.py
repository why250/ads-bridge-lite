"""Unit tests for value-only parameter change previews."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.change_preview import ChangePreview, ChangePreviewService  # noqa: E402
from ads_bridge.parameter_validation import (  # noqa: E402
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValidator,
    ParameterValueKind,
    UnitConversion,
)
from ads_bridge.parameter_write import PARAMETER_WRITE_OPERATION  # noqa: E402
from ads_bridge.schematic import (  # noqa: E402
    InstanceSnapshot,
    ParameterOwnerKind,
    ParameterSnapshot,
    SchematicSnapshot,
)

VIEW = CatalogReference("/workspace", "Library", "Cell", "schematic")
DEFINITION = CatalogReference("/workspace", "ads_sources", "V_DC", "symbol")
TARGET = ParameterTarget(VIEW, "SRC1", "Vdc", DEFINITION)
CONSTRAINT = ParameterConstraint(
    name="fixture.src1.vdc",
    provenance="ads2025-test-fixture/1",
    target=TARGET,
    value_kind=ParameterValueKind.DECIMAL,
    writable=True,
    canonical_unit="V",
    units=(UnitConversion("V", "1"), UnitConversion("mV", "0.001")),
    minimum="0",
    maximum="5",
)
REGISTRY = ParameterConstraintRegistry((CONSTRAINT,))


def _snapshot(value: str = "1000 mV") -> SchematicSnapshot:
    return SchematicSnapshot(
        target=VIEW,
        include_parameter_values=True,
        instances=(InstanceSnapshot("SRC1", DEFINITION, 1, 0),),
        nets=(),
        pins=(),
        parameters=(ParameterSnapshot(ParameterOwnerKind.INSTANCE, "SRC1", "Vdc", value),),
    )


class ChangePreviewTests(unittest.TestCase):
    """Preview shows current and proposed values and does not authorize a write."""

    def test_preview_shows_normalized_current_and_proposed_values(self) -> None:
        change = ParameterValidator(REGISTRY).validate_change(_snapshot(), CONSTRAINT.name, "2 V")
        preview = ChangePreviewService(REGISTRY).create(change, operation=PARAMETER_WRITE_OPERATION)

        self.assertEqual(preview.current.value, "1")
        self.assertEqual(preview.proposed.value, "2")
        self.assertEqual(ChangePreview.from_dict(preview.to_dict()), preview)
        self.assertNotIn("fingerprint", preview.to_dict())
        self.assertNotIn("preview_sha256", preview.to_dict())


if __name__ == "__main__":
    unittest.main()
