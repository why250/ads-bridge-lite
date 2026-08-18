"""Diagnose the fixed M4 fixture binding inside ADS without changing state."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

from keysight.ads import de
from keysight.ads.de import app, db_uu

WORKSPACE = Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1_wrk")
LIBRARY = "R0Disposable_lib"
CELL = "ParameterMutation"
VIEW = "schematic"
DESIGN_NAME = f"{LIBRARY}:{CELL}:{VIEW}"
OA_FILE = WORKSPACE / LIBRARY / "%Parameter%Mutation" / VIEW / "sch.oa"
MAX_ITEMS = 500


def _error(exc: BaseException) -> dict[str, str]:
    """Return one bounded diagnostic error without a traceback."""

    return {"type": type(exc).__name__, "message": str(exc)[:500]}


def _optional_text(value: object, name: str) -> str | None:
    """Read one optional non-callable object attribute as bounded text."""

    try:
        result = getattr(value, name)
    except BaseException:
        return None
    if callable(result):
        return None
    return str(result)[:1000]


def _bounded(value: object) -> list[Any]:
    """Materialize at most the fixed diagnostic item limit."""

    result: list[Any] = []
    for item in value:  # type: ignore[attr-defined]
        if len(result) >= MAX_ITEMS:
            raise RuntimeError("ADS diagnostic collection exceeds its fixed item limit")
        result.append(item)
    return result


def _catalog_snapshot(workspace: object) -> dict[str, object]:
    """Read only the exact library/cell/view catalog identities."""

    matches: list[dict[str, object]] = []
    for library in _bounded(workspace.libraries):
        if str(library.name) != LIBRARY:
            continue
        cells: list[dict[str, object]] = []
        for cell in _bounded(library.cells):
            if str(cell.name) != CELL:
                continue
            views = [str(view.name) for view in _bounded(cell.views)]
            cells.append({"name": CELL, "views": views})
        matches.append(
            {
                "name": LIBRARY,
                "path": _optional_text(library, "path"),
                "directory": _optional_text(library, "directory"),
                "location": _optional_text(library, "location"),
                "cells": cells,
            }
        )
    return {"matching_library_count": len(matches), "matches": matches}


def _design_snapshot(design: object) -> dict[str, object]:
    """Read identities, section counts, and only the exact R1 parameter values."""

    instances = _bounded(design.instances)
    nets = _bounded(design.nets)
    exact_instances: list[dict[str, object]] = []
    for instance in instances:
        if str(instance.inst_name) != "R1":
            continue
        parameters = [
            {"name": str(parameter.name), "value": str(parameter.value)}
            for parameter in _bounded(instance.parameters)
            if str(parameter.name) == "R"
        ]
        exact_instances.append({"name": "R1", "parameters": parameters})
    return {
        "identity": {
            "library": str(design.lib_name),
            "cell": str(design.cell_name),
            "view": str(design.view_name),
        },
        "is_schematic": design.is_schematic,
        "instance_count": len(instances),
        "instance_names": [str(instance.inst_name) for instance in instances],
        "net_count": len(nets),
        "r1": exact_instances,
    }


def _current_window_snapshot() -> dict[str, object]:
    """Resolve the existing ADS window through the version-locked read adapter path."""

    window = app.current_window()
    if window is None:
        return {"available": False}
    result: dict[str, object] = {
        "available": True,
        "window_type": getattr(window, "window_type", None),
    }
    try:
        import _pde_app

        design_impl = _pde_app.get_design_from_window(window._impl)
        if design_impl is None:
            result["design"] = None
        else:
            result["design"] = _design_snapshot(db_uu.Design._from_impl(design_impl))
    except BaseException as exc:
        result["error"] = _error(exc)
    return result


def _open_design_snapshot() -> dict[str, object]:
    """Open the exact cellview read-only and inspect its bounded public collections."""

    try:
        design = db_uu.open_design(DESIGN_NAME, de.db.DesignMode.READ_ONLY)
        return {"ok": True, "design": _design_snapshot(design)}
    except BaseException as exc:
        return {"ok": False, "error": _error(exc)}


workspace_open = bool(de.workspace_is_open())
active_workspace = de.active_workspace() if workspace_open else None
result: dict[str, object] = {
    "schema": "ads-bridge-m4-fixture-binding-diagnostic/1",
    "thread_id": threading.get_ident(),
    "expected_workspace": str(WORKSPACE),
    "workspace_open": workspace_open,
    "active_workspace": None if active_workspace is None else str(active_workspace.path),
    "oa_file": {
        "path": str(OA_FILE),
        "exists": OA_FILE.is_file(),
        "size": OA_FILE.stat().st_size if OA_FILE.is_file() else None,
        "sha256": hashlib.sha256(OA_FILE.read_bytes()).hexdigest() if OA_FILE.is_file() else None,
    },
    "cellview_exists": bool(de.cellview_exists(LIBRARY, CELL, VIEW)),
    "catalog": None if active_workspace is None else _catalog_snapshot(active_workspace),
    "current_window": _current_window_snapshot(),
    "open_design_read_only": _open_design_snapshot(),
}
print("ADS_BRIDGE_M4_BINDING_DIAGNOSTIC=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
