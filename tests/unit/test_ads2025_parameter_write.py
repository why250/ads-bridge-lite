"""Unit tests for the ADS 2025 ordinary-scalar parameter-write adapter."""

from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.ads2025_parameter_write import (  # noqa: E402
    Ads2025OrdinaryParameterWriteAdapter,
    Ads2025ParameterWriteConfigurationError,
)
from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.parameter_validation import (  # noqa: E402
    NormalizedParameterValue,
    ParameterTarget,
    ParameterValueKind,
)
from ads_bridge.parameter_write import (  # noqa: E402
    ParameterWriteCallFailed,
    ParameterWriteCompletionUnknown,
)

VIEW = CatalogReference("/workspace", "Library", "Cell", "schematic")
DEFINITION = CatalogReference("/workspace", "ads_sources", "V_DC", "symbol")
TARGET = ParameterTarget(VIEW, "SRC1", "Vdc", DEFINITION)
OTHER_TARGET = ParameterTarget(VIEW, "SRC2", "Vdc", DEFINITION)


@dataclass(frozen=True)
class _Master:
    library_name: str
    cell_name: str
    view_name: str


class _Param:
    def __init__(self, name: str, value: str) -> None:
        self.name = name
        self._value = value
        self.assignments: list[str] = []
        self.read_failure: BaseException | None = None
        self.write_failure: BaseException | None = None

    @property
    def value(self) -> str:
        if self.read_failure is not None:
            raise self.read_failure
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        self.assignments.append(value)
        if self.write_failure is not None:
            raise self.write_failure
        self._value = value


class _OtherParam:
    name = "Vdc"
    value = "1 V"


class _Instance:
    def __init__(
        self,
        name: str,
        parameters: list[object],
        *,
        master: _Master | None = None,
    ) -> None:
        self.inst_name = name
        self.master_lcv_name = master or _Master("ads_sources", "V_DC", "symbol")
        self.parameters = parameters
        self.inst_pins: list[object] = []


class _Design:
    is_schematic = True
    lib_name = "Library"
    cell_name = "Cell"
    view_name = "schematic"

    def __init__(self, parameter: _Param | None = None) -> None:
        self.parameter = parameter or _Param("Vdc", "1 V")
        self.instances: list[object] = [_Instance("SRC1", [self.parameter])]
        self.nets: list[object] = []
        self.save_calls = 0
        self.save_failure: BaseException | None = None

    def save_design(self) -> None:
        self.save_calls += 1
        if self.save_failure is not None:
            raise self.save_failure


class _Transaction:
    calls: list[tuple[object, str]] = []
    instances: list[_Transaction] = []
    construction_failure: BaseException | None = None

    def __init__(self, design: object, *, command: str) -> None:
        self.calls.append((design, command))
        self.commit_calls = 0
        self.rollback_calls = 0
        self.commit_failure: BaseException | None = None
        self.rollback_failure: BaseException | None = None
        self.instances.append(self)
        if self.construction_failure is not None:
            raise self.construction_failure

    def commit(self) -> None:
        self.commit_calls += 1
        if self.commit_failure is not None:
            raise self.commit_failure

    def rollback(self) -> None:
        self.rollback_calls += 1
        if self.rollback_failure is not None:
            raise self.rollback_failure


DE_MODULE = SimpleNamespace(db=SimpleNamespace(Transaction=_Transaction, Param=_Param))
DB_UU_MODULE = SimpleNamespace(Design=_Design)


class _Resolver:
    def __init__(self, *designs: object) -> None:
        self.designs = list(designs)
        self.calls: list[CatalogReference] = []

    def __call__(self, view: CatalogReference) -> object:
        self.calls.append(view)
        if not self.designs:
            raise RuntimeError("resolver exhausted")
        return self.designs.pop(0)


def _adapter(
    design: _Design,
    *later_designs: _Design,
    boolean_tokens: dict[bool, str] | None = None,
    parameter_update: object | None = None,
) -> tuple[Ads2025OrdinaryParameterWriteAdapter, _Resolver]:
    resolver = _Resolver(design, *later_designs)
    adapter = Ads2025OrdinaryParameterWriteAdapter(
        TARGET,
        DE_MODULE,
        DB_UU_MODULE,
        resolver,
        boolean_tokens=boolean_tokens,
        parameter_update=parameter_update,  # type: ignore[arg-type]
    )
    return adapter, resolver


def _value(kind: ParameterValueKind, value: bool | int | str, unit: str | None = None) -> NormalizedParameterValue:
    return NormalizedParameterValue(kind, value, unit)


