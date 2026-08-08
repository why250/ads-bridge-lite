"""ADS PDE host integration for the fixed M0 read-only operations."""

from __future__ import annotations

import getpass
import os
import re
import threading
from typing import Any, Final, Mapping

from . import ads_bridge_m0_server as server
from .main_thread_dispatcher import MainThreadDispatcher


_ADS_VERSION_RE: Final = re.compile(r"(?:^|[/\\])ADS(?P<version>\d{4})(?:[/\\]|$)")
_LIFECYCLE_LOCK: Final = threading.RLock()
_DISPATCHER: MainThreadDispatcher | None = None
_HEALTH_HANDLER: Any = None
_SESSION_HANDLER: Any = None
_SCHEMATIC_HANDLER: Any = None

_WINDOW_TYPE_NAMES: Final = {
    0: "MAIN_WINDOW",
    1: "SCHEMATIC_WINDOW",
    2: "LAYOUT_WINDOW",
    3: "SYMBOL_WINDOW",
    4: "BROWSER_WINDOW",
    5: "SUBSTRATE_WINDOW",
    6: "NOTEBOOK_WINDOW",
    7: "CONFIG_VIEW_WINDOW",
}
_MAX_RESULT_TEXT: Final = 2_048


class NoActiveSchematicError(RuntimeError):
    """The fixed active-schematic read has no valid target."""


def _version_from_environment(environment: dict[str, str] | None = None) -> str | None:
    values = os.environ if environment is None else environment
    installation = values.get("HPEESOF_DIR", "")
    match = _ADS_VERSION_RE.search(installation)
    return match.group("version") if match is not None else None


def _health_snapshot(de_module: Any) -> dict[str, Any]:
    """Read the allowlisted health fields while already on the ADS GUI thread."""

    is_pde_app = bool(de_module.is_pde_app())
    workspace: dict[str, str] | None = None
    if is_pde_app and bool(de_module.workspace_is_open()):
        active_workspace = de_module.active_workspace()
        workspace_path = str(active_workspace.path)
        workspace_name = workspace_path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
        workspace = {
            "name": workspace_name,
            "path": workspace_path,
        }
    try:
        uid: int | None = os.getuid()
    except AttributeError:
        uid = None
    ads_version = _version_from_environment()
    return {
        "state": "ready" if is_pde_app else "degraded",
        "is_pde_app": is_pde_app,
        "process": {
            "pid": os.getpid(),
            "uid": uid,
            "username": getpass.getuser(),
        },
        "ads": {
            "version": ads_version,
            "pde_version": None,
        },
        "workspace": workspace,
    }


def _workspace_identity(de_module: Any) -> dict[str, str] | None:
    if not bool(de_module.workspace_is_open()):
        return None
    active_workspace = de_module.active_workspace()
    workspace_path = str(active_workspace.path)
    workspace_name = workspace_path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
    return {"name": workspace_name, "path": workspace_path}


def _window_identity(app_module: Any, pde_module: Any) -> dict[str, Any] | None:
    window = app_module.current_window()
    if window is None:
        return None
    type_code = int(window.window_type)
    type_name = _WINDOW_TYPE_NAMES.get(type_code, f"UNKNOWN_{type_code}")
    lcv_name: str | None = None
    if type_code in {1, 2, 3}:
        try:
            design_impl = pde_module.get_design_from_window(window._impl)
            lcv_name = _bounded_text(design_impl.design_name)
        except Exception:
            lcv_name = None
    return {
        "type_code": type_code,
        "type_name": type_name,
        "lcv_name": lcv_name,
    }


def _session_snapshot(de_module: Any, app_module: Any, pde_module: Any) -> dict[str, Any]:
    return {
        "is_pde_app": bool(de_module.is_pde_app()),
        "workspace": _workspace_identity(de_module),
        "current_window": _window_identity(app_module, pde_module),
    }


def _bounded_text(value: Any) -> str | None:
    try:
        return str(value)[:_MAX_RESULT_TEXT]
    except BaseException:
        return None


def _schematic_window(app_module: Any) -> tuple[Any, str]:
    window = app_module.current_window()
    if window is not None and int(window.window_type) == 1:
        return window, "current_window"

    find_windows = getattr(app_module, "find_windows_by_type", None)
    if not callable(find_windows):
        raise NoActiveSchematicError("the current window is not a schematic")
    schematic_windows = [
        candidate
        for candidate in list(find_windows(1))
        if int(candidate.window_type) == 1
    ]
    if len(schematic_windows) != 1:
        raise NoActiveSchematicError(
            "the ADS session does not identify exactly one open schematic"
        )
    return schematic_windows[0], "only_open_schematic"


def _active_schematic_design(
    app_module: Any, db_module: Any, pde_module: Any
) -> tuple[Any, str]:
    window, selection = _schematic_window(app_module)
    try:
        design_impl = pde_module.get_design_from_window(window._impl)
    except Exception as exc:
        raise NoActiveSchematicError(
            "the current schematic design is unavailable"
        ) from exc
    if not bool(design_impl.is_schematic):
        raise NoActiveSchematicError("the current design is not a schematic")
    return db_module.Design._from_impl(design_impl), selection


