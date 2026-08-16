"""Exercise endpoint locking and stale-socket recovery on a real POSIX host."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package-root", type=Path, required=True)
    return parser


def _new_socket(path: Path, *, listening: bool) -> socket.socket:
    endpoint = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    endpoint.bind(str(path))
    os.chmod(path, 0o600)
    if listening:
        endpoint.listen(1)
    return endpoint


def main() -> int:
    arguments = _parser().parse_args()
    package_root = arguments.package_root.resolve(strict=True)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(package_root))

    import ads_bridge.addon as addon

    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="ads-bridge-m4-00-endpoint-") as temporary:
        socket_root = Path(temporary) / "socket"
        socket_root.mkdir(mode=0o700)
        socket_path = socket_root / "endpoint.sock"

        stale_server = _new_socket(socket_path, listening=False)
        stale_identity = addon._owned_socket_identity(str(socket_path))
        stale_server.close()
        process_lock = addon._EndpointProcessLock.acquire(str(socket_path))
        try:
            checks["stale_socket_recovered"] = addon._recover_stale_socket(
                str(socket_path), process_lock
            ) and not os.path.lexists(socket_path)
        finally:
            process_lock.release()

        live_server = _new_socket(socket_path, listening=True)
        process_lock = addon._EndpointProcessLock.acquire(str(socket_path))
        try:
            try:
                addon._recover_stale_socket(str(socket_path), process_lock)
            except RuntimeError as exc:
                checks["live_listener_preserved"] = "live listener" in str(exc) and socket_path.is_socket()
            else:
                checks["live_listener_preserved"] = False
        finally:
            process_lock.release()
            live_server.close()
            socket_path.unlink()

        first_lock = addon._EndpointProcessLock.acquire(str(socket_path))
        try:
            try:
                addon._EndpointProcessLock.acquire(str(socket_path))
            except RuntimeError as exc:
                checks["held_lock_rejected"] = "another process holds" in str(exc)
            else:
                checks["held_lock_rejected"] = False
        finally:
            first_lock.release()

        original_server = _new_socket(socket_path, listening=False)
        original_identity = addon._owned_socket_identity(str(socket_path))
        original_server.close()
        socket_path.unlink()
        replacement_server = _new_socket(socket_path, listening=False)
        try:
            try:
                addon._remove_exact_owned_socket(str(socket_path), original_identity)
            except RuntimeError as exc:
                checks["replacement_inode_preserved"] = "identity changed" in str(exc) and socket_path.is_socket()
            else:
                checks["replacement_inode_preserved"] = False
        finally:
            replacement_server.close()
            replacement_identity = addon._owned_socket_identity(str(socket_path))
            addon._remove_exact_owned_socket(str(socket_path), replacement_identity)

        checks["stale_identity_was_real"] = stale_identity.device > 0 and stale_identity.inode > 0
        checks["socket_root_empty"] = not tuple(socket_root.iterdir())

    result = {
        "schema": "ads-bridge-m4-00-endpoint-recovery-probe/1",
        "python": sys.version.split()[0],
        "checks": checks,
        "ok": all(checks.values()),
    }
    print(json.dumps(result, separators=(",", ":"), sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
