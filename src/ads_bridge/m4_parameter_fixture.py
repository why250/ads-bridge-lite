"""Server-owned ADS 2025 assembly for the single M4 disposable parameter fixture."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from pathlib import PurePosixPath
from typing import Final

from ads_bridge.ads2025 import Ads2025DesignAdapter
from ads_bridge.ads2025_parameter_write import Ads2025OrdinaryParameterWriteAdapter
from ads_bridge.catalog import CatalogReference
from ads_bridge.parameter_reconciliation import AtomicParameterWriteReconciliationStore
from ads_bridge.parameter_service import ParameterService
from ads_bridge.parameter_validation import (
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValueKind,
    UnitConversion,
)
from ads_bridge.targeting import AdsSchematicTargetResolver

M4_PARAMETER_CONSTRAINT_NAME: Final = "fixture.m4_sdk.r1.resistance"
M4_PARAMETER_CONSTRAINT_PROVENANCE: Final = "ads-bridge-m4-transactional-fixture/1"
_LIBRARY: Final = "M4SdkFixture_lib"
_CELL: Final = "ParameterMutation"
_VIEW: Final = "schematic"
_INSTANCE: Final = "R1"
_PARAMETER: Final = "R"
_DEFINITION_LIBRARY: Final = "ads_rflib"
_DEFINITION_CELL: Final = "R"
_DEFINITION_VIEW: Final = "symbol"


class M4ParameterFixtureConfigurationError(ValueError):
    """The fixed M4 fixture cannot be assembled safely on this ADS host."""


def _attribute(value: object, name: str) -> object:
    return getattr(value, name)


def _posix_path(value: str, *, field: str) -> PurePosixPath:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    path = PurePosixPath(value)
    if not path.is_absolute() or path == PurePosixPath("/") or ".." in path.parts or path.as_posix() != value:
        raise M4ParameterFixtureConfigurationError(f"{field} must be a canonical non-root absolute POSIX path")
    return path


def _target(workspace_path: str) -> ParameterTarget:
    view = CatalogReference(workspace_path, _LIBRARY, _CELL, _VIEW)
    definition = CatalogReference(
        workspace_path,
        _DEFINITION_LIBRARY,
        _DEFINITION_CELL,
        _DEFINITION_VIEW,
    )
    return ParameterTarget(view, _INSTANCE, _PARAMETER, definition)


def _constraint(target: ParameterTarget) -> ParameterConstraint:
    return ParameterConstraint(
        name=M4_PARAMETER_CONSTRAINT_NAME,
        provenance=M4_PARAMETER_CONSTRAINT_PROVENANCE,
        target=target,
        value_kind=ParameterValueKind.DECIMAL,
        writable=True,
        canonical_unit="Ohm",
        units=(
            UnitConversion("Ohm", "1"),
            UnitConversion("kOhm", "1000"),
            UnitConversion("MOhm", "1000000"),
        ),
        minimum="1",
        maximum="10000000",
    )


def _design_resolver(
    de_module: object,
    app_module: object,
    design_from_window: Callable[[object], object],
    target: ParameterTarget,
) -> Callable[[CatalogReference], object]:
    target_resolver = AdsSchematicTargetResolver(
        de_module,
        app_module,
        design_from_window=design_from_window,
    )

    def resolve(reference: CatalogReference) -> object:
        if reference != target.view:
            raise M4ParameterFixtureConfigurationError("ADS design resolver received a different target")
        resolved = target_resolver.resolve(reference)
        if resolved.target != reference:
            raise M4ParameterFixtureConfigurationError("ADS window resolver returned a different target")
        return resolved.design

    return resolve


def create_m4_parameter_fixture_service(
    workspace_path: str,
    reconciliation_state_file: str,
) -> ParameterService:
    """Assemble the only M4 typed write service from fixed server-owned policy."""

    workspace = _posix_path(workspace_path, field="workspace_path")
    journal = _posix_path(reconciliation_state_file, field="reconciliation_state_file")
    if journal == workspace or workspace in journal.parents:
        raise M4ParameterFixtureConfigurationError("reconciliation state must be outside the design workspace")

    try:
        de_module = import_module("keysight.ads.de")
        app_module = import_module("keysight.ads.de.app")
        pde_app_module = import_module("_pde_app")
        db_uu_module = _attribute(de_module, "db_uu")
        design_type = _attribute(db_uu_module, "Design")
        design_from_window = Ads2025DesignAdapter(pde_app_module, design_type)
    except BaseException:
        raise M4ParameterFixtureConfigurationError("ADS 2025 parameter fixture dependencies are unavailable") from None

    target = _target(workspace_path)
    constraint = _constraint(target)
    registry = ParameterConstraintRegistry((constraint,))
    adapter = Ads2025OrdinaryParameterWriteAdapter(
        target,
        de_module,
        db_uu_module,
        _design_resolver(de_module, app_module, design_from_window, target),
    )
    reconciliation_store = AtomicParameterWriteReconciliationStore(reconciliation_state_file)
    if not reconciliation_store.cross_process_safe:
        raise M4ParameterFixtureConfigurationError("the M4 reconciliation store is not cross-process safe")
    return ParameterService(
        registry,
        M4_PARAMETER_CONSTRAINT_NAME,
        adapter,
        reconciliation_store,
    )


__all__ = [
    "M4_PARAMETER_CONSTRAINT_NAME",
    "M4_PARAMETER_CONSTRAINT_PROVENANCE",
    "M4ParameterFixtureConfigurationError",
    "create_m4_parameter_fixture_service",
]
