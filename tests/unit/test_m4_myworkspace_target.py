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
    M4MyWorkspaceConfigurationError,
)
from ads_bridge.parameter_validation import ParameterValueKind  # noqa: E402

JOURNAL = "/home/userone/.local/share/ads-bridge/manual/state/myworkspace-src3-vac-reconciliation.json"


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
        store = SimpleNamespace(cross_process_safe=True)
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
            mock.patch.object(
                target_module,
                "AtomicParameterWriteReconciliationStore",
                return_value=store,
            ) as store_type,
            mock.patch.object(target_module, "ParameterService", return_value=service) as service_type,
        ):
            result = target_module.create_m4_myworkspace_src3_vac_service(JOURNAL)

        self.assertIs(result, service)
        target = adapter_type.call_args.args[0]
        registry = service_type.call_args.args[0]
        self.assertEqual(target, target_module._target())
        self.assertEqual(registry[M4_MYWORKSPACE_CONSTRAINT_NAME], target_module._constraint(target))
        self.assertEqual(service_type.call_args.args[1:], (M4_MYWORKSPACE_CONSTRAINT_NAME, adapter, store))
        store_type.assert_called_once_with(JOURNAL)

    def test_factory_rejects_journal_inside_workspace(self) -> None:
        with self.assertRaisesRegex(M4MyWorkspaceConfigurationError, "outside"):
            target_module.create_m4_myworkspace_src3_vac_service(f"{M4_MYWORKSPACE_PATH}/journal.json")


if __name__ == "__main__":
    unittest.main()
