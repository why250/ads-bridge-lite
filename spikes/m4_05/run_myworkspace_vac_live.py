"""Run the approved SRC3.Vac inspect-preview-apply-stale-restore smoke."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Final, TypeVar

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import LocalPortForward, SSHRunner, load_profile  # noqa: E402
from ads_bridge.sdk import AdsSdk, ParameterApplyResult, ParameterCallResult  # noqa: E402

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


def _digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True, default=str).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _summary(result: ParameterCallResult[ResultValue]) -> dict[str, object]:
    execution = result.execution
    return {
        "request_id": execution.request_id,
        "operation": execution.operation,
        "ok": execution.ok,
        "status": execution.status.value,
        "execution_state": execution.execution_state.value,
        "error_code": None if execution.error is None else execution.error.code,
        "response_sha256": _digest(execution.to_dict()),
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
        "audit_trace_sha256": result.audit_trace_sha256,
        "recovery_requirements": [item.value for item in result.recovery_requirements],
    }


def _matches(value: object, expected: str) -> bool:
    current = getattr(value, "current", None)
    return getattr(current, "value", None) == expected and getattr(current, "unit", None) == CANONICAL_UNIT


def _restore_after_interruption(sdk: AdsSdk) -> None:
    inspected = sdk.parameters.inspect(CONSTRAINT_NAME, deadline_ms=15_000)
    state = _require_value(inspected, "interruption recovery inspect")
    if _matches(state, BASELINE_VALUE):
        return
    previewed = sdk.parameters.preview(state, "1 mV", deadline_ms=15_000)
    preview = _require_value(previewed, "interruption recovery preview")
    applied = sdk.parameters.apply(preview, deadline_ms=30_000)
    outcome = _require_value(applied, "interruption recovery apply")
    if not applied.ok or not outcome.succeeded:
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
            preview_call = sdk.parameters.preview(initial, "2 mV", deadline_ms=15_000)
            preview = _require_value(preview_call, "mutation preview")
            mutation_attempted = True
            applied_call = sdk.parameters.apply(preview, deadline_ms=30_000)
            applied = _require_value(applied_call, "mutation apply")
            stale_call = sdk.parameters.apply(preview, deadline_ms=30_000)
            stale = _require_value(stale_call, "stale apply")
            changed_call = sdk.parameters.inspect(CONSTRAINT_NAME, deadline_ms=15_000)
            changed = _require_value(changed_call, "changed inspect")
            restore_preview_call = sdk.parameters.preview(changed, "1 mV", deadline_ms=15_000)
            restore_preview = _require_value(restore_preview_call, "restore preview")
            restored_call = sdk.parameters.apply(restore_preview, deadline_ms=30_000)
            restored = _require_value(restored_call, "restore apply")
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
        "stale_rejected": not stale_call.ok and not stale.succeeded and stale.error_code is not None,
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
            "preview": _summary(preview_call),
            "apply": _summary(applied_call),
            "stale": _summary(stale_call),
            "changed": _summary(changed_call),
            "restore_preview": _summary(restore_preview_call),
            "restore": _summary(restored_call),
            "final": _summary(final_call),
        },
        "apply": _apply_summary(applied),
        "stale": _apply_summary(stale),
        "restore": _apply_summary(restored),
    }
    print(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