def _schematic_snapshot(
    de_module: Any,
    app_module: Any,
    db_module: Any,
    pde_module: Any,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    max_items = int(payload["max_items_per_section"])
    include_values = bool(payload["include_parameter_values"])
    workspace = _workspace_identity(de_module)
    if workspace is None:
        raise NoActiveSchematicError("there is no active workspace")
    design, selection = _active_schematic_design(app_module, db_module, pde_module)
    lcv_name = str(design.design_name)
    parts = lcv_name.split(":", 2)
    if len(parts) != 3:
        parts = [str(design.library_name), str(design.cell_name), str(design.view_name)]

    instance_objects = list(design.instances)
    net_objects = list(design.nets)
    instance_rows: list[dict[str, Any]] = []
    parameter_rows: list[dict[str, Any]] = []
    total_parameters = 0
    for instance in instance_objects:
        parameter_count = len(instance.parameters)
        total_parameters += parameter_count
        instance_name = str(instance.inst_name)
        definition_lcv = _bounded_text(instance.master_lcv_name.design_name)
        instance_rows.append(
            {
                "name": instance_name,
                "definition_lcv": definition_lcv,
                "parameter_count": parameter_count,
            }
        )
        for index in range(parameter_count):
            parameter = instance.parameters[index]
            parameter_rows.append(
                {
                    "owner_kind": "instance",
                    "owner": instance_name,
                    "name": _bounded_text(parameter.name),
                    "value": (
                        _bounded_text(parameter.value) if include_values else None
                    ),
                }
            )

    net_rows = [
        {"name": _bounded_text(net.name), "pin_count": None} for net in net_objects
    ]
    instance_rows.sort(key=lambda item: item["name"])
    net_rows.sort(key=lambda item: item["name"] or "")
    parameter_rows.sort(
        key=lambda item: (item["owner"], item["name"] or "")
    )
    return {
        "target": {
            "workspace_path": workspace["path"],
            "library": parts[0],
            "cell": parts[1],
            "view": parts[2],
            "lcv_name": lcv_name,
            "selection": selection,
        },
        "counts": {
            "instances": len(instance_rows),
            "nets": len(net_rows),
            "parameters": total_parameters,
        },
        "instances": instance_rows[:max_items],
        "nets": net_rows[:max_items],
        "parameters": parameter_rows[:max_items],
        "truncated": {
            "instances": len(instance_rows) > max_items,
            "nets": len(net_rows) > max_items,
            "parameters": len(parameter_rows) > max_items,
        },
    }


def _read_ads_health() -> dict[str, Any]:
    # This is the only documented ADS import used by the M0 health operation.
    # The server submits this exact function through MainThreadDispatcher.
    from keysight.ads import de

    return _health_snapshot(de)


def _read_ads_session() -> dict[str, Any]:
    import _pde_app
    from keysight.ads import de
    from keysight.ads.de import app

    return _session_snapshot(de, app, _pde_app)


def _read_active_schematic(
    payload: Mapping[str, Any],
) -> dict[str, Any] | server.OperationFailure:
    import _pde_app
    from keysight.ads import de
    from keysight.ads.de import app, db_uu

    try:
        return _schematic_snapshot(de, app, db_uu, _pde_app, payload)
    except NoActiveSchematicError:
        # ADS 2025 live probing showed that even a caught exception raised by a
        # GUI callback can leave embedded-Python background threads waiting for
        # the GIL.  Return a typed internal value and map it outside the GUI
        # callback instead.
        return server.OperationFailure(code="NO_ACTIVE_SCHEMATIC")


def start_ads_bridge(*, port: int, token: str) -> dict[str, Any]:
    """Start the health-enabled listener; call only from the ADS GUI thread."""

    global _DISPATCHER, _HEALTH_HANDLER, _SESSION_HANDLER, _SCHEMATIC_HANDLER
    with _LIFECYCLE_LOCK:
        created = False
        if _DISPATCHER is None:
            _DISPATCHER = MainThreadDispatcher.from_ads()
            _HEALTH_HANDLER = _read_ads_health
            _SESSION_HANDLER = _read_ads_session
            _SCHEMATIC_HANDLER = _read_active_schematic
            created = True
        try:
            status = server.start_server(
                port=port,
                token=token,
                dispatcher=_DISPATCHER,
                health_handler=_HEALTH_HANDLER,
                session_handler=_SESSION_HANDLER,
                schematic_handler=_SCHEMATIC_HANDLER,
            )
        except BaseException:
            if created and _DISPATCHER is not None:
                _DISPATCHER.close(timeout=2.0)
                _DISPATCHER = None
                _HEALTH_HANDLER = None
                _SESSION_HANDLER = None
                _SCHEMATIC_HANDLER = None
            raise
        return {
            **status,
            "dispatcher": _DISPATCHER.probe(),
        }


def ads_bridge_status() -> dict[str, Any]:
    with _LIFECYCLE_LOCK:
        status = server.server_status()
        status["dispatcher"] = (
            _DISPATCHER.probe() if _DISPATCHER is not None else {"available": False}
        )
        return status


def stop_ads_bridge(*, timeout: float = 5.0) -> dict[str, Any]:
    """Stop the loopback listener and its owned dispatcher."""

    global _DISPATCHER, _HEALTH_HANDLER, _SESSION_HANDLER, _SCHEMATIC_HANDLER
    with _LIFECYCLE_LOCK:
        status = server.stop_server(timeout=timeout)
        dispatcher = _DISPATCHER
        _DISPATCHER = None
        _HEALTH_HANDLER = None
        _SESSION_HANDLER = None
        _SCHEMATIC_HANDLER = None
        if dispatcher is not None:
            dispatcher.close(timeout=min(float(timeout), 2.0))
        return status


__all__ = ["ads_bridge_status", "start_ads_bridge", "stop_ads_bridge"]
