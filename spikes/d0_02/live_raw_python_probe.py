"""Run the D0 read-only Python smoke through an existing SSH forwarding."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import EndpointUnavailableError, ForwardedAdsClient, ResponseProtocolError  # noqa: E402
from ads_bridge.protocol import ProtocolError  # noqa: E402

PROBE_SCHEMA = "ads-bridge-d0-live-probe/1"
SCRIPT_SOURCE = """\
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


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-port", type=int, default=48766)
    parser.add_argument("--deadline-ms", type=int, default=10_000)
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    return parser.parse_args()


def _print(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


def main() -> int:
    """Submit one read-only script and print bounded evidence as JSON."""

    arguments = _arguments()
    client = ForwardedAdsClient(arguments.local_port, timeout_seconds=arguments.timeout_seconds)
    try:
        result = client.execute_python_raw_demo(SCRIPT_SOURCE, deadline_ms=arguments.deadline_ms)
    except (EndpointUnavailableError, ProtocolError, ResponseProtocolError) as exc:
        _print(
            {
                "schema": PROBE_SCHEMA,
                "ok": False,
                "transport_error": type(exc).__name__,
            }
        )
        return 1

    response = result.to_dict()
    script_result = None if result.data is None else result.data.get("result")
    checks = {
        "operation_succeeded": result.ok,
        "script_result_is_object": isinstance(script_result, dict),
        "script_ran_on_gui_thread": (
            isinstance(script_result, dict)
            and script_result.get("script_thread_id") == result.metadata.get("gui_thread_id")
            and script_result.get("script_thread_id") == result.metadata.get("slot_thread_id")
        ),
    }
    evidence = {
        "schema": PROBE_SCHEMA,
        "source_sha256": hashlib.sha256(SCRIPT_SOURCE.encode("utf-8")).hexdigest(),
        "checks": checks,
        "response": response,
    }
    _print(evidence)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
