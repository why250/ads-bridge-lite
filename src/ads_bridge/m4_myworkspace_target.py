"""Server-owned M4 service for the user-approved MyWorkspace SRC3.Vac target."""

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

M4_MYWORKSPACE_CONSTRAINT_NAME: Final = "myworkspace.bjt_iv.src3.vac"
M4_MYWORKSPACE_CONSTRAINT_PROVENANCE: Final = "ads-bridge-user-approved-myworkspace-src3-vac/1"
M4_MYWORKSPACE_PATH: Final = "/home/userone/Desktop/MyWorkspace_wrk"
_LIBRARY: Final = "MyLibrary_lib"
_CELL: Final = "BJT_IV_Gm_PowerCalcs"
_VIEW: Final = "schematic"
_INSTANCE: Final = "SRC3"
_PARAMETER: Final = "Vac"
_DEFINITION_LIBRARY: Final = "ads_sources"
_DEFINITION_CELL: Final = "V_AC"
_DEFINITION_VIEW: Final = "symbol"


class M4MyWorkspaceConfigurationError(ValueError):
    """The approved MyWorkspace parameter service cannot be assembled safely."""


def _attribute(value: object, name: str) -> object:
    return getattr(value, name)


def _posix_path(value: str, *, field: str) -> PurePosixPath:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    path = PurePosixPath(value)
    if not path.is_absolute() or path == PurePosixPath("/") or ".." in path.parts or path.as_posix() != value:
        raise M4MyWorkspaceConfigurationError(f"{field} must be a canonical non-root absolute POSIX path")
    return path


def _target() -> ParameterTarget:
    workspace_path = M4_MYWORKSPACE_PATH
    return ParameterTarget(
        CatalogReference(workspace_path, _LIBRARY, _CELL, _VIEW),
        _INSTANCE,
        _PARAMETER,
        CatalogReference(
            workspace_path,
            _DEFINITION_LIBRARY,
            _DEFINITION_CELL,
            _DEFINITION_VIEW,
        ),
    )


def _constraint(target: ParameterTarget) -> ParameterConstraint:
    return ParameterConstraint(
        name=M4_MYWORKSPACE_CONSTRAINT_NAME,
        provenance=M4_MYWORKSPACE_CONSTRAINT_PROVENANCE,
        target=target,
        value_kind=ParameterValueKind.DECIMAL,
        writable=True,
        canonical_unit="V",
        units=(
            UnitConversion("V", "1"),
            UnitConversion("mV", "0.001"),
            UnitConversion("uV", "0.000001"),
        ),
        minimum="0",
        maximum="10",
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
            raise M4MyWorkspaceConfigurationError("ADS design resolver received a different target")
        resolved = target_resolver.resolve(reference)
        if resolved.target != reference:
            raise M4MyWorkspaceConfigurationError("ADS window resolver returned a different target")
        return resolved.design

    return resolve


def create_m4_myworkspace_src3_vac_service(reconciliation_state_file: str) -> ParameterService:
    """Assemble the only user-approved typed write service for MyWorkspace."""

    workspace = _posix_path(M4_MYWORKSPACE_PATH, field="workspace_path")
    journal = _posix_path(reconciliation_state_file, field="reconciliation_state_file")
    if journal == workspace or workspace in journal.parents:
        raise M4MyWorkspaceConfigurationError("reconciliation state must be outside the design workspace")

    try:
        de_module = import_module("keysight.ads.de")
        app_module = import_module("keysight.ads.de.app")
        pde_app_module = import_module("_pde_app")
        db_uu_module = _attribute(de_module, "db_uu")
        design_type = _attribute(db_uu_module, "Design")
        design_from_window = Ads2025DesignAdapter(pde_app_module, design_type)
    except BaseException:
        raise M4MyWorkspaceConfigurationError("ADS 2025 parameter service dependencies are unavailable") from None

    target = _target()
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
        raise M4MyWorkspaceConfigurationError("the M4 reconciliation store is not cross-process safe")
    return ParameterService(
        registry,
        M4_MYWORKSPACE_CONSTRAINT_NAME,
        adapter,
        reconciliation_store,
    )


__all__ = [
    "M4_MYWORKSPACE_CONSTRAINT_NAME",
    "M4_MYWORKSPACE_CONSTRAINT_PROVENANCE",
    "M4_MYWORKSPACE_PATH",
    "M4MyWorkspaceConfigurationError",
    "create_m4_myworkspace_src3_vac_service",
]
