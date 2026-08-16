"""Explicit, idempotent read-only attach for one running ADS 2025 process."""

from __future__ import annotations

import getpass
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import import_module
from types import MappingProxyType
from typing import Final
from uuid import uuid4

from ads_bridge._json import JSONValue
from ads_bridge.addon import QT_BACKEND, addon_status, start_addon
from ads_bridge.ads2025 import create_ads2025_read_facade
from ads_bridge.dispatcher import OperationHandler
from ads_bridge.operations import DEFAULT_OPERATION_REGISTRY, RAW_DEMO_OPERATION_REGISTRY, OperationRegistry
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.reports import HealthReport, HealthState
from ads_bridge.script_execution import create_script_handler

MANUAL_ATTACH_SCHEMA: Final = "ads-bridge-manual-attach/1"
_ATTACH_MODE: Final = "manual_console"
_RAW_DEMO_ATTACH_MODE: Final = "manual_console_raw_demo"
_READ_ONLY_OPERATIONS: Final = (
    "health",
    "session.inspect",
    "catalog.list",
    "schematic.inspect_active",
    "schematic.inspect",
)
_VERSION_PATTERN: Final = re.compile(r"(?:^|[/\\])ADS(?P<version>\d{4})(?:[/\\]|$)")


@dataclass(frozen=True)
class _ManualAttachSession:
    socket_path: str
    instance_id: str
    started_at: str
    handlers: Mapping[str, OperationHandler]
    attach_mode: str
    registry: OperationRegistry


_MANUAL_SESSION: _ManualAttachSession | None = None


def _call_boolean(value: object, name: str) -> bool:
    function = _attribute(value, name)
    if not callable(function):
        raise RuntimeError("ADS 2025 health dependency is unavailable")
    result = function()
    if type(result) is not bool:
        raise RuntimeError("ADS 2025 health dependency returned an invalid value")
    return result


def _attribute(value: object, name: str) -> object:
    return getattr(value, name)


def _build_health_handler(de_module: object, *, instance_id: str, started_at: str) -> OperationHandler:
    def health(_request: RequestEnvelope) -> dict[str, JSONValue]:
        is_pde_app = _call_boolean(de_module, "is_pde_app")
        workspace_name: str | None = None
        workspace_path: str | None = None
        if is_pde_app and _call_boolean(de_module, "workspace_is_open"):
            active_workspace = _attribute(de_module, "active_workspace")
            if not callable(active_workspace):
                raise RuntimeError("ADS 2025 active workspace dependency is unavailable")
            workspace_path = str(_attribute(active_workspace(), "path"))
            workspace_name = workspace_path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
        installation = os.environ.get("HPEESOF_DIR", "")
        version_match = _VERSION_PATTERN.search(installation)
        getuid = getattr(os, "getuid", None)
        user_id = None if getuid is None else getuid()
        report = HealthReport(
            state=HealthState.READY if is_pde_app else HealthState.DEGRADED,
            server_instance_id=instance_id,
            started_at=started_at,
            process_id=os.getpid(),
            user_id=user_id,
            username=getpass.getuser(),
            is_pde_app=is_pde_app,
            ads_version=None if version_match is None else version_match.group("version"),
            pde_version=None,
            workspace_name=workspace_name,
            workspace_path=workspace_path,
            dispatcher_available=True,
            dispatcher_backend=QT_BACKEND,
        )
        return report.to_dict()

    return health


def _new_session(socket_path: str, *, raw_demo: bool) -> _ManualAttachSession:
    de_module = import_module("keysight.ads.de")
    facade = create_ads2025_read_facade()
    read_handlers = dict(facade.handlers)
    if tuple(read_handlers) != _READ_ONLY_OPERATIONS[1:]:
        raise RuntimeError("ADS 2025 read facade operation set is incompatible")
    instance_id = str(uuid4())
    started_at = datetime.now(UTC).isoformat()
    handlers: dict[str, OperationHandler] = {
        "health": _build_health_handler(de_module, instance_id=instance_id, started_at=started_at),
        **read_handlers,
    }
    if raw_demo:
        handlers["script.execute"] = create_script_handler()
    expected_operations = (*_READ_ONLY_OPERATIONS, "script.execute") if raw_demo else _READ_ONLY_OPERATIONS
    if tuple(handlers) != expected_operations:
        raise RuntimeError("manual attach operation set changed unexpectedly")
    return _ManualAttachSession(
        socket_path=socket_path,
        instance_id=instance_id,
        started_at=started_at,
        handlers=MappingProxyType(handlers),
        attach_mode=_RAW_DEMO_ATTACH_MODE if raw_demo else _ATTACH_MODE,
        registry=RAW_DEMO_OPERATION_REGISTRY if raw_demo else DEFAULT_OPERATION_REGISTRY,
    )


def _attach_result(
    status: Mapping[str, JSONValue],
    *,
    session: _ManualAttachSession,
    already_running: bool,
) -> dict[str, JSONValue]:
    result = dict(status)
    result["attach_schema"] = MANUAL_ATTACH_SCHEMA
    result["attach_mode"] = session.attach_mode
    result["already_running"] = already_running
    return result


def _manual_attach(socket_path: str, *, raw_demo: bool) -> dict[str, JSONValue]:
    global _MANUAL_SESSION

    if not isinstance(socket_path, str) or not socket_path:
        raise ValueError("manual attach socket_path must be a non-empty string")
    expected_mode = _RAW_DEMO_ATTACH_MODE if raw_demo else _ATTACH_MODE
    current = addon_status()
    if current.get("running") is True:
        if _MANUAL_SESSION is None:
            raise RuntimeError("a Bridge endpoint not owned by manual attach is already running")
        if _MANUAL_SESSION.socket_path != socket_path or current.get("socket_path") != socket_path:
            raise RuntimeError("a different manual Bridge endpoint is already running")
        if _MANUAL_SESSION.attach_mode != expected_mode:
            raise RuntimeError("a different manual Bridge mode is already running")
        return _attach_result(current, session=_MANUAL_SESSION, already_running=True)
    if current.get("running") is not False:
        raise RuntimeError("Bridge lifecycle returned an invalid stopped status")

    session = _new_session(socket_path, raw_demo=raw_demo)
    started = start_addon(socket_path, session.handlers, registry=session.registry)
    if started.get("running") is not True or started.get("socket_path") != socket_path:
        raise RuntimeError("manual Bridge endpoint did not report the expected ready state")
    _MANUAL_SESSION = session
    return _attach_result(started, session=session, already_running=False)


def manual_attach_readonly(socket_path: str) -> dict[str, JSONValue]:
    """Attach the fixed read-only Bridge once from the ADS Interactive Python Console.

    A duplicate call in the same ADS process returns the existing endpoint status.
    An endpoint not owned by this module is never adopted or replaced.
    """

    return _manual_attach(socket_path, raw_demo=False)


def manual_attach_raw_demo(socket_path: str) -> dict[str, JSONValue]:
    """Explicitly attach the development-only D0 endpoint with arbitrary Python execution.

    This opt-in mode keeps the five read handlers and adds ``script.execute``. It is
    intended only for a single-user controlled demo and is not a security sandbox.
    """

    return _manual_attach(socket_path, raw_demo=True)


__all__ = ["MANUAL_ATTACH_SCHEMA", "manual_attach_raw_demo", "manual_attach_readonly"]
