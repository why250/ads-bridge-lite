"""Server-owned operations for the user-approved MyWorkspace target."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from importlib import import_module
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Final, SupportsFloat, cast

from ads_bridge._json import JSONValue
from ads_bridge.ads2025 import Ads2025DesignAdapter
from ads_bridge.ads2025_parameter_write import Ads2025OrdinaryParameterWriteAdapter
from ads_bridge.catalog import CatalogReference
from ads_bridge.dispatcher import OperationHandler
from ads_bridge.errors import BridgeError, ErrorLayer
from ads_bridge.operations import OperationRegistry, OperationSpec, RiskLevel
from ads_bridge.parameter_handler import TYPED_PARAMETER_OPERATION_REGISTRY
from ads_bridge.parameter_service import ParameterService
from ads_bridge.parameter_validation import (
    ParameterConstraint,
    ParameterConstraintRegistry,
    ParameterTarget,
    ParameterValueKind,
    UnitConversion,
)
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.schema import EMPTY_OBJECT_SCHEMA
from ads_bridge.targeting import AdsSchematicTargetResolver

M4_MYWORKSPACE_CONSTRAINT_NAME: Final = "myworkspace.bjt_iv.src3.vac"
M4_MYWORKSPACE_CONSTRAINT_PROVENANCE: Final = "ads-bridge-user-approved-myworkspace-src3-vac/1"
M4_MYWORKSPACE_PATH: Final = "/home/userone/Desktop/MyWorkspace_wrk"
M5_SIMULATION_OPERATION: Final = "simulation.run"
M5_SIMULATION_RESULT_SCHEMA: Final = "ads-bridge-m5-simulation-result/1"
M5_SIMULATION_DATASET_NAME: Final = "m5_minimal"
M5_SIMULATION_VARBLOCK: Final = "Sweep1.DC1.DC"
M5_SIMULATION_VARIABLE: Final = "IC.i"
M5_SIMULATION_IBB_AMPERES: Final = 20e-6
M5_SIMULATION_VCE_VOLTS: Final = 0.0
_LIBRARY: Final = "MyLibrary_lib"
_CELL: Final = "BJT_IV_Gm_PowerCalcs"
_VIEW: Final = "schematic"
_INSTANCE: Final = "SRC3"
_PARAMETER: Final = "Vac"
_DEFINITION_LIBRARY: Final = "ads_sources"
_DEFINITION_CELL: Final = "V_AC"
_DEFINITION_VIEW: Final = "symbol"

M5_SIMULATION_OPERATION_SPEC: Final = OperationSpec(
    M5_SIMULATION_OPERATION,
    RiskLevel.RUN,
    30_000,
    True,
    EMPTY_OBJECT_SCHEMA,
)

M5_TYPED_SDK_OPERATION_REGISTRY: Final = OperationRegistry(
    (*TYPED_PARAMETER_OPERATION_REGISTRY.values(), M5_SIMULATION_OPERATION_SPEC)
)


class M4MyWorkspaceConfigurationError(ValueError):
    """The approved MyWorkspace parameter service cannot be assembled safely."""


def _attribute(value: object, name: str) -> object:
    return getattr(value, name)


def _callable_attribute(value: object, name: str) -> Callable[..., object]:
    candidate = _attribute(value, name)
    if not callable(candidate):
        raise TypeError(f"ADS simulation dependency {name} is not callable")
    return cast(Callable[..., object], candidate)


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


def create_m4_myworkspace_src3_vac_service() -> ParameterService:
    """Assemble the only user-approved typed write service for MyWorkspace."""

    _posix_path(M4_MYWORKSPACE_PATH, field="workspace_path")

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
    return ParameterService(
        registry,
        M4_MYWORKSPACE_CONSTRAINT_NAME,
        adapter,
    )


def _create_m5_simulation_handler(
    resolve_design: Callable[[], object],
    circuit_simulator_factory: Callable[[], object],
    open_dataset_for_reading: Callable[[str], object],
) -> OperationHandler:
    """Create the one fixed design-to-DC-value operation used by M5."""

    def handle(request: RequestEnvelope) -> dict[str, JSONValue] | BridgeError:
        if (
            not isinstance(request, RequestEnvelope)
            or request.operation != M5_SIMULATION_OPERATION
            or request.payload
        ):
            return BridgeError.from_code(
                "INVALID_REQUEST",
                "The fixed M5 simulation operation requires an empty payload.",
            )

        phase = "resolve_design"
        try:
            design = resolve_design()
            phase = "generate_netlist"
            netlist = _callable_attribute(design, "generate_netlist")()
            if not isinstance(netlist, str) or not netlist.strip():
                raise ValueError("ADS returned an empty simulation netlist")

            phase = "run_simulation"
            with TemporaryDirectory(prefix="ads-bridge-m5-") as output_directory:
                output = Path(output_directory)
                simulator = circuit_simulator_factory()
                _callable_attribute(simulator, "run_netlist")(
                    netlist,
                    output_dir=output_directory,
                    working_dir=output_directory,
                    output_file=str(output / f"{M5_SIMULATION_DATASET_NAME}.log"),
                    netlist_file=str(output / f"{M5_SIMULATION_DATASET_NAME}.ckt"),
                    rel_data_dir=str(Path(M4_MYWORKSPACE_PATH) / "data"),
                    dataset_name=M5_SIMULATION_DATASET_NAME,
                )

                phase = "locate_dataset"
                dataset_path = output / f"{M5_SIMULATION_DATASET_NAME}.ds"
                if not dataset_path.is_file():
                    raise FileNotFoundError("ADS did not create the requested dataset")

                phase = "read_result"
                dataset_context = open_dataset_for_reading(str(dataset_path))
                dataset = _callable_attribute(dataset_context, "__enter__")()
                try:
                    varblock_names = tuple(cast(Iterable[object], _attribute(dataset, "varblock_names")))
                    if M5_SIMULATION_VARBLOCK not in varblock_names:
                        raise KeyError("the expected DC variable block is absent")
                    varblock = _callable_attribute(dataset, "__getitem__")(M5_SIMULATION_VARBLOCK)
                    frame = _callable_attribute(varblock, "to_dataframe")()
                    locator = _attribute(frame, "loc")
                    raw_value = _callable_attribute(locator, "__getitem__")(
                        ((M5_SIMULATION_IBB_AMPERES, M5_SIMULATION_VCE_VOLTS), M5_SIMULATION_VARIABLE)
                    )
                    value_amperes = float(cast(SupportsFloat, raw_value))
                    if not math.isfinite(value_amperes):
                        raise ValueError("the expected DC result is not finite")
                finally:
                    _callable_attribute(dataset_context, "__exit__")(None, None, None)

            return {
                "schema": M5_SIMULATION_RESULT_SCHEMA,
                "operation": M5_SIMULATION_OPERATION,
                "target": _target().view.to_dict(),
                "simulation_completed": True,
                "dataset_name": f"{M5_SIMULATION_DATASET_NAME}.ds",
                "varblock": M5_SIMULATION_VARBLOCK,
                "ibb_amperes": M5_SIMULATION_IBB_AMPERES,
                "vce_volts": M5_SIMULATION_VCE_VOLTS,
                "variable": M5_SIMULATION_VARIABLE,
                "value_amperes": value_amperes,
            }
        except Exception:
            return BridgeError.from_code(
                "ADS_SIMULATION_FAILED",
                "The fixed ADS simulation did not complete and return the expected DC result.",
                details={"phase": phase},
                layer=ErrorLayer.ADS,
                retryable=False,
            )

    return handle


def create_m5_myworkspace_simulation_handler() -> OperationHandler:
    """Bind the fixed M5 simulation operation to the running ADS 2025 GUI."""

    _posix_path(M4_MYWORKSPACE_PATH, field="workspace_path")
    try:
        de_module = import_module("keysight.ads.de")
        app_module = import_module("keysight.ads.de.app")
        pde_app_module = import_module("_pde_app")
        edatoolbox_ads_module = import_module("keysight.edatoolbox.ads")
        dataset_module = import_module("keysight.ads.dataset")
        db_uu_module = _attribute(de_module, "db_uu")
        design_type = _attribute(db_uu_module, "Design")
        design_from_window = Ads2025DesignAdapter(pde_app_module, design_type)
        target = _target()
        design_resolver = _design_resolver(de_module, app_module, design_from_window, target)
        simulator_type = _callable_attribute(edatoolbox_ads_module, "CircuitSimulator")
        open_dataset = _callable_attribute(dataset_module, "open_dataset_for_reading")
    except Exception:
        raise M4MyWorkspaceConfigurationError("ADS 2025 simulation dependencies are unavailable") from None

    return _create_m5_simulation_handler(
        lambda: design_resolver(target.view),
        simulator_type,
        open_dataset,
    )


__all__ = [
    "M4_MYWORKSPACE_CONSTRAINT_NAME",
    "M4_MYWORKSPACE_CONSTRAINT_PROVENANCE",
    "M4_MYWORKSPACE_PATH",
    "M5_SIMULATION_OPERATION",
    "M5_SIMULATION_OPERATION_SPEC",
    "M5_SIMULATION_RESULT_SCHEMA",
    "M5_TYPED_SDK_OPERATION_REGISTRY",
    "M4MyWorkspaceConfigurationError",
    "create_m4_myworkspace_src3_vac_service",
    "create_m5_myworkspace_simulation_handler",
]
