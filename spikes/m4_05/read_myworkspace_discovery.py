"""Read the active MyWorkspace session and schematic through the SDK."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Final, TypeVar

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import (  # noqa: E402
    AdsSdk,
    CatalogPageRequest,
    CatalogReference,
    LocalPortForward,
    ReadResult,
    SchematicPageRequest,
    SSHRunner,
    load_profile,
)

PROFILE_NAME: Final = "IC_Server"
SSH_EXECUTABLE: Final = r"C:\Program Files\Git\usr\bin\ssh.exe"
WORKSPACE: Final = "/home/userone/Desktop/MyWorkspace_wrk"
PROFILE_ENVIRONMENT: Final = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}

ReadValue = TypeVar("ReadValue")


def _require_value(result: ReadResult[ReadValue], operation: str) -> ReadValue:
    """Return one parsed read value or raise its stable error code."""

    if result.value is not None:
        return result.value
    code = "UNKNOWN" if result.result.error is None else result.result.error.code
    raise RuntimeError(f"{operation} failed with {code}")


def main() -> int:
    """Discover the exact active design and bounded scalar parameter candidates."""

    environment = dict(os.environ)
    environment.update(PROFILE_ENVIRONMENT)
    profile = load_profile(PROFILE_NAME, environ=environment, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    if profile.local_port is None:
        raise RuntimeError("read-only discovery profile did not resolve a local port")

    with tempfile.TemporaryDirectory(prefix="m4-read-") as control_directory:
        runner = SSHRunner.from_profile(
            profile,
            control_directory=control_directory,
            ssh_executable=SSH_EXECUTABLE,
            environ=environment,
        )
        forwarding = LocalPortForward.from_profile(runner)
        try:
            forwarding.start(timeout_seconds=20.0)
            sdk = AdsSdk.forwarded(profile.local_port, timeout_seconds=30.0)
            session = _require_value(sdk.read.inspect_session(deadline_ms=10_000), "session.inspect")
            catalog = _require_value(
                sdk.read.list_catalog(
                    CatalogReference(WORKSPACE),
                    CatalogPageRequest(max_items=100),
                    deadline_ms=10_000,
                ),
                "catalog.list",
            )
            schematic = _require_value(
                sdk.read.inspect_schematic(
                    include_parameter_values=True,
                    page_request=SchematicPageRequest(max_items_per_section=500),
                    deadline_ms=20_000,
                ),
                "schematic.inspect",
            )
        finally:
            if forwarding.active:
                forwarding.stop(timeout_seconds=20.0)
            if runner.master_process_id() is not None and not runner.close_master(timeout_seconds=20.0):
                raise RuntimeError("temporary SSH master did not close cleanly")

    if session.workspace is None or session.workspace.path != WORKSPACE:
        raise RuntimeError("ADS is not using the user-approved MyWorkspace")
    definitions = {instance.name: instance.definition for instance in schematic.instances}
    candidates: list[dict[str, str]] = []
    for parameter in schematic.parameters:
        definition = definitions.get(parameter.owner)
        current_value = parameter.value
        if definition is None or current_value is None or current_value == "":
            continue
        if definition.library == "ads_sources" or (
            definition.library == "ads_rflib" and definition.cell in {"R", "C", "L"}
        ):
            candidates.append(
                {
                    "instance": parameter.owner,
                    "parameter": parameter.name,
                    "current_value": current_value,
                }
            )

    result = {
        "schema": "ads-bridge-myworkspace-read-discovery/1",
        "workspace": session.workspace.path,
        "active_design": schematic.target.lcv_name,
        "library_names": [item.reference.library for item in catalog.items],
        "instances": [
            {"name": instance.name, "definition": instance.definition.lcv_name} for instance in schematic.instances
        ],
        "ordinary_scalar_candidates": candidates,
        "counts": {name: summary.total_count for name, summary in schematic.summaries.items()},
        "forwarding_stopped": not forwarding.active,
    }
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
