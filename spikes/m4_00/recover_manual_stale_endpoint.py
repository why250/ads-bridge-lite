"""Remove the one frozen stale manual endpoint after exact identity checks."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

PACKAGE_ROOT = Path(
    "/home/userone/.local/share/ads-bridge/profiles/default-8cfaacbbf96a/clients/"
    "manual-readonly/releases/sha256-1a4dea4c4515ab93aa4ef990"
)
SOCKET_ROOT = Path("/home/userone/.local/share/ads-bridge/manual/socket")
SOCKET_PATH = SOCKET_ROOT / "endpoint.sock"
EXPECTED_DIRECTORY_DEVICE = 64770
EXPECTED_DIRECTORY_INODE = 1086680898
EXPECTED_SOCKET_DEVICE = 64770
EXPECTED_SOCKET_INODE = 1618128177


def main() -> int:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(PACKAGE_ROOT))

    import ads_bridge.addon as addon

    directory_metadata = os.lstat(SOCKET_ROOT)
    if (
        not stat.S_ISDIR(directory_metadata.st_mode)
        or directory_metadata.st_dev != EXPECTED_DIRECTORY_DEVICE
        or directory_metadata.st_ino != EXPECTED_DIRECTORY_INODE
    ):
        raise RuntimeError("manual socket directory identity changed")

    process_lock = addon._EndpointProcessLock.acquire(str(SOCKET_PATH))
    try:
        socket_identity = addon._owned_socket_identity(str(SOCKET_PATH))
        expected_socket = addon._FileIdentity(EXPECTED_SOCKET_DEVICE, EXPECTED_SOCKET_INODE)
        if socket_identity != expected_socket:
            raise RuntimeError("manual stale endpoint identity changed")
        addon._probe_stale_socket(str(SOCKET_PATH))
        process_lock.assert_path_identity()
        removed = addon._remove_exact_owned_socket(str(SOCKET_PATH), expected_socket)
        if not removed or os.path.lexists(SOCKET_PATH):
            raise RuntimeError("manual stale endpoint cleanup did not complete")
    finally:
        process_lock.release()

    result = {
        "schema": "ads-bridge-m4-00-manual-stale-cleanup/1",
        "removed": True,
        "socket_device": EXPECTED_SOCKET_DEVICE,
        "socket_inode": EXPECTED_SOCKET_INODE,
        "socket_root_empty": not tuple(SOCKET_ROOT.iterdir()),
    }
    print(json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0 if result["socket_root_empty"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
