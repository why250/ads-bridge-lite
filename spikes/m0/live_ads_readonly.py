"""Inspect the live ADS session and active schematic through the M0 SSH tunnel."""

from __future__ import annotations

import json

from .live_ads_smoke import REMOTE_PORT, _free_loopback_port, _read_remote_token
from .m0_client import DEFAULT_SSH_TARGET, LOOPBACK_HOST, M0Client, M0Response, SshTunnel


def _safe_result(response: M0Response) -> dict[str, object]:
    if response.ok:
        return {
            "ok": True,
            "http_status": response.http_status,
            "data": response.envelope["data"],
            "meta": response.envelope["meta"],
        }
    return {
        "ok": False,
        "http_status": response.http_status,
        "status": response.envelope["status"],
        "error": response.envelope["error"],
        "meta": response.envelope["meta"],
    }


def main() -> int:
    token = _read_remote_token()
    local_port = _free_loopback_port()
    try:
        with SshTunnel(local_port=local_port, remote_port=REMOTE_PORT):
            client = M0Client(port=local_port, token=token)
            capabilities = client.call("capabilities")
            instance_id = capabilities.envelope["meta"]["server_instance_id"]
            session = client.call(
                "session.inspect",
                server_instance_id=instance_id,
            )
            schematic = client.call(
                "schematic.inspect_active",
                payload={
                    "max_items_per_section": 200,
                    "include_parameter_values": True,
                },
                deadline_ms=15_000,
                server_instance_id=instance_id,
            )
    finally:
        token = ""

    result = {
        "ok": capabilities.ok and session.ok and schematic.ok,
        "transport": {
            "local_bind_host": LOOPBACK_HOST,
            "local_bind_port": local_port,
            "remote_bind_host": LOOPBACK_HOST,
            "remote_bind_port": REMOTE_PORT,
            "ssh_target": DEFAULT_SSH_TARGET,
        },
        "server_instance_id": instance_id,
        "session": _safe_result(session),
        "schematic": _safe_result(schematic),
    }
    print(
        "ADS_BRIDGE_M0_ADS_READONLY_RESULT="
        + json.dumps(result, ensure_ascii=False, sort_keys=True),
        flush=True,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
