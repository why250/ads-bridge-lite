"""Verify the new M4 fixture from a fresh ADS process without mutation."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from decimal import Decimal, InvalidOperation
from pathlib import Path

from keysight.ads import de
from keysight.ads.de import db_uu

WORKSPACE = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk")
LIBRARY = "M4SdkFixture_lib"
CELL = "ParameterMutation"
VIEW = "schematic"
DESIGN_NAME = f"{LIBRARY}:{CELL}:{VIEW}"
INSTANCE = "R1"
PARAMETER = "R"
BASELINE_VALUE = "1 kOhm"
OA_FILE = WORKSPACE / LIBRARY / "%Parameter%Mutation" / VIEW / "sch.oa"
_UNIT_MULTIPLIERS = {"Ohm": Decimal("1"), "kOhm": Decimal("1000"), "MOhm": Decimal("1000000")}


def _resistance_ohms(raw: str) -> Decimal:
    """Normalize the fixed fixture resistance text into Ohms."""

    parts = raw.split()
    if len(parts) != 2 or parts[1] not in _UNIT_MULTIPLIERS:
        raise RuntimeError("cold-start R1.R does not use a supported resistance unit")
    try:
        value = Decimal(parts[0]) * _UNIT_MULTIPLIERS[parts[1]]
    except InvalidOperation:
        raise RuntimeError("cold-start R1.R is not a valid decimal resistance") from None
    if not value.is_finite():
        raise RuntimeError("cold-start R1.R is not finite")
    return value


if not de.workspace_is_open():
    raise RuntimeError("the new M4 fixture workspace is not open")
active_workspace = de.active_workspace()
if Path(str(active_workspace.path)) != WORKSPACE:
    raise RuntimeError("the active workspace is not the new M4 fixture")
if not OA_FILE.is_file():
    raise RuntimeError("the new M4 fixture OA file is missing")
oa_content = OA_FILE.read_bytes()
oa_sha256 = hashlib.sha256(oa_content).hexdigest()
if not de.cellview_exists(LIBRARY, CELL, VIEW):
    raise RuntimeError("the new M4 fixture cellview is unavailable")

matching_libraries = [library for library in active_workspace.libraries if str(library.name) == LIBRARY]
if len(matching_libraries) != 1:
    raise RuntimeError("the new M4 fixture library does not resolve exactly once")
if Path(str(matching_libraries[0].path)) != WORKSPACE / LIBRARY:
    raise RuntimeError("the new M4 fixture library resolves to an unexpected path")

design = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.READ_ONLY)
identity = (str(design.lib_name), str(design.cell_name), str(design.view_name))
if identity != (LIBRARY, CELL, VIEW):
    raise RuntimeError("the cold-start design identity does not match the new M4 fixture")
instances = list(design.instances)
exact_instances = [instance for instance in instances if str(instance.inst_name) == INSTANCE]
if len(exact_instances) != 1:
    raise RuntimeError("cold-start read did not find exactly one R1 instance")
parameters = [parameter for parameter in exact_instances[0].parameters if str(parameter.name) == PARAMETER]
if len(parameters) != 1:
    raise RuntimeError("cold-start read did not find exactly one R1.R parameter")
value = str(parameters[0].value)
value_ohms = _resistance_ohms(value)
expected_ohms = _resistance_ohms(BASELINE_VALUE)
value_matches = value_ohms == expected_ohms

result = {
    "schema": "ads-bridge-m4-transactional-fixture-cold-start/1",
    "cold_start_verified": value_matches,
    "process_id": os.getpid(),
    "thread_id": threading.get_ident(),
    "workspace": str(active_workspace.path),
    "library_path": str(matching_libraries[0].path),
    "design": DESIGN_NAME,
    "instance_count": len(instances),
    "instance_names": [str(instance.inst_name) for instance in instances],
    "parameter": f"{INSTANCE}.{PARAMETER}",
    "value": value,
    "expected_value": BASELINE_VALUE,
    "normalized_value": {"value": str(value_ohms), "unit": "Ohm"},
    "value_matches": value_matches,
    "oa_sha256": oa_sha256,
    "oa_size": len(oa_content),
}
print("ADS_BRIDGE_M4_COLD_START_VERIFY=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
