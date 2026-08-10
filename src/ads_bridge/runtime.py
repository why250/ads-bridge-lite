"""Versioned ADS 2025 release entry point consumed by the fixed loader."""

from __future__ import annotations

import getpass
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import import_module
from types import MappingProxyType
from typing import Final, cast
from uuid import uuid4

from ads_bridge._json import JSONValue
from ads_bridge.ads2025 import create_ads2025_read_facade
from ads_bridge.dispatcher import OperationHandler
from ads_bridge.errors import BridgeError
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.reports import HealthReport, HealthState

RELEASE_RUNTIME_SCHEMA: Final = "ads-bridge-release-runtime/1"
_VERSION_PATTERN: Final = re.compile(r"(?:^|[/\\])ADS(?P<version>\d{4})(?:[/\\]|$)")
_DIGEST_PATTERN: Final = re.compile(r"[0-9a-f]{64}")
_SCOPE_PATTERN: Final = re.compile(r"[a-z0-9_]{1,32}-[0-9a-f]{12}")
_CLIENT_PATTERN: Final = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


@dataclass(frozen=True)
class ReleaseRuntime:
    """One validated release's immutable business handler mapping."""

    handlers: Mapping[str, OperationHandler]
    runtime_identity: Mapping[str, JSONValue]

    def __post_init__(self) -> None:
        """Defensively freeze fixed handlers and bounded public identity."""

        handlers = dict(self.handlers)
        if not handlers or any(
            not isinstance(name, str) or not callable(handler) for name, handler in handlers.items()
        ):
            raise ValueError("release runtime handlers are invalid")
        identity = dict(self.runtime_identity)
        if set(identity) != {"loader_version", "release_sha256", "profile_scope", "client_id", "generation"}:
            raise ValueError("release runtime identity fields are invalid")
        object.__setattr__(self, "handlers", MappingProxyType(handlers))
        object.__setattr__(self, "runtime_identity", MappingProxyType(identity))


def create_ads2025_runtime(context: Mapping[str, JSONValue]) -> ReleaseRuntime:
    """Create read-only ADS handlers for one loader-verified release."""

    identity = _validate_context(context)
    facade = create_ads2025_read_facade()
    de_module = import_module("keysight.ads.de")
    instance_id = str(uuid4())
    started_at = datetime.now(UTC).isoformat()

    def health(request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        if request.operation != "health":
            return BridgeError.from_code("INVALID_REQUEST", "The fixed health handler received the wrong operation.")
        try:
            is_pde_app = bool(de_module.is_pde_app())
            workspace_name: str | None = None
            workspace_path: str | None = None
            if is_pde_app and bool(de_module.workspace_is_open()):
                workspace = de_module.active_workspace()
                workspace_path = str(workspace.path)
                workspace_name = workspace_path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
            installation = os.environ.get("HPEESOF_DIR", "")
            version_match = _VERSION_PATTERN.search(installation)
            report = HealthReport(
                state=HealthState.READY if is_pde_app else HealthState.DEGRADED,
                server_instance_id=instance_id,
                started_at=started_at,
                process_id=os.getpid(),
                user_id=_current_uid(),
                username=getpass.getuser(),
                is_pde_app=is_pde_app,
                ads_version=None if version_match is None else version_match.group("version"),
                pde_version=None,
                workspace_name=workspace_name,
                workspace_path=workspace_path,
                dispatcher_available=True,
                dispatcher_backend="Qt.QueuedConnection+MainThreadDispatcher",
                runtime_loader_version=str(identity["loader_version"]),
                runtime_release_sha256=str(identity["release_sha256"]),
                runtime_profile_scope=str(identity["profile_scope"]),
                runtime_client_id=str(identity["client_id"]),
                runtime_generation=cast(int, identity["generation"]),
            )
            return report.to_dict()
        except BaseException:
            return BridgeError.from_code("ADS_API_ERROR", "ADS health identity is unavailable.")

    handlers: dict[str, OperationHandler] = {"health": health, **facade.handlers}
    return ReleaseRuntime(handlers=handlers, runtime_identity=identity)


def _validate_context(context: Mapping[str, JSONValue]) -> dict[str, JSONValue]:
    if not isinstance(context, Mapping):
        raise TypeError("loader context must be a mapping")
    value = dict(context)
    if set(value) != {"loader_version", "release_sha256", "profile_scope", "client_id", "generation"}:
        raise ValueError("loader context fields do not match the fixed schema")
    loader_version = value["loader_version"]
    release_sha256 = value["release_sha256"]
    profile_scope = value["profile_scope"]
    client_id = value["client_id"]
    generation = value["generation"]
    if not isinstance(loader_version, str) or not 1 <= len(loader_version) <= 64:
        raise ValueError("loader version is invalid")
    if not isinstance(release_sha256, str) or _DIGEST_PATTERN.fullmatch(release_sha256) is None:
        raise ValueError("release digest is invalid")
    if not isinstance(profile_scope, str) or _SCOPE_PATTERN.fullmatch(profile_scope) is None:
        raise ValueError("profile scope is invalid")
    if not isinstance(client_id, str) or _CLIENT_PATTERN.fullmatch(client_id) is None:
        raise ValueError("client identity is invalid")
    if type(generation) is not int or not 1 <= generation <= 2**63 - 1:
        raise ValueError("activation generation is invalid")
    return value


def _current_uid() -> int:
    getuid = getattr(os, "getuid", None)
    if not callable(getuid):
        raise RuntimeError("ADS runtime requires a POSIX user identity")
    value = getuid()
    if type(value) is not int or value < 0:
        raise RuntimeError("ADS runtime POSIX user identity is invalid")
    return value


__all__ = ["RELEASE_RUNTIME_SCHEMA", "ReleaseRuntime", "create_ads2025_runtime"]
