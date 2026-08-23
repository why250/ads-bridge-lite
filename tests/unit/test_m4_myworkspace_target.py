"""Unit tests for the user-approved MyWorkspace SRC3.Vac service."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.m4_myworkspace_target as target_module  # noqa: E402
from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.m4_myworkspace_target import (  # noqa: E402
    M4_MYWORKSPACE_CONSTRAINT_NAME,
    M4_MYWORKSPACE_CONSTRAINT_PROVENANCE,
    M4_MYWORKSPACE_PATH,
    M5_SIMULATION_OPERATION,
    M5_SIMULATION_RESULT_SCHEMA,
    M4MyWorkspaceConfigurationError,
)
from ads_bridge.operations import RiskLevel  # noqa: E402
from ads_bridge.parameter_validation import ParameterValueKind  # noqa: E402
from ads_bridge.protocol import PROTOCOL, RequestEnvelope  # noqa: E402

REQUEST_ID = "5e6f063f-626c-4b8b-b8e2-8ec9aec54ef8"


class _Loc:
    def __getitem__(self, key: object) -> float:
        if key != ((20e-6, 0.0), "IC.i"):
            raise KeyError(key)
        return -6.263984142660266e-05


class _DatasetContext:
    varblock_names = ("Sweep1.DC1.DC",)

    def __enter__(self) -> _DatasetContext:
        return self

    def __exit__(self, *_arguments: object) -> None:
        return None

    def __getitem__(self, name: str) -> object:
        if name != "Sweep1.DC1.DC":
            raise KeyError(name)
        return SimpleNamespace(to_dataframe=lambda: SimpleNamespace(loc=_Loc()))


class M4MyWorkspaceTargetTests(unittest.TestCase):
    """Verify the exact authorized identity, constraint, and host assembly."""

    def test_target_and_constraint_are_fixed_server_owned_values(self) -> None:
        target = target_module._target()
        constraint = target_module._constraint(target)

        self.assertEqual(
            target.view,
            CatalogReference(M4_MYWORKSPACE_PATH, "MyLibrary_lib", "BJT_IV_Gm_PowerCalcs", "schematic"),
        )
        self.assertEqual(target.instance, "SRC3")
        self.assertEqual(target.parameter, "Vac")
        self.assertEqual(
            target.instance_definition,
            CatalogReference(M4_MYWORKSPACE_PATH, "ads_sources", "V_AC", "symbol"),
        )
        self.assertEqual(constraint.name, M4_MYWORKSPACE_CONSTRAINT_NAME)
        self.assertEqual(constraint.provenance, M4_MYWORKSPACE_CONSTRAINT_PROVENANCE)
        self.assertIs(constraint.value_kind, ParameterValueKind.DECIMAL)
        self.assertEqual(constraint.canonical_unit, "V")
        self.assertEqual(tuple(unit.unit for unit in constraint.units), ("V", "mV", "uV"))
        self.assertEqual((constraint.minimum, constraint.maximum), ("0", "10"))

    def test_design_resolver_requires_the_exact_active_target(self) -> None:
        target = target_module._target()
        design = object()
        host_resolver = mock.Mock()
        host_resolver.resolve.return_value = SimpleNamespace(target=target.view, design=design)
        with mock.patch.object(
            target_module,
            "AdsSchematicTargetResolver",
            return_value=host_resolver,
        ):
            resolver = target_module._design_resolver(object(), object(), mock.Mock(), target)

        self.assertIs(resolver(target.view), design)
        with self.assertRaisesRegex(M4MyWorkspaceConfigurationError, "different target"):
            resolver(CatalogReference(M4_MYWORKSPACE_PATH, "MyLibrary_lib", "Other", "schematic"))

        host_resolver.resolve.return_value = SimpleNamespace(
            target=CatalogReference(M4_MYWORKSPACE_PATH, "MyLibrary_lib", "Other", "schematic"),
            design=design,
        )
        with self.assertRaisesRegex(M4MyWorkspaceConfigurationError, "window resolver"):
            resolver(target.view)

    def test_factory_assembles_exact_adapter_store_and_service(self) -> None:
        design_type = type("Design", (), {})
        de_module = SimpleNamespace(db_uu=SimpleNamespace(Design=design_type))
        app_module = object()
        pde_app_module = object()
        adapter = object()
        design_from_window = object()
        service = object()
        with (
            mock.patch.object(
                target_module,
                "import_module",
                side_effect=lambda name: {
                    "keysight.ads.de": de_module,
                    "keysight.ads.de.app": app_module,
                    "_pde_app": pde_app_module,
                }[name],
            ),
            mock.patch.object(target_module, "Ads2025DesignAdapter", return_value=design_from_window),
            mock.patch.object(target_module, "AdsSchematicTargetResolver"),
            mock.patch.object(
                target_module,
                "Ads2025OrdinaryParameterWriteAdapter",
                return_value=adapter,
            ) as adapter_type,
            mock.patch.object(target_module, "ParameterService", return_value=service) as service_type,
        ):
            result = target_module.create_m4_myworkspace_src3_vac_service()

        self.assertIs(result, service)
        target = adapter_type.call_args.args[0]
        registry = service_type.call_args.args[0]
        self.assertEqual(target, target_module._target())
        self.assertEqual(registry[M4_MYWORKSPACE_CONSTRAINT_NAME], target_module._constraint(target))
        self.assertEqual(service_type.call_args.args[1:], (M4_MYWORKSPACE_CONSTRAINT_NAME, adapter))

    def test_factory_rejects_invalid_workspace_path(self) -> None:
        with (
            mock.patch.object(target_module, "M4_MYWORKSPACE_PATH", "relative"),
            self.assertRaises(M4MyWorkspaceConfigurationError),
        ):
            target_module.create_m4_myworkspace_src3_vac_service()

    def test_fixed_simulation_runs_fresh_netlist_and_reads_one_dc_value(self) -> None:
        output_directories: list[Path] = []

        class Simulator:
            def run_netlist(self, netlist: str, **arguments: object) -> None:
                self.netlist = netlist
                output = Path(str(arguments["output_dir"]))
                output_directories.append(output)
                (output / "m5_minimal.ds").touch()

        design = SimpleNamespace(generate_netlist=lambda: "DC:DC1")
        handler = target_module._create_m5_simulation_handler(
            lambda: design,
            Simulator,
            lambda _path: _DatasetContext(),
        )
        request = RequestEnvelope(
            PROTOCOL,
            REQUEST_ID,
            M5_SIMULATION_OPERATION,
            RiskLevel.RUN,
            30_000,
            {},
            {},
        )

        result = handler(request)

        self.assertIsInstance(result, dict)
        assert isinstance(result, dict)
        self.assertEqual(result["schema"], M5_SIMULATION_RESULT_SCHEMA)
        self.assertTrue(result["simulation_completed"])
        self.assertEqual(result["dataset_name"], "m5_minimal.ds")
        self.assertEqual(result["varblock"], "Sweep1.DC1.DC")
        self.assertEqual(result["value_amperes"], -6.263984142660266e-05)
        self.assertEqual(len(output_directories), 1)
        self.assertFalse(output_directories[0].exists())

    def test_fixed_simulation_failure_never_reads_an_existing_dataset(self) -> None:
        opened: list[str] = []

        class Simulator:
            def run_netlist(self, _netlist: str, **_arguments: object) -> None:
                raise RuntimeError("simulator failed")

        handler = target_module._create_m5_simulation_handler(
            lambda: SimpleNamespace(generate_netlist=lambda: "DC:DC1"),
            Simulator,
            lambda path: opened.append(path),
        )
        request = RequestEnvelope(
            PROTOCOL,
            REQUEST_ID,
            M5_SIMULATION_OPERATION,
            RiskLevel.RUN,
            30_000,
            {},
            {},
        )

        result = handler(request)

        self.assertEqual(getattr(result, "code", None), "ADS_SIMULATION_FAILED")
        self.assertEqual(getattr(result, "details", None), {"phase": "run_simulation"})
        self.assertEqual(opened, [])


if __name__ == "__main__":
    unittest.main()
