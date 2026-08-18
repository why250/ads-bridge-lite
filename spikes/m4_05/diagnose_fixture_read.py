"""Read only the exact M4 fixture through the typed SDK transport for diagnosis."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Final

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import CatalogReference, LocalPortForward, SchematicPageRequest, SSHRunner, load_profile  # noqa: E402
from ads_bridge.sdk import AdsSdk  # noqa: E402

PROFILE_NAME: Final = "IC_Server"
SSH_EXECUTABLE: Final = r"C:\Program Files\Git\usr\bin\ssh.exe"
WORKSPACE: Final = "/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk"
CONSTRAINT_NAME: Final = "fixture.m4_sdk.r1.resistance"
PROFILE_ENVIRONMENT: Final = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}


def main() -> int:
    """Return only target identity and the exact R1/R diagnostic fields."""

    environment = dict(os.environ)
    environment.update(PROFILE_ENVIRONMENT)
    profile = load_profile(PROFILE_NAME, environ=environment, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    if profile.local_port is None:
        raise RuntimeError("M4 diagnostic profile did not resolve a local port")

    with tempfile.TemporaryDirectory(prefix="m4-") as control_directory:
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
            result = sdk.read.inspect_schematic(
                CatalogReference(WORKSPACE, "M4SdkFixture_lib", "ParameterMutation", "schematic"),
                include_parameter_values=True,
                page_request=SchematicPageRequest(max_items_per_section=500),
                deadline_ms=20_000,
            )
            parameter_result = sdk.parameters.inspect(CONSTRAINT_NAME, deadline_ms=20_000)
        finally:
            if forwarding.active:
                forwarding.stop(timeout_seconds=20.0)
            if runner.master_process_id() is not None and not runner.close_master(timeout_seconds=20.0):
                raise RuntimeError("temporary SSH master did not close cleanly")

    error = result.result.error
    page = result.value
    instances = [] if page is None else [item.to_dict() for item in page.instances if item.name == "R1"]
    parameters = (
        [] if page is None else [item.to_dict() for item in page.parameters if item.owner == "R1" and item.name == "R"]
    )
    parameter_error = parameter_result.execution.error
    parameter_state = parameter_result.value
    evidence = {
        "schema": "ads-bridge-m4-fixture-read-diagnostic/1",
        "ok": result.result.ok,
        "error_code": None if error is None else error.code,
        "target": None if page is None else page.target.to_dict(),
        "summaries": None if page is None else {name: summary.to_dict() for name, summary in page.summaries.items()},
        "next_cursor": None if page is None else page.next_cursor,
        "byte_limit_reached": None if page is None else page.byte_limit_reached,
        "instance_names": [] if page is None else [item.name for item in page.instances],
        "instances": instances,
        "parameters": parameters,
        "parameter_inspect": {
            "ok": parameter_result.ok,
            "error": None if parameter_error is None else parameter_error.to_dict(),
            "constraint_name": None if parameter_state is None else parameter_state.constraint_name,
            "constraint_provenance": None if parameter_state is None else parameter_state.constraint_provenance,
            "target": None if parameter_state is None else parameter_state.target.to_dict(),
            "current": None if parameter_state is None else parameter_state.current.to_dict(),
            "fingerprint": None if parameter_state is None else parameter_state.fingerprint,
        },
        "forwarding_stopped": not forwarding.active,
    }
    print(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0 if result.result.ok and parameter_result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
