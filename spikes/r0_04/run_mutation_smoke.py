"""Run the fixed R0 disposable mutation through one temporary SSH forwarding."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Final

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
DEFAULT_SCRIPT_PATH = Path(__file__).resolve().parent / "disposable_parameter_mutation.py"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import ForwardedAdsClient, LocalPortForward, SSHRunner, load_profile  # noqa: E402

PROFILE_NAME: Final = "IC_Server"
SSH_EXECUTABLE: Final = r"C:\Program Files\Git\usr\bin\ssh.exe"
PROFILE_ENVIRONMENT: Final = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-file", type=Path, default=DEFAULT_SCRIPT_PATH)
    return parser.parse_args()


def main() -> int:
    """Submit the fixed mutation once and print its complete formal response."""

    arguments = _arguments()
    environment = dict(os.environ)
    environment.update(PROFILE_ENVIRONMENT)
    profile = load_profile(PROFILE_NAME, environ=environment, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    if profile.local_port is None:
        raise RuntimeError("fixed R0 mutation profile has no local port")
    source_path = arguments.source_file.resolve()
    source = source_path.read_text(encoding="utf-8")
    source_sha256 = hashlib.sha256(source.encode("utf-8")).hexdigest()

    with tempfile.TemporaryDirectory(prefix="r0-") as control_directory:
        runner = SSHRunner.from_profile(
            profile,
            control_directory=control_directory,
            ssh_executable=SSH_EXECUTABLE,
            environ=environment,
        )
        forwarding = LocalPortForward.from_profile(runner)
        try:
            forwarding.start(timeout_seconds=20.0)
            result = ForwardedAdsClient(profile.local_port, timeout_seconds=60.0).execute_python(
                source,
                deadline_ms=30_000,
            )
        finally:
            if forwarding.active:
                forwarding.stop(timeout_seconds=20.0)
            if runner.master_process_id() is not None and not runner.close_master(timeout_seconds=20.0):
                raise RuntimeError("temporary SSH master did not close cleanly")

    evidence = {
        "schema": "ads-bridge-r0-04-live-mutation/1",
        "source_file": source_path.name,
        "source_sha256": source_sha256,
        "forwarding_stopped": not forwarding.active,
        "response": result.to_dict(),
    }
    print(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0 if result.ok and not forwarding.active else 1


if __name__ == "__main__":
    raise SystemExit(main())
