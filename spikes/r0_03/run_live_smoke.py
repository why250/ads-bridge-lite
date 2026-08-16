"""Run all R0 read-only live smokes inside one temporary SSH forwarding."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Final

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
SPIKE_ROOT = Path(__file__).resolve().parent
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import LocalPortForward, SSHRunner, load_profile  # noqa: E402

PROFILE_NAME: Final = "IC_Server"
SSH_EXECUTABLE: Final = r"C:\Program Files\Git\usr\bin\ssh.exe"
PROFILE_ENVIRONMENT: Final = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}


def _run(command: list[str], *, environment: dict[str, str]) -> tuple[int, dict[str, object]]:
    completed = subprocess.run(
        command,
        check=False,
        cwd=SOURCE_ROOT.parent,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        timeout=90,
    )
    if completed.stderr:
        raise RuntimeError("live smoke wrote unexpected stderr")
    try:
        parsed = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("live smoke did not return one JSON object") from error
    if not isinstance(parsed, dict):
        raise RuntimeError("live smoke JSON root is not an object")
    return completed.returncode, parsed


def _json_digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def main() -> int:
    """Establish, use, and cleanly remove one exact loopback forwarding."""

    environment = dict(os.environ)
    environment.update(PROFILE_ENVIRONMENT)
    environment["PYTHONPATH"] = str(SOURCE_ROOT)
    profile = load_profile(PROFILE_NAME, environ=environment, cwd=SOURCE_ROOT, home=SOURCE_ROOT)

    # Keep the complete OpenSSH ControlPath below the portable 88-byte bound.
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
            facade_code, facade = _run(
                [sys.executable, str(SPIKE_ROOT / "live_raw_script_smoke.py")],
                environment=environment,
            )
            cli_code, cli = _run(
                [
                    sys.executable,
                    "-m",
                    "ads_bridge.cli",
                    "script",
                    "execute",
                    "--profile",
                    PROFILE_NAME,
                    "--config",
                    str(SPIKE_ROOT / "live-profile.env"),
                    "--language",
                    "python",
                    "--file",
                    str(SPIKE_ROOT / "cli_readonly_smoke.py"),
                    "--deadline-ms",
                    "10000",
                ],
                environment=environment,
            )
        finally:
            if forwarding.active:
                forwarding.stop(timeout_seconds=20.0)
            if runner.master_process_id() is not None and not runner.close_master(timeout_seconds=20.0):
                raise RuntimeError("temporary SSH master did not close cleanly")

    cli_data = cli.get("data")
    cli_result = cli_data.get("result") if isinstance(cli_data, dict) else None
    cli_metadata = cli.get("meta")
    cli_thread_id = cli_result.get("script_thread_id") if isinstance(cli_result, dict) else None
    cli_error = cli.get("error")
    checks = {
        "facade_exit_zero": facade_code == 0,
        "cli_exit_zero": cli_code == 0,
        "cli_succeeded": cli.get("status") == "succeeded"
        and isinstance(cli_metadata, dict)
        and cli_metadata.get("execution_state") == "completed",
        "cli_workspace_matches": isinstance(cli_result, dict)
        and cli_result.get("workspace_path") == "/home/userone/Desktop/MyWorkspace_wrk",
        "cli_ran_on_gui_thread": cli_thread_id is not None
        and isinstance(cli_metadata, dict)
        and cli_thread_id == cli_metadata.get("gui_thread_id")
        and cli_thread_id == cli_metadata.get("slot_thread_id"),
        "forwarding_stopped": not forwarding.active,
    }
    evidence = {
        "schema": "ads-bridge-r0-live-smoke-orchestration/1",
        "checks": checks,
        "facade": facade,
        "cli": {
            "request_id": cli.get("request_id"),
            "operation": cli.get("operation"),
            "status": cli.get("status"),
            "execution_state": cli_metadata.get("execution_state") if isinstance(cli_metadata, dict) else None,
            "error_code": cli_error.get("code") if isinstance(cli_error, dict) else None,
            "error_message": cli_error.get("message") if isinstance(cli_error, dict) else None,
            "response_sha256": _json_digest(cli),
        },
    }
    print(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