class Ads2025OrdinaryParameterWriteAdapterTests(unittest.TestCase):
    """Verify exact typed lookup, lifecycle boundaries, and safe failures."""

    def setUp(self) -> None:
        _Transaction.calls.clear()
        _Transaction.instances.clear()
        _Transaction.construction_failure = None

    def test_full_decimal_write_uses_public_transaction_save_and_new_resolution(self) -> None:
        design = _Design()
        reopened = _Design(_Param("Vdc", "2 V"))
        adapter, resolver = _adapter(design, reopened)

        fresh = adapter.read_fresh_snapshot(TARGET)
        opened = adapter.open_transaction(VIEW)
        mutated = adapter.mutate_parameter(TARGET, _value(ParameterValueKind.DECIMAL, "2", "V"))
        updated = adapter.apply_parameter_update(VIEW)
        committed = adapter.commit_transaction(VIEW)
        saved = adapter.save_design(VIEW)
        reread = adapter.read_back_independently(TARGET)

        self.assertEqual(fresh.snapshot.parameters[0].value, "1 V")
        self.assertEqual(design.parameter.assignments, ["2 V"])
        self.assertEqual(_Transaction.calls, [(design, "Edit")])
        self.assertEqual(_Transaction.instances[0].commit_calls, 1)
        self.assertEqual(_Transaction.instances[0].rollback_calls, 0)
        self.assertEqual(design.save_calls, 1)
        self.assertEqual(resolver.calls, [VIEW, VIEW])
        self.assertEqual(reread.snapshot.parameters[0].value, "2 V")
        self.assertEqual(len({opened.evidence_sha256, mutated.evidence_sha256, updated.evidence_sha256}), 3)
        self.assertIsNotNone(committed.evidence_sha256)
        self.assertIsNotNone(saved.result_identity_sha256)
        self.assertNotEqual(fresh.result_identity_sha256, reread.result_identity_sha256)

    def test_all_scalar_kinds_use_only_server_owned_serialization(self) -> None:
        cases = (
            (_value(ParameterValueKind.BOOLEAN, True), {False: "no", True: "yes"}, "yes"),
            (_value(ParameterValueKind.INTEGER, -12), None, "-12"),
            (_value(ParameterValueKind.DECIMAL, "1.25", "V"), None, "1.25 V"),
            (_value(ParameterValueKind.DECIMAL, "0.5"), None, "0.5"),
            (_value(ParameterValueKind.ENUM, "Enabled"), None, "Enabled"),
            (_value(ParameterValueKind.TEXT, ""), None, ""),
        )
        for proposed, tokens, expected in cases:
            with self.subTest(kind=proposed.kind.value, expected=expected):
                design = _Design()
                adapter, _resolver = _adapter(design, boolean_tokens=tokens)
                adapter.read_fresh_snapshot(TARGET)
                adapter.open_transaction(VIEW)

                adapter.mutate_parameter(TARGET, proposed)

                self.assertEqual(design.parameter.assignments, [expected])

    def test_boolean_requires_two_distinct_server_owned_tokens(self) -> None:
        with self.assertRaises(Ads2025ParameterWriteConfigurationError):
            _adapter(_Design(), boolean_tokens={False: "same", True: "same"})
        with self.assertRaises(Ads2025ParameterWriteConfigurationError):
            _adapter(_Design(), boolean_tokens={True: "yes"})

        design = _Design()
        adapter, _resolver = _adapter(design)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        with self.assertRaises(ParameterWriteCallFailed) as raised:
            adapter.mutate_parameter(TARGET, _value(ParameterValueKind.BOOLEAN, True))
        self.assertEqual(raised.exception.code, "ADS_HOST_SERIALIZATION_FAILED")
        self.assertEqual(design.parameter.assignments, [])

    def test_exact_instance_master_parameter_and_public_type_are_required(self) -> None:
        cases: tuple[tuple[str, list[object]], ...] = (
            ("missing_instance", []),
            ("duplicate_instance", [_Instance("SRC1", [_Param("Vdc", "1 V")])] * 2),
            (
                "master_mismatch",
                [_Instance("SRC1", [_Param("Vdc", "1 V")], master=_Master("other", "V_DC", "symbol"))],
            ),
            ("missing_parameter", [_Instance("SRC1", [])]),
            (
                "duplicate_parameter",
                [_Instance("SRC1", [_Param("Vdc", "1 V"), _Param("Vdc", "2 V")])],
            ),
            ("wrong_parameter_type", [_Instance("SRC1", [_OtherParam()])]),
        )
        for label, instances in cases:
            with self.subTest(label=label):
                design = _Design()
                adapter, _resolver = _adapter(design)
                adapter.read_fresh_snapshot(TARGET)
                adapter.open_transaction(VIEW)
                design.instances = instances
                with self.assertRaises(ParameterWriteCallFailed) as raised:
                    adapter.mutate_parameter(TARGET, _value(ParameterValueKind.DECIMAL, "2", "V"))
                self.assertEqual(raised.exception.code, "ADS_PARAMETER_LOOKUP_FAILED")

    def test_default_update_is_exact_read_and_injected_update_is_bounded(self) -> None:
        design = _Design()
        adapter, _resolver = _adapter(design)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        adapter.mutate_parameter(TARGET, _value(ParameterValueKind.DECIMAL, "2", "V"))
        design.parameter._value = "3 V"
        with self.assertRaises(ParameterWriteCallFailed) as raised:
            adapter.apply_parameter_update(VIEW)
        self.assertEqual(raised.exception.code, "ADS_PARAMETER_UPDATE_FAILED")

        calls: list[tuple[object, object, str]] = []

        def update_callback(callback_design: object, parameter: object, rendered: str) -> None:
            calls.append((callback_design, parameter, rendered))

        design = _Design()
        adapter, _resolver = _adapter(design, parameter_update=update_callback)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        adapter.mutate_parameter(TARGET, _value(ParameterValueKind.DECIMAL, "2", "V"))
        adapter.apply_parameter_update(VIEW)
        self.assertEqual(calls, [(design, design.parameter, "2 V")])

    def test_started_host_exceptions_are_completion_unknown_without_raw_text(self) -> None:
        raw_text = "sensitive host path and parameter value"

        design = _Design()
        design.parameter.write_failure = RuntimeError(raw_text)
        adapter, _resolver = _adapter(design)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        with self.assertRaises(ParameterWriteCompletionUnknown) as mutation:
            adapter.mutate_parameter(TARGET, _value(ParameterValueKind.DECIMAL, "2", "V"))
        self.assertEqual(mutation.exception.code, "ADS_PARAMETER_MUTATION_UNKNOWN")
        self.assertNotIn(raw_text, str(mutation.exception))

        _Transaction.construction_failure = RuntimeError(raw_text)
        adapter, _resolver = _adapter(_Design())
        adapter.read_fresh_snapshot(TARGET)
        with self.assertRaises(ParameterWriteCompletionUnknown) as opened:
            adapter.open_transaction(VIEW)
        self.assertEqual(opened.exception.code, "ADS_TRANSACTION_OPEN_UNKNOWN")

    def test_commit_rollback_save_and_update_unknown_preserve_boundary_state(self) -> None:
        raw_failure = RuntimeError("raw host diagnostic")

        design = _Design()
        adapter, _resolver = _adapter(design)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        _Transaction.instances[-1].commit_failure = raw_failure
        with self.assertRaises(ParameterWriteCompletionUnknown) as commit:
            adapter.commit_transaction(VIEW)
        self.assertEqual(commit.exception.code, "ADS_TRANSACTION_COMMIT_UNKNOWN")
        _Transaction.instances[-1].commit_failure = None
        adapter.rollback_transaction(VIEW)

        design = _Design()
        adapter, _resolver = _adapter(design)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        _Transaction.instances[-1].rollback_failure = raw_failure
        with self.assertRaises(ParameterWriteCompletionUnknown) as rollback:
            adapter.rollback_transaction(VIEW)
        self.assertEqual(rollback.exception.code, "ADS_TRANSACTION_ROLLBACK_UNKNOWN")

        design = _Design()
        adapter, _resolver = _adapter(design)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        adapter.commit_transaction(VIEW)
        design.save_failure = raw_failure
        with self.assertRaises(ParameterWriteCompletionUnknown) as save:
            adapter.save_design(VIEW)
        self.assertEqual(save.exception.code, "ADS_SAVE_UNKNOWN")

        def failed_update(_design: object, _parameter: object, _rendered: str) -> None:
            raise raw_failure

        design = _Design()
        adapter, _resolver = _adapter(design, parameter_update=failed_update)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)
        adapter.mutate_parameter(TARGET, _value(ParameterValueKind.DECIMAL, "2", "V"))
        with self.assertRaises(ParameterWriteCompletionUnknown) as update:
            adapter.apply_parameter_update(VIEW)
        self.assertEqual(update.exception.code, "ADS_PARAMETER_UPDATE_UNKNOWN")

    def test_target_and_lifecycle_order_fail_before_wrong_host_call(self) -> None:
        adapter, resolver = _adapter(_Design())
        with self.assertRaises(ParameterWriteCallFailed) as target:
            adapter.read_fresh_snapshot(OTHER_TARGET)
        self.assertEqual(target.exception.code, "ADS_TARGET_MISMATCH")
        self.assertEqual(resolver.calls, [])

        with self.assertRaises(ParameterWriteCallFailed) as order:
            adapter.open_transaction(VIEW)
        self.assertEqual(order.exception.code, "ADAPTER_STATE_INVALID")
        self.assertEqual(_Transaction.calls, [])

    def test_new_request_replaces_abandoned_pre_transaction_snapshot(self) -> None:
        abandoned = _Design(_Param("Vdc", "1 V"))
        current = _Design(_Param("Vdc", "2 V"))
        adapter, resolver = _adapter(abandoned, current)

        first = adapter.read_fresh_snapshot(TARGET)
        second = adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)

        self.assertEqual(first.snapshot.parameters[0].value, "1 V")
        self.assertEqual(second.snapshot.parameters[0].value, "2 V")
        self.assertEqual(resolver.calls, [VIEW, VIEW])
        self.assertEqual(_Transaction.calls, [(current, "Edit")])

    def test_fresh_read_cannot_replace_active_write_or_pending_read_back(self) -> None:
        design = _Design()
        reopened = _Design()
        adapter, resolver = _adapter(design, reopened)
        adapter.read_fresh_snapshot(TARGET)
        adapter.open_transaction(VIEW)

        with self.assertRaises(ParameterWriteCallFailed) as active:
            adapter.read_fresh_snapshot(TARGET)
        self.assertEqual(active.exception.code, "ADAPTER_STATE_INVALID")

        adapter.rollback_transaction(VIEW)
        with self.assertRaises(ParameterWriteCallFailed) as pending:
            adapter.read_fresh_snapshot(TARGET)
        self.assertEqual(pending.exception.code, "ADAPTER_STATE_INVALID")
        self.assertEqual(resolver.calls, [VIEW])

        adapter.read_back_independently(TARGET)
        self.assertEqual(resolver.calls, [VIEW, VIEW])

    def test_resolution_reader_and_design_type_fail_closed_before_write(self) -> None:
        bad_resolver = _Resolver(object())
        adapter = Ads2025OrdinaryParameterWriteAdapter(
            TARGET,
            DE_MODULE,
            DB_UU_MODULE,
            bad_resolver,
        )
        with self.assertRaises(ParameterWriteCallFailed) as wrong_type:
            adapter.read_fresh_snapshot(TARGET)
        self.assertEqual(wrong_type.exception.code, "ADS_DESIGN_RESOLUTION_FAILED")

        invalid_design = _Design()
        invalid_design.is_schematic = False
        adapter, _resolver = _adapter(invalid_design)
        with self.assertRaises(ParameterWriteCallFailed) as invalid_snapshot:
            adapter.read_fresh_snapshot(TARGET)
        self.assertEqual(invalid_snapshot.exception.code, "ADS_SNAPSHOT_READ_FAILED")

    def test_import_and_construction_do_not_resolve_design_or_import_ads(self) -> None:
        resolver = mock.Mock()
        with mock.patch("builtins.__import__", wraps=__import__) as importer:
            adapter = Ads2025OrdinaryParameterWriteAdapter(
                TARGET,
                DE_MODULE,
                DB_UU_MODULE,
                resolver,
            )

        self.assertIsInstance(adapter, Ads2025OrdinaryParameterWriteAdapter)
        resolver.assert_not_called()
        imported_names = [call.args[0] for call in importer.call_args_list]
        self.assertNotIn("keysight.ads.de", imported_names)

    def test_configuration_requires_exact_public_types(self) -> None:
        with self.assertRaises(Ads2025ParameterWriteConfigurationError):
            Ads2025OrdinaryParameterWriteAdapter(
                TARGET,
                SimpleNamespace(db=SimpleNamespace(Transaction=object(), Param=object())),
                DB_UU_MODULE,
                _Resolver(_Design()),
            )
        with self.assertRaises(Ads2025ParameterWriteConfigurationError):
            Ads2025OrdinaryParameterWriteAdapter(
                TARGET,
                DE_MODULE,
                SimpleNamespace(Design=object()),
                _Resolver(_Design()),
            )


if __name__ == "__main__":
    unittest.main()
