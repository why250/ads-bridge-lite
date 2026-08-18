"""Read the preserved M4 smoke workspace after an ADS restart."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

import _pde_app
from keysight.ads import de
from keysight.ads.de import app, db_uu

WORKSPACE = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk-pre-m4-074870ee4186da9b")
LIBRARY = "M4SdkFixture_lib"
CELL = "ParameterMutation"
VIEW = "schematic"
INSTANCE = "R1"
PARAMETER = "R"
EXPECTED_OHMS = Decimal("1000")
_UNIT_MULTIPLIERS = {
    "Ohm": Decimal("1"),
    "kOhm": Decimal("1000"),
    "MOhm": Decimal("1000000"),
}


def _resistance_ohms(raw: str) -> Decimal:
    """Normalize the fixed fixture resistance into Ohms."""

    parts = raw.split()
    if len(parts) != 2 or parts[1] not in _UNIT_MULTIPLIERS:
        raise RuntimeError("R1.R does not use a supported resistance unit")
    try:
        value = Decimal(parts[0]) * _UNIT_MULTIPLIERS[parts[1]]
    except InvalidOperation:
        raise RuntimeError("R1.R is not a valid decimal resistance") from None
    if not value.is_finite():
        raise RuntimeError("R1.R is not finite")
    return value


if not de.workspace_is_open():
    raise RuntimeError("open the preserved M4 smoke workspace first")
active_workspace = de.active_workspace()
if Path(str(active_workspace.path)) != WORKSPACE:
    raise RuntimeError("the active workspace is not the preserved M4 smoke workspace")

window = app.current_window()
if window is None:
    raise RuntimeError("open the ParameterMutation schematic first")
design_impl = _pde_app.get_design_from_window(window._impl)
if design_impl is None:
    raise RuntimeError("open the ParameterMutation schematic first")
design = db_uu.Design._from_impl(design_impl)
identity = (str(design.lib_name), str(design.cell_name), str(design.view_name))
if identity != (LIBRARY, CELL, VIEW):
    raise RuntimeError("the active design is not the preserved M4 smoke schematic")

instances = [instance for instance in design.instances if str(instance.inst_name) == INSTANCE]
if len(instances) != 1:
    raise RuntimeError("the active schematic does not contain exactly one R1")
parameters = [parameter for parameter in instances[0].parameters if str(parameter.name) == PARAMETER]
if len(parameters) != 1:
    raise RuntimeError("R1 does not contain exactly one R parameter")

raw_value = str(parameters[0].value)
value_ohms = _resistance_ohms(raw_value)
if value_ohms != EXPECTED_OHMS:
    raise RuntimeError("the restored resistance is not 1000 Ohm after restart")

result = {
    "schema": "ads-bridge-m4-smoke-restart-read/1",
    "restart_restore_verified": True,
    "parameter": "R1.R",
    "raw_value": raw_value,
    "normalized_value": {"value": str(value_ohms), "unit": "Ohm"},
}
print("ADS_BRIDGE_M4_RESTART_VERIFY=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
