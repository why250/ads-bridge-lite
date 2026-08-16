"""Run the R0 read-only Python/AEL and five-operation smoke over SSH forwarding."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import ForwardedAdsClient  # noqa: E402
from ads_bridge.results import ExecutionResult  # noqa: E402

WORKSPACE = "/home/userone/Desktop/MyWorkspace_wrk"
LIBRARY = "MyLibrary_lib"
CELL = "BJT_IV_Gm_PowerCalcs"
VIEW = "schematic"
PYTHON_SOURCE = """\
import threading
from keysight.ads import de

workspace_open = de.workspace_is_open()
bridge_result = {
    "is_pde_app": de.is_pde_app(),
    "workspace_open": workspace_open,
    "workspace_path": str(de.active_workspace().path) if workspace_open else None,
    "script_thread_id": threading.get_ident(),
}
"""
AEL_SOURCE = 'strcat("r0-ael-", "readonly-smoke");'


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-port", type=int, default=48766)
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    return parser.parse_args()


def _digest(result: ExecutionResult) -> str:
    payload = json.dumps(result.to_dict(), ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _terminal_summary(result: ExecutionResult) -> dict[str, object]:
    return {
        "request_id": result.request_id,
        "operation": result.operation,
        "ok": result.ok,
        "status": result.status.value,
        "execution_state": result.execution_state.value,
        "error_code": None if result.error is None else result.error.code,
        "response_sha256": _digest(result),
    }


def main() -> int:
    """Execute read-only smoke calls and print one bounded evidence object."""

    arguments = _arguments()
    client = ForwardedAdsClient(arguments.local_port, timeout_seconds=arguments.timeout_seconds)
    python_result = client.execute_python(PYTHON_SOURCE, deadline_ms=10_000)
    ael_result = client.execute_ael(AEL_SOURCE, deadline_ms=10_000)
    read_results = (
        client.call("health"),
        client.call("session.inspect"),
        client.call(
            "catalog.list",
            payload={
                "scope": {"workspace_path": WORKSPACE, "library": LIBRARY, "cell": None, "view": None},
                "filter": {"name_prefix": None, "view_type_name": None},
                "max_items": 100,
                "cursor": None,
            },
            deadline_ms=10_000,
        ),
        client.call(
            "schematic.inspect_active",
            payload={"max_items_per_section": 500, "include_parameter_values": False},
            deadline_ms=15_000,
        ),
        client.call(
            "schematic.inspect",
            payload={
                "target": {"workspace_path": WORKSPACE, "library": LIBRARY, "cell": CELL, "view": VIEW},
                "include_parameter_values": False,
                "filter": {
                    "instance_prefix": None,
                    "net_prefix": None,
                    "pin_id_prefix": None,
                    "parameter_name_prefix": None,
                },
                "max_items_per_section": 500,
                "cursor": None,
            },
            deadline_ms=15_000,
        ),
    )

    python_data = python_result.data
    python_value = None if python_data is None else python_data.get("result")
    script_thread_id = python_value.get("script_thread_id") if isinstance(python_value, dict) else None
    checks = {
        "python_succeeded": python_result.ok,
        "python_workspace_matches": isinstance(python_value, dict) and python_value.get("workspace_path") == WORKSPACE,
        "python_ran_on_gui_thread": (
            script_thread_id is not None
            and script_thread_id == python_result.metadata.get("gui_thread_id")
            and script_thread_id == python_result.metadata.get("slot_thread_id")
        ),
        "ael_succeeded": ael_result.ok,
        "ael_result_is_null": ael_result.data is not None and ael_result.data.get("result") is None,
        "five_read_operations_terminal": all(result.execution_state.value == "completed" for result in read_results),
        "five_read_operations_succeeded": all(result.ok for result in read_results),
    }
    evidence = {
        "schema": "ads-bridge-r0-live-raw-script-smoke/1",
        "checks": checks,
        "python_source_sha256": hashlib.sha256(PYTHON_SOURCE.encode("utf-8")).hexdigest(),
        "ael_source_sha256": hashlib.sha256(AEL_SOURCE.encode("utf-8")).hexdigest(),
        "python": _terminal_summary(python_result),
        "ael": _terminal_summary(ael_result),
        "read_operations": [_terminal_summary(result) for result in read_results],
    }
    print(json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
