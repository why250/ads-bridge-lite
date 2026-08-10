"""Load the immutable M3-07 read facade into one running ADS 2025 PDE."""

from __future__ import annotations

import getpass
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

RELEASE_ROOT = Path(
    "/home/userone/.local/share/ads-bridge/profiles/ic_server-4cfede62b1e8/clients/"
    "codex-m307-live/releases/sha256-99a8ccab9d7e5b5874202ee3"
)
SOCKET_PATH = "/home/userone/.local/share/ads-bridge/runtimes-m3-07-20260809-1615/socket/endpoint.sock"
_INSTANCE_ID = str(uuid4())
_STARTED_AT = datetime.now(UTC).isoformat()
_VERSION_PATTERN = re.compile(r"(?:^|[/\\])ADS(?P<version>\d{4})(?:[/\\]|$)")

existing_package = sys.modules.get("ads_bridge")
if existing_package is not None:
    existing_status = existing_package.addon_status()
    if existing_status.get("running"):
        raise RuntimeError("An existing Addon is still running; refusing to replace its loaded package.")
    for module_name in tuple(sys.modules):
        if module_name == "ads_bridge" or module_name.startswith("ads_bridge."):
            del sys.modules[module_name]

sys.dont_write_bytecode = True
sys.path.insert(0, str(RELEASE_ROOT))

import keysight.ads.de as de  # noqa: E402

from ads_bridge import (  # noqa: E402
    HealthReport,
    HealthState,
    create_ads2025_read_facade,
    start_addon,
)


def _health(_request: object) -> dict[str, object]:
    """Return the fixed read-only lifecycle health report."""

    is_pde_app = bool(de.is_pde_app())
    workspace_name: str | None = None
    workspace_path: str | None = None
    if is_pde_app and bool(de.workspace_is_open()):
        workspace = de.active_workspace()
        workspace_path = str(workspace.path)
        workspace_name = workspace_path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
    installation = os.environ.get("HPEESOF_DIR", "")
    version_match = _VERSION_PATTERN.search(installation)
    report = HealthReport(
        state=HealthState.READY if is_pde_app else HealthState.DEGRADED,
        server_instance_id=_INSTANCE_ID,
        started_at=_STARTED_AT,
        process_id=os.getpid(),
        user_id=os.getuid(),
        username=getpass.getuser(),
        is_pde_app=is_pde_app,
        ads_version=None if version_match is None else version_match.group("version"),
        pde_version=None,
        workspace_name=workspace_name,
        workspace_path=workspace_path,
        dispatcher_available=True,
        dispatcher_backend="qt",
    )
    return report.to_dict()


facade = create_ads2025_read_facade()
result = start_addon(SOCKET_PATH, {"health": _health, **facade.handlers})
print("ADS_BRIDGE_M3_07_BOOTSTRAP_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
