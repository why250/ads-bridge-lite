"""Unit tests for the typed parameter service and its fixed handler set."""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.change_preview import ChangePreview  # noqa: E402
from ads_bridge.errors import BridgeError  # noqa: E402
from ads_bridge.operations import DEFAULT_OPERATION_REGISTRY, RiskLevel  # noqa: E402
from ads_bridge.parameter_handler import (  # noqa: E402
    PARAMETER_INSPECT_OPERATION,
    PARAMETER_PREVIEW_OPERATION,
    TYPED_PARAMETER_OPERATION_REGISTRY,
    create_parameter_handlers,
)
from ads_bridge.parameter_service import ParameterService, ParameterServiceError  # noqa: E402
from ads_bridge.parameter_validation import (  # noqa: E402
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValueKind,
    UnitConversion,
)
from ads_bridge.parameter_write import (  # noqa: E402
    PARAMETER_WRITE_OPERATION,
    HostCallReceipt,
    InMemoryParameterWriteReconciliationGate,
    ParameterWriteCallFailed,
    ParameterWriteErrorCode,
    SnapshotReadReceipt,
)
from ads_bridge.protocol import PROTOCOL, RequestEnvelope  # noqa: E402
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


def _digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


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
        self.read_failure: Exception | None = None

    def read_fresh_snapshot(self, target: ParameterTarget) -> SnapshotReadReceipt:
        self.calls.append("read_fresh")
        if self.read_failure is not None:
            raise self.read_failure
        self.assert_target(target)
        return SnapshotReadReceipt(_snapshot(self.current), _digest("fresh-evidence"), _digest("fresh-identity"))

    def open_transaction(self, view: CatalogReference) -> HostCallReceipt:
        self.calls.append("open")
        return HostCallReceipt(_digest("open"))

    def mutate_parameter(self, target: ParameterTarget, proposed: object) -> HostCallReceipt:
        self.calls.append("mutate")
        self.assert_target(target)
        if getattr(proposed, "value", None) != "2":
            raise AssertionError("service used an unexpected normalized proposal")
        return HostCallReceipt(_digest("mutate"))

    def apply_parameter_update(self, view: CatalogReference) -> HostCallReceipt:
        self.calls.append("update")
        return HostCallReceipt(_digest("update"))

    def commit_transaction(self, view: CatalogReference) -> HostCallReceipt:
        self.calls.append("commit")
        return HostCallReceipt(_digest("commit"))

    def rollback_transaction(self, view: CatalogReference) -> HostCallReceipt:
        self.calls.append("rollback")
        self.after = self.current
        return HostCallReceipt(_digest("rollback"))

    def save_design(self, view: CatalogReference) -> HostCallReceipt:
        self.calls.append("save")
        return HostCallReceipt(_digest("save"), _digest("save-result"))

    def read_back_independently(self, target: ParameterTarget) -> SnapshotReadReceipt:
        self.calls.append("read_back")
        self.assert_target(target)
        return SnapshotReadReceipt(_snapshot(self.after), _digest("back-evidence"), _digest("back-identity"))

    @staticmethod
    def assert_target(target: ParameterTarget) -> None:
        if target != TARGET:
            raise AssertionError("service used an unexpected parameter target")


def _service(adapter: _Adapter | None = None) -> tuple[ParameterService, _Adapter]:
    actual = _Adapter() if adapter is None else adapter
    return (
        ParameterService(
            REGISTRY,
            CONSTRAINT.name,
            actual,
            InMemoryParameterWriteReconciliationGate(),
        ),
        actual,
    )


def _request(operation: str, risk: RiskLevel, payload: dict[str, object]) -> RequestEnvelope:
    return RequestEnvelope(
        protocol=PROTOCOL,
        request_id=REQUEST_ID,
        operation=operation,
        risk=risk,
        deadline_ms=30_000,
        target={},
        payload=payload,  # type: ignore[arg-type]
    )


