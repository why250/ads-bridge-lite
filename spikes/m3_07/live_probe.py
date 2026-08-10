"""Capture repeatable real ADS 2025 read snapshots without modifying a design."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TypeVar

from ads_bridge import (
    AdsClient,
    AdsReadClient,
    CatalogPageRequest,
    CatalogReference,
    ReadResult,
    SchematicPageRequest,
)

SOCKET_PATH = "/home/userone/.local/share/ads-bridge/runtimes-m3-07-20260809-1615/socket/endpoint.sock"
WORKSPACE_PATH = Path("/home/userone/Desktop/MyWorkspace_wrk")
LIBRARY_NAME = "MyLibrary_lib"
CELL_NAME = "BJT_IV_Gm_PowerCalcs"
VIEW_NAME = "schematic"
KEY_FILES = (
    "BJT_IV_Gm_PowerCalcs.dds",
    "MyLibrary_lib/%B%J%T_%I%V_%Gm_%Power%Calcs/itemdef.ael",
    "MyLibrary_lib/%B%J%T_%I%V_%Gm_%Power%Calcs/schematic/sch.oa",
    "MyLibrary_lib/cell_1/schematic/sch.oa",
    "MyLibrary_lib/tech.db",
    "data/BJT_IV_Gm_PowerCalcs.ds",
    "lib.defs",
)

ReadValue = TypeVar("ReadValue")


def _require_value(result: ReadResult[ReadValue], operation: str) -> ReadValue:
    """Return a parsed read value or raise a bounded operation failure."""

    if result.value is not None:
        return result.value
    error_code = "UNKNOWN"
    if result.result.error is not None:
        error_code = result.result.error.code
    raise RuntimeError(f"{operation} failed with {error_code}")


def _hash_key_files() -> dict[str, str]:
    """Hash the fixed workspace files used by prior read-only acceptance gates."""

    digests: dict[str, str] = {}
    for relative_path in KEY_FILES:
        path = WORKSPACE_PATH / relative_path
        if not path.is_file() or path.is_symlink():
            raise RuntimeError(f"workspace key file is unavailable: {relative_path}")
        digests[relative_path] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


def _canonical(value: Mapping[str, object]) -> str:
    """Encode one model dictionary for byte-for-byte stability comparison."""

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _capture_pair(call: object, operation: str) -> tuple[dict[str, object], bool]:
    """Execute one zero-argument typed client call twice and compare its models."""

    if not callable(call):
        raise TypeError("capture call must be callable")
    first = _require_value(call(), operation)
    second = _require_value(call(), operation)
    first_dict = first.to_dict()
    second_dict = second.to_dict()
    return first_dict, _canonical(first_dict) == _canonical(second_dict)


def _write_exclusive(path: Path, content: bytes) -> None:
    """Write one new owner-only result without replacing an existing artifact."""

    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = -1
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def main() -> int:
    """Run the real read-only suite and create one canonical fixture candidate."""

    if len(sys.argv) != 2:
        raise RuntimeError("usage: live_probe.py /absolute/new-result.json")
    output_path = Path(sys.argv[1])
    if not output_path.is_absolute() or output_path.parent != Path(__file__).resolve().parent:
        raise RuntimeError("result path must be a new file beside this probe")

    hashes_before = _hash_key_files()
    client = AdsReadClient(AdsClient.local(SOCKET_PATH, timeout_seconds=30.0))
    target = CatalogReference(str(WORKSPACE_PATH), LIBRARY_NAME, CELL_NAME, VIEW_NAME)

    session, session_stable = _capture_pair(client.inspect_session, "session.inspect")
    libraries, libraries_stable = _capture_pair(
        lambda: client.list_catalog(
            CatalogReference(str(WORKSPACE_PATH)),
            CatalogPageRequest(max_items=500),
            deadline_ms=10_000,
        ),
        "catalog.list libraries",
    )
    cells, cells_stable = _capture_pair(
        lambda: client.list_catalog(
            CatalogReference(str(WORKSPACE_PATH), LIBRARY_NAME),
            CatalogPageRequest(max_items=500),
            deadline_ms=10_000,
        ),
        "catalog.list cells",
    )
    views, views_stable = _capture_pair(
        lambda: client.list_catalog(
            CatalogReference(str(WORKSPACE_PATH), LIBRARY_NAME, CELL_NAME),
            CatalogPageRequest(max_items=500),
            deadline_ms=10_000,
        ),
        "catalog.list views",
    )
    schematic, schematic_stable = _capture_pair(
        lambda: client.inspect_schematic(
            target,
            include_parameter_values=True,
            page_request=SchematicPageRequest(max_items_per_section=500),
            deadline_ms=20_000,
        ),
        "schematic.inspect",
    )

    mismatch = client.inspect_schematic(
        CatalogReference(str(WORKSPACE_PATH), LIBRARY_NAME, "__ads_bridge_missing_target__", VIEW_NAME),
        page_request=SchematicPageRequest(max_items_per_section=10),
        deadline_ms=10_000,
    )
    if mismatch.value is not None or mismatch.result.error is None:
        raise RuntimeError("missing explicit target did not fail closed")

    hashes_after = _hash_key_files()
    checks = {
        "session_repeat_stable": session_stable,
        "catalog_libraries_repeat_stable": libraries_stable,
        "catalog_cells_repeat_stable": cells_stable,
        "catalog_views_repeat_stable": views_stable,
        "schematic_repeat_stable": schematic_stable,
        "workspace_hashes_unchanged": hashes_before == hashes_after,
        "missing_target_rejected": mismatch.result.error.code == "NO_ACTIVE_SCHEMATIC",
        "missing_target_has_resolution": "resolution" in mismatch.result.error.details,
    }
    result = {
        "schema": "ads-bridge-m3-07-live-fixture/1",
        "target": target.to_dict(),
        "checks": checks,
        "workspace_hashes_before": hashes_before,
        "workspace_hashes_after": hashes_after,
        "snapshots": {
            "session": session,
            "catalog_libraries": libraries,
            "catalog_cells": cells,
            "catalog_views": views,
            "schematic": schematic,
        },
        "missing_target_error": mismatch.result.error.to_dict(),
    }
    if not all(checks.values()):
        raise RuntimeError("one or more M3-07 live checks failed")
    encoded = (_canonical(result) + "\n").encode("utf-8")
    _write_exclusive(output_path, encoded)
    print("ADS_BRIDGE_M3_07_LIVE_RESULT=" + encoded.decode("utf-8").rstrip("\n"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
