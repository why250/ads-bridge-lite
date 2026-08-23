"""Run the approved SRC3.Vac inspect-set-restore smoke."""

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

from ads_bridge.config import load_profile  # noqa: E402
from ads_bridge.forwarding import LocalPortForward  # noqa: E402
from ads_bridge.sdk import AdsSdk, ParameterApplyResult, ParameterCallResult  # noqa: E402
from ads_bridge.ssh import SSHRunner  # noqa: E402

PROFILE_NAME: Final = "IC_Server"
SSH_EXECUTABLE: Final = r"C:\Program Files\Git\usr\bin\ssh.exe"
CONSTRAINT_NAME: Final = "myworkspace.bjt_iv.src3.vac"
BASELINE_VALUE: Final = "0.001"
PROPOSED_VALUE: Final = "0.002"
CANONICAL_UNIT: Final = "V"
PROFILE_ENVIRONMENT: Final = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}
ResultValue = TypeVar("ResultValue")


def _summary(result: ParameterCallResult[ResultValue]) -> dict[str, object]:
    execution = result.execution
    return {
        "request_id": execution.request_id,
        "operation": execution.operation,
        "ok": execution.ok,
        "status": execution.status.value,
        "execution_state": execution.execution_state.value,
        "error_code": None if execution.error is None else execution.error.code,
    }


def _require_value(result: ParameterCallResult[ResultValue], phase: str) -> ResultValue:
    if result.value is None:
        error = result.execution.error
        code = "NO_ERROR" if error is None else error.code
        raise RuntimeError(f"MyWorkspace live {phase} did not return a typed value: {code}")
    return result.value


def _apply_summary(result: ParameterApplyResult) -> dict[str, object]:
    return {
        "outcome": result.outcome.value,
        "succeeded": result.succeeded,
        "error_code": None if result.error_code is None else result.error_code.value,
    }


def _matches(value: object, expected: str) -> bool:
    current = getattr(value, "current", None)
    return getattr(current, "value", None) == expected and getattr(current, "unit", None) == CANONICAL_UNIT


def _restore_after_interruption(sdk: AdsSdk) -> None:
    inspected = sdk.parameters.inspect(CONSTRAINT_NAME, deadline_ms=15_000)
    state = _require_value(inspected, "interruption recovery inspect")
    if _matches(state, BASELINE_VALUE):
        return
    restored = sdk.parameters.set(CONSTRAINT_NAME, "1 mV", deadline_ms=30_000)
    outcome = _require_value(restored, "interruption recovery set")
    if not restored.ok or not outcome.succeeded:
        raise RuntimeError("MyWorkspace live interruption recovery could not restore SRC3.Vac")


def main() -> int:
    """Modify only approved SRC3.Vac and restore its verified original value."""

    environment = dict(os.environ)
    environment.update(PROFILE_ENVIRONMENT)
    profile = load_profile(PROFILE_NAME, environ=environment, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    if profile.local_port is None:
        raise RuntimeError("MyWorkspace live profile did not resolve a local forwarding port")

    with tempfile.TemporaryDirectory(prefix="m4-vac-") as control_directory:
        runner = SSHRunner.from_profile(
            profile,
            control_directory=control_directory,
            ssh_executable=SSH_EXECUTABLE,
            environ=environment,
        )
        forwarding = LocalPortForward.from_profile(runner)
        mutation_attempted = False
        baseline_restored = False
        try:
            forwarding.start(timeout_seconds=20.0)
            sdk = AdsSdk.forwarded(profile.local_port, timeout_seconds=30.0)
            initial_call = sdk.parameters.inspect(CONSTRAINT_NAME, deadline_ms=15_000)
            initial = _require_value(initial_call, "initial inspect")
            if not _matches(initial, BASELINE_VALUE):
                raise RuntimeError("SRC3.Vac is not the user-approved 1 mV baseline")
            mutation_attempted = True
            applied_call = sdk.parameters.set(CONSTRAINT_NAME, "2 mV", deadline_ms=30_000)
            applied = _require_value(applied_call, "mutation set")
            changed_call = sdk.parameters.inspect(CONSTRAINT_NAME, deadline_ms=15_000)
            changed = _require_value(changed_call, "changed inspect")
            restored_call = sdk.parameters.set(CONSTRAINT_NAME, "1 mV", deadline_ms=30_000)
            restored = _require_value(restored_call, "restore set")
            final_call = sdk.parameters.inspect(CONSTRAINT_NAME, deadline_ms=15_000)
            final = _require_value(final_call, "final inspect")
            baseline_restored = restored_call.ok and restored.succeeded and _matches(final, BASELINE_VALUE)
        finally:
            try:
                if mutation_attempted and not baseline_restored:
                    _restore_after_interruption(sdk)
            finally:
                if forwarding.active:
                    forwarding.stop(timeout_seconds=20.0)
                if runner.master_process_id() is not None and not runner.close_master(timeout_seconds=20.0):
                    raise RuntimeError("temporary SSH master did not close cleanly")

    checks = {
        "initial_is_1mv": _matches(initial, BASELINE_VALUE),
        "apply_succeeded": applied_call.ok and applied.succeeded,
        "changed_is_2mv": _matches(changed, PROPOSED_VALUE),
        "restore_succeeded": restored_call.ok and restored.succeeded,
        "final_is_1mv": _matches(final, BASELINE_VALUE),
        "target_stable": initial.target == changed.target == final.target,
        "forwarding_stopped": not forwarding.active,
    }
    evidence = {
        "schema": "ads-bridge-m4-myworkspace-vac-live/1",
        "checks": checks,
        "constraint_name": CONSTRAINT_NAME,
        "target": initial.target.to_dict(),
        "calls": {
            "initial": _summary(initial_call),
            "apply": _summary(applied_call),
            "changed": _summary(changed_call),
            "restore": _summary(restored_call),
            "final": _summary(final_call),
        },
        "apply": _apply_summary(applied),
        "restore": _apply_summary(restored),
    }
    print(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
