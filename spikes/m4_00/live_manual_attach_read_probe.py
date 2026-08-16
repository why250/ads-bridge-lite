"""Summarize repeated formal read calls against one live manual endpoint."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

RELEASE_ROOT = Path(
    "/home/userone/.local/share/ads-bridge/profiles/default-8cfaacbbf96a/clients/"
    "manual-readonly/releases/sha256-1a4dea4c4515ab93aa4ef990"
)
SOCKET_PATH = "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock"
WORKSPACE = "/home/userone/Desktop/MyWorkspace_wrk"
LIBRARY = "MyLibrary_lib"
CELL = "BJT_IV_Gm_PowerCalcs"
VIEW = "schematic"


def _digest(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _successful_data(result: object, operation: str) -> dict[str, object]:
    if getattr(result, "ok", False) is not True or getattr(result, "operation", None) != operation:
        raise RuntimeError(f"{operation} did not return a successful result")
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        raise RuntimeError(f"{operation} did not return structured data")
    return data


def main() -> int:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(RELEASE_ROOT))

    from ads_bridge import (
        AdsClient,
        AdsReadClient,
        CatalogPageRequest,
        CatalogReference,
        SchematicPageRequest,
    )
    from ads_bridge.status import probe_local_status

    status = probe_local_status(SOCKET_PATH)
    if not status.ok or status.health is None:
        raise RuntimeError("health probe did not return ready")
    health = _successful_data(status.health, "health")
    client = AdsReadClient(AdsClient.local(SOCKET_PATH, timeout_seconds=20.0))
    target = CatalogReference(WORKSPACE, LIBRARY, CELL, VIEW)

    session_results = [client.inspect_session(deadline_ms=10_000).result for _index in range(2)]
    catalog_results = [
        client.list_catalog(
            CatalogReference(WORKSPACE, LIBRARY),
            CatalogPageRequest(max_items=100),
            deadline_ms=10_000,
        ).result
        for _index in range(2)
    ]
    schematic_results = [
        client.inspect_schematic(
            target,
            include_parameter_values=True,
            page_request=SchematicPageRequest(max_items_per_section=500),
            deadline_ms=20_000,
        ).result
        for _index in range(2)
    ]

    session_data = [_successful_data(result, "session.inspect") for result in session_results]
    catalog_data = [_successful_data(result, "catalog.list") for result in catalog_results]
    schematic_data = [_successful_data(result, "schematic.inspect") for result in schematic_results]
    summary = schematic_data[0].get("summary")
    if not isinstance(summary, dict):
        raise RuntimeError("schematic summary is unavailable")

    result = {
        "schema": "ads-bridge-m4-00-live-manual-read-probe/1",
        "health": {
            "process_id": health.get("process_id"),
            "user_id": health.get("user_id"),
            "server_instance_id": health.get("server_instance_id"),
            "started_at": health.get("started_at"),
            "state": health.get("state"),
            "workspace": health.get("workspace"),
        },
        "data_sha256": {
            "session": [_digest(value) for value in session_data],
            "catalog": [_digest(value) for value in catalog_data],
            "schematic": [_digest(value) for value in schematic_data],
        },
        "repeat_stable": {
            "session": session_data[0] == session_data[1],
            "catalog": catalog_data[0] == catalog_data[1],
            "schematic": schematic_data[0] == schematic_data[1],
        },
        "schematic_summary": summary,
        "schematic_target": schematic_data[0].get("target"),
    }
    print(json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0 if all(result["repeat_stable"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
