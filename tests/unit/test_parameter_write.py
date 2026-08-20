"""Unit tests for one allowlisted parameter write: read, set, save, re-read."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.parameter_validation import (  # noqa: E402
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValueKind,
    UnitConversion,
)
from ads_bridge.parameter_write import (  # noqa: E402
    PARAMETER_WRITE_OPERATION,
    ParameterWriteCallFailed,
    ParameterWriteCompletionUnknown,
    ParameterWriteErrorCode,
    ParameterWriteExecutor,
    ParameterWriteRequest,
    WriteOutcome,
)
from ads_bridge.schematic import (  # noqa: E402
    InstanceSnapshot,
    ParameterOwnerKind,
    ParameterSnapshot,
    SchematicSnapshot,
)

REQUEST_ID = "5e6f063f-626c-4b8b-b8e2-8ec9aec54ef8"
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


def _snapshot(value: str) -> SchematicSnapshot:
    return SchematicSnapshot(
        target=VIEW,
        include_parameter_values=True,
        instances=(InstanceSnapshot("SRC1", DEFINITION, 1, 0),),
        nets=(),
        pins=(),
        parameters=(ParameterSnapshot(ParameterOwnerKind.INSTANCE, "SRC1", "Vdc", value),),
    )


class _Adapter:
    def __init__(self) -> None:
        self.current = "1000 mV"
        self.after = "2 V"
        self.calls: list[str] = []
        self.fail: dict[str, Exception] = {}

    def _maybe_fail(self, name: str) -> None:
        error = self.fail.get(name)
        if error is not None:
            raise error

    def read_fresh_snapshot(self, target: ParameterTarget) -> SchematicSnapshot:
        self.calls.append("read_fresh")
        self._maybe_fail("read_fresh")
        return _snapshot(self.current)

    def open_transaction(self, view: CatalogReference) -> None:
        self.calls.append("open")
        self._maybe_fail("open")

    def mutate_parameter(self, target: ParameterTarget, proposed: object) -> None:
        self.calls.append("mutate")
        self._maybe_fail("mutate")

    def apply_parameter_update(self, view: CatalogReference) -> None:
        self.calls.append("update")
        self._maybe_fail("update")

    def commit_transaction(self, view: CatalogReference) -> None:
        self.calls.append("commit")
        self._maybe_fail("commit")

    def rollback_transaction(self, view: CatalogReference) -> None:
        self.calls.append("rollback")
        self._maybe_fail("rollback")
        self.after = self.current

    def save_design(self, view: CatalogReference) -> None:
        self.calls.append("save")
        self._maybe_fail("save")

    def read_back_independently(self, target: ParameterTarget) -> SchematicSnapshot:
        self.calls.append("read_back")
        self._maybe_fail("read_back")
        return _snapshot(self.after)


def _executor(adapter: _Adapter | None = None) -> tuple[ParameterWriteExecutor, _Adapter]:
    actual = _Adapter() if adapter is None else adapter
    return ParameterWriteExecutor(REGISTRY, CONSTRAINT.name, actual), actual


def _request(proposed: str = "2 V") -> ParameterWriteRequest:
    return ParameterWriteRequest(REQUEST_ID, CONSTRAINT.name, proposed)


class ParameterWriteTests(unittest.TestCase):
    """Verify the direct read-write-save-reread path."""

    def test_successful_write_saves_and_re_reads_the_proposed_value(self) -> None:
        executor, adapter = _executor()

        result = executor.execute(_request())

        self.assertTrue(result.succeeded)
        self.assertIs(result.outcome, WriteOutcome.SUCCEEDED)
        assert result.before is not None and result.after is not None
        self.assertEqual(result.before.current.value, "1")
        self.assertEqual(result.after.current.value, "2")
        self.assertEqual(adapter.calls, ["read_fresh", "open", "mutate", "update", "commit", "save", "read_back"])
        self.assertFalse(result.automatic_retry_allowed)
        self.assertEqual(result.to_dict()["operation"], PARAMETER_WRITE_OPERATION)

    def test_invalid_value_fails_before_mutation(self) -> None:
        executor, adapter = _executor()

        result = executor.execute(_request("20 V"))

        self.assertFalse(result.succeeded)
        self.assertIs(result.error_code, ParameterWriteErrorCode.VALIDATION_FAILED)
        self.assertIs(result.outcome, WriteOutcome.FAILED_NO_CHANGE)
        self.assertEqual(adapter.calls, ["read_fresh"])

    def test_save_failure_is_not_reported_as_success(self) -> None:
        adapter = _Adapter()
        adapter.fail["save"] = ParameterWriteCallFailed("ADS_SAVE_FAILED")
        executor, _unused = _executor(adapter)

        result = executor.execute(_request())

        self.assertFalse(result.succeeded)
        self.assertIs(result.error_code, ParameterWriteErrorCode.SAVE_FAILED)
        self.assertIs(result.outcome, WriteOutcome.FAILED_PARTIAL)

    def test_re_read_mismatch_is_not_reported_as_success(self) -> None:
        adapter = _Adapter()
        adapter.after = "1000 mV"
        executor, _unused = _executor(adapter)

        result = executor.execute(_request())

        self.assertFalse(result.succeeded)
        self.assertIs(result.error_code, ParameterWriteErrorCode.RE_READ_MISMATCH)
        self.assertIs(result.outcome, WriteOutcome.FAILED_PARTIAL)

    def test_completion_unknown_is_not_success_and_is_not_retried(self) -> None:
        adapter = _Adapter()
        adapter.fail["mutate"] = ParameterWriteCompletionUnknown("ADS_PARAMETER_MUTATION_UNKNOWN")
        executor, _unused = _executor(adapter)

        result = executor.execute(_request())

        self.assertFalse(result.succeeded)
        self.assertIs(result.error_code, ParameterWriteErrorCode.MUTATION_COMPLETION_UNKNOWN)
        self.assertIs(result.outcome, WriteOutcome.COMPLETION_UNKNOWN)
        self.assertFalse(result.automatic_retry_allowed)
        self.assertNotIn("rollback", adapter.calls)

    def test_wrong_constraint_is_rejected(self) -> None:
        executor, adapter = _executor()

        result = executor.execute(ParameterWriteRequest(REQUEST_ID, "fixture.other", "2 V"))

        self.assertIs(result.error_code, ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED)
        self.assertEqual(adapter.calls, [])


if __name__ == "__main__":
    unittest.main()
