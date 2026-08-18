"""Unit tests for the server-owned M4 disposable parameter fixture assembly."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.m4_parameter_fixture as fixture_module  # noqa: E402
from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.m4_parameter_fixture import (  # noqa: E402
    M4_PARAMETER_CONSTRAINT_NAME,
    M4_PARAMETER_CONSTRAINT_PROVENANCE,
    M4ParameterFixtureConfigurationError,
)
from ads_bridge.parameter_validation import ParameterValueKind  # noqa: E402

WORKSPACE = "/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk"
JOURNAL = "/home/userone/.local/share/ads-bridge/state/m4-parameter-reconciliation.json"


class M4ParameterFixtureTests(unittest.TestCase):
    """Verify fixed identity, policy assembly, path isolation, and ADS resolution."""

    def test_target_and_constraint_are_fixed_server_owned_values(self) -> None:
        target = fixture_module._target(WORKSPACE)
        constraint = fixture_module._constraint(target)

        self.assertEqual(target.view, CatalogReference(WORKSPACE, "M4SdkFixture_lib", "ParameterMutation", "schematic"))
        self.assertEqual(target.instance, "R1")
        self.assertEqual(target.parameter, "R")
        self.assertEqual(target.instance_definition, CatalogReference(WORKSPACE, "ads_rflib", "R", "symbol"))
        self.assertEqual(constraint.name, M4_PARAMETER_CONSTRAINT_NAME)
        self.assertEqual(constraint.provenance, M4_PARAMETER_CONSTRAINT_PROVENANCE)
        self.assertIs(constraint.value_kind, ParameterValueKind.DECIMAL)
        self.assertEqual(tuple(unit.unit for unit in constraint.units), ("Ohm", "kOhm", "MOhm"))
        self.assertEqual((constraint.minimum, constraint.maximum), ("1", "10000000"))

    def test_design_resolver_requires_the_exact_active_workspace_and_target(self) -> None:
        target = fixture_module._target(WORKSPACE)
        design = object()
        host_resolver = mock.Mock()
        host_resolver.resolve.return_value = SimpleNamespace(
            target=target.view,
            design=design,
        )
        with mock.patch.object(
            fixture_module, "AdsSchematicTargetResolver", return_value=host_resolver
        ) as resolver_type:
            resolver = fixture_module._design_resolver(object(), object(), mock.Mock(), target)

        self.assertIs(resolver(target.view), design)
        host_resolver.resolve.assert_called_once_with(target.view)
        resolver_type.assert_called_once()
        with self.assertRaisesRegex(M4ParameterFixtureConfigurationError, "different target"):
            resolver(CatalogReference(WORKSPACE, "M4SdkFixture_lib", "Other", "schematic"))

        host_resolver.resolve.return_value = SimpleNamespace(
            target=CatalogReference(WORKSPACE, "M4SdkFixture_lib", "Other", "schematic"),
            design=design,
        )
        with self.assertRaisesRegex(M4ParameterFixtureConfigurationError, "window resolver"):
            resolver(target.view)

    def test_factory_assembles_adapter_store_and_service_without_caller_policy(self) -> None:
        design_type = type("Design", (), {})
        de_module = SimpleNamespace(db_uu=SimpleNamespace(Design=design_type))
        app_module = object()
        pde_app_module = object()
        adapter = object()
        design_from_window = object()
        store = SimpleNamespace(cross_process_safe=True)
        service = object()
        with (
            mock.patch.object(
                fixture_module,
                "import_module",
                side_effect=lambda name: {
                    "keysight.ads.de": de_module,
                    "keysight.ads.de.app": app_module,
                    "_pde_app": pde_app_module,
                }[name],
            ),
            mock.patch.object(
                fixture_module,
                "Ads2025DesignAdapter",
                return_value=design_from_window,
            ) as design_adapter_type,
            mock.patch.object(fixture_module, "AdsSchematicTargetResolver"),
            mock.patch.object(
                fixture_module,
                "Ads2025OrdinaryParameterWriteAdapter",
                return_value=adapter,
            ) as adapter_type,
            mock.patch.object(
                fixture_module,
                "AtomicParameterWriteReconciliationStore",
                return_value=store,
            ) as store_type,
            mock.patch.object(fixture_module, "ParameterService", return_value=service) as service_type,
        ):
            result = fixture_module.create_m4_parameter_fixture_service(WORKSPACE, JOURNAL)

        self.assertIs(result, service)
        target = adapter_type.call_args.args[0]
        registry = service_type.call_args.args[0]
        self.assertEqual(target, fixture_module._target(WORKSPACE))
        self.assertEqual(registry[M4_PARAMETER_CONSTRAINT_NAME], fixture_module._constraint(target))
        self.assertEqual(service_type.call_args.args[1:], (M4_PARAMETER_CONSTRAINT_NAME, adapter, store))
        store_type.assert_called_once_with(JOURNAL)
        design_adapter_type.assert_called_once_with(pde_app_module, design_type)

    def test_factory_rejects_unsafe_paths_and_non_posix_reconciliation(self) -> None:
        with self.assertRaisesRegex(M4ParameterFixtureConfigurationError, "outside"):
            fixture_module.create_m4_parameter_fixture_service(WORKSPACE, f"{WORKSPACE}/journal.json")

        de_module = SimpleNamespace(db_uu=SimpleNamespace(Design=type("Design", (), {})))
        with (
            mock.patch.object(
                fixture_module,
                "import_module",
                side_effect=lambda name: de_module if name == "keysight.ads.de" else object(),
            ),
            mock.patch.object(fixture_module, "Ads2025DesignAdapter", return_value=object()),
            mock.patch.object(fixture_module, "AdsSchematicTargetResolver"),
            mock.patch.object(fixture_module, "Ads2025OrdinaryParameterWriteAdapter"),
            mock.patch.object(
                fixture_module,
                "AtomicParameterWriteReconciliationStore",
                return_value=SimpleNamespace(cross_process_safe=False),
            ),
            self.assertRaisesRegex(M4ParameterFixtureConfigurationError, "cross-process safe"),
        ):
            fixture_module.create_m4_parameter_fixture_service(WORKSPACE, JOURNAL)


if __name__ == "__main__":
    unittest.main()
