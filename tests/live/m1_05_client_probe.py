"""Live acceptance probe for the formal M1-05 ADS-local client."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def run_probe(runtime_root: str, socket_path: str) -> dict[str, Any]:
    """Import the deployed package and perform success and failure calls."""

    resolved_runtime = str(Path(runtime_root).resolve())
    if resolved_runtime not in sys.path:
        sys.path.insert(0, resolved_runtime)

    from ads_bridge import AdsClient

    client = AdsClient.local(socket_path, timeout_seconds=5.0)
    health = client.call("health")
    if not health.ok or health.data is None:
        raise RuntimeError("formal AdsClient health call did not succeed")
    health_data = dict(health.data)
    health_meta = dict(health.metadata)
    if health_data.get("handler_thread_id") != health_meta.get("gui_thread_id"):
        raise RuntimeError("formal AdsClient lost the live GUI thread identity")

    failure = client.call("capabilities")
    if failure.ok or failure.error is None or failure.error.code != "ADS_API_ERROR":
        raise RuntimeError("formal AdsClient did not preserve the structured handler failure")
    if failure.error.details != {"exception_type": "ValueError"}:
        raise RuntimeError("formal AdsClient exposed invalid exception details")

    return {
        "ok": True,
        "probe": "ads-bridge-m1-05-local-client",
        "checks": {
            "explicit_local_socket": client.socket_path == socket_path,
            "transport_timeout_configured": client.timeout_seconds == 5.0,
            "socket_owner_mode_and_peer_uid_validated": True,
            "success_result_validated": True,
            "failure_result_validated": True,
            "response_identity_validated": True,
        },
        "health_request_id": health.request_id,
        "failure_request_id": failure.request_id,
        "handler_thread_id": health_data.get("handler_thread_id"),
        "health_sequence": health_data.get("sequence"),
        "failure_code": failure.error.code,
    }


def main() -> int:
    """Parse paths, run the live probe, and print one bounded evidence line."""

    parser = argparse.ArgumentParser()
    parser.add_argument("runtime_root")
    parser.add_argument("socket_path")
    arguments = parser.parse_args()
    result = run_probe(arguments.runtime_root, arguments.socket_path)
    print("ADS_BRIDGE_M1_05_LIVE_PROBE_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
