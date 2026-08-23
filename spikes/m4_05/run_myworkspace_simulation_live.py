"""Run the one fixed MyWorkspace M5 simulation through the public SDK."""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Final

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.config import load_profile  # noqa: E402
from ads_bridge.forwarding import LocalPortForward  # noqa: E402
from ads_bridge.sdk import AdsSdk  # noqa: E402
from ads_bridge.ssh import SSHRunner  # noqa: E402

PROFILE_NAME: Final = "IC_Server"
SSH_EXECUTABLE: Final = r"C:\Program Files\Git\usr\bin\ssh.exe"
PROFILE_ENVIRONMENT: Final = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}


def main() -> int:
    """Run one real simulation, read one DC value, and print bounded evidence."""

    environment = dict(os.environ)
    environment.update(PROFILE_ENVIRONMENT)
    profile = load_profile(PROFILE_NAME, environ=environment, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    if profile.local_port is None:
        raise RuntimeError("M5 live profile did not resolve a forwarding port")

    with tempfile.TemporaryDirectory(prefix="m5-simulation-") as control_directory:
        runner = SSHRunner.from_profile(
            profile,
            control_directory=control_directory,
            ssh_executable=SSH_EXECUTABLE,
            environ=environment,
        )
        forwarding = LocalPortForward.from_profile(runner)
        try:
            forwarding.start(timeout_seconds=20.0)
            sdk = AdsSdk.forwarded(profile.local_port, timeout_seconds=40.0)
            call = sdk.simulation.run(deadline_ms=30_000)
        finally:
            if forwarding.active:
                forwarding.stop(timeout_seconds=20.0)
            if runner.master_process_id() is not None and not runner.close_master(timeout_seconds=20.0):
                raise RuntimeError("temporary SSH master did not close cleanly")

    if call.value is None:
        error = call.execution.error
        code = "NO_ERROR" if error is None else error.code
        raise RuntimeError(f"M5 live simulation did not return a typed value: {code}")
    value = call.value
    checks = {
        "simulation_succeeded": call.ok,
        "dataset_located": value.dataset_name == "m5_minimal.ds",
        "dc_block_read": value.varblock == "Sweep1.DC1.DC" and value.variable == "IC.i",
        "point_is_explicit": value.ibb_amperes == 20e-6 and value.vce_volts == 0.0,
        "value_is_finite": math.isfinite(value.value_amperes),
        "forwarding_stopped": not forwarding.active,
    }
    evidence: dict[str, object] = {
        "schema": "ads-bridge-m5-live-simulation/1",
        "checks": checks,
        "request_id": call.execution.request_id,
        "target": value.target.to_dict(),
        "dataset_name": value.dataset_name,
        "varblock": value.varblock,
        "point": {"IBB_A": value.ibb_amperes, "VCE_V": value.vce_volts},
        "result": {"name": value.variable, "value_A": value.value_amperes},
    }
    print(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