class ParameterServiceTests(unittest.TestCase):
    """Verify fresh typed reads, previews, application, and default isolation."""

    def test_inspect_and_preview_each_use_a_fresh_snapshot(self) -> None:
        service, adapter = _service()

        state = service.inspect(CONSTRAINT.name)
        preview = service.preview(
            CONSTRAINT.name,
            "2 V",
            expected_current_fingerprint=state.fingerprint,
        )

        self.assertEqual(adapter.calls, ["read_fresh", "read_fresh"])
        self.assertEqual(state.current.value, "1")
        self.assertEqual(preview.proposed.value, "2")
        self.assertEqual(ChangePreview.from_dict(preview.to_dict()), preview)

    def test_unknown_constraint_stale_state_and_host_read_failure_are_typed(self) -> None:
        service, adapter = _service()

        with self.assertRaises(ParameterServiceError) as unknown:
            service.inspect("fixture.other.parameter")
        with self.assertRaises(ParameterServiceError) as stale:
            service.preview(CONSTRAINT.name, "2 V", expected_current_fingerprint="a" * 64)
        adapter.read_failure = ParameterWriteCallFailed("ADS_READ_FAILED", _digest("read-failed"))
        with self.assertRaises(ParameterServiceError) as read_failed:
            service.inspect(CONSTRAINT.name)

        self.assertIs(unknown.exception.code, ParameterWriteErrorCode.CONSTRAINT_NOT_ALLOWED)
        self.assertIs(stale.exception.code, ParameterWriteErrorCode.VALIDATION_FAILED)
        self.assertIs(read_failed.exception.code, ParameterWriteErrorCode.FRESH_READ_FAILED)
        self.assertNotIn("open", adapter.calls)

    def test_fixed_handlers_form_a_complete_typed_round_trip(self) -> None:
        service, adapter = _service()
        handlers = create_parameter_handlers(service)

        inspected = handlers[PARAMETER_INSPECT_OPERATION](
            _request(PARAMETER_INSPECT_OPERATION, RiskLevel.READ, {"constraint_name": CONSTRAINT.name})
        )
        self.assertNotIsInstance(inspected, BridgeError)
        assert isinstance(inspected, dict)
        previewed = handlers[PARAMETER_PREVIEW_OPERATION](
            _request(
                PARAMETER_PREVIEW_OPERATION,
                RiskLevel.READ,
                {
                    "constraint_name": CONSTRAINT.name,
                    "proposed": "2 V",
                    "expected_current_fingerprint": inspected["fingerprint"],
                },
            )
        )
        self.assertNotIsInstance(previewed, BridgeError)
        assert isinstance(previewed, dict)
        applied = handlers[PARAMETER_WRITE_OPERATION](
            _request(
                PARAMETER_WRITE_OPERATION,
                RiskLevel.WRITE,
                {
                    "constraint_name": CONSTRAINT.name,
                    "proposed": "2 V",
                    "expected_current_fingerprint": inspected["fingerprint"],
                    "expected_preview_fingerprint": previewed["preview_sha256"],
                },
            )
        )

        self.assertNotIsInstance(applied, BridgeError)
        assert isinstance(applied, dict)
        self.assertTrue(applied["succeeded"])
        self.assertEqual(
            adapter.calls,
            [
                "read_fresh",
                "read_fresh",
                "read_fresh",
                "open",
                "mutate",
                "update",
                "commit",
                "save",
                "read_back",
            ],
        )

    def test_typed_registry_extends_but_never_changes_the_default_registry(self) -> None:
        self.assertEqual(
            TYPED_PARAMETER_OPERATION_REGISTRY.names,
            (
                *DEFAULT_OPERATION_REGISTRY.names,
                PARAMETER_INSPECT_OPERATION,
                PARAMETER_PREVIEW_OPERATION,
                PARAMETER_WRITE_OPERATION,
            ),
        )
        self.assertNotIn(PARAMETER_INSPECT_OPERATION, DEFAULT_OPERATION_REGISTRY)
        self.assertNotIn(PARAMETER_PREVIEW_OPERATION, DEFAULT_OPERATION_REGISTRY)
        self.assertNotIn(PARAMETER_WRITE_OPERATION, DEFAULT_OPERATION_REGISTRY)


if __name__ == "__main__":
    unittest.main()
