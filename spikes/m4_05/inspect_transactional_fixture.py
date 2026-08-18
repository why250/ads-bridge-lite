"""Inspect the new transactional M4 fixture after ADS exits."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import SSHRunner, load_profile  # noqa: E402

PROFILE_ENVIRONMENT = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
}

_REMOTE_PROGRAM = r"""\
import hashlib
import json
import os
import stat
from pathlib import Path

TARGET = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk")
BASELINE = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1-baseline_wrk")
ENDPOINT = Path("/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock")
EXPECTED_DIGEST = "d850e76e56fa92390e41e3ffb7b02f38e4d9ae770141d7c3a25265bd96d5518c"
OA_FILE = TARGET / "M4SdkFixture_lib" / "%Parameter%Mutation" / "schematic" / "sch.oa"

def validate_directory(path):
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise RuntimeError(f"unsafe transactional fixture directory: {path}")
    if metadata.st_uid != os.getuid():
        raise RuntimeError(f"transactional fixture has the wrong owner: {path}")

def tree_digest(root):
    validate_directory(root)
    digest = hashlib.sha256()
    file_records = []
    for path in sorted(root.rglob("*")):
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise RuntimeError(f"transactional fixture contains a symbolic link: {path}")
        if not stat.S_ISREG(metadata.st_mode):
            continue
        relative = path.relative_to(root).as_posix()
        content = path.read_bytes()
        digest.update(len(relative.encode("utf-8")).to_bytes(8, "big"))
        digest.update(relative.encode("utf-8"))
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
        file_records.append({
            "path": relative,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        })
    return digest.hexdigest(), file_records

def open_fixture_processes():
    root = str(TARGET) + "/"
    processes = set()
    for process in Path("/proc").glob("[0-9]*"):
        for descriptor in (process / "fd").glob("*"):
            try:
                destination = os.readlink(descriptor)
            except OSError:
                continue
            if destination == str(TARGET) or destination.startswith(root):
                processes.add(int(process.name))
    return sorted(processes)

digest, files = tree_digest(TARGET)
oa_content = OA_FILE.read_bytes()
result = {
    "schema": "ads-bridge-m4-transactional-fixture-inspection/1",
    "target": str(TARGET),
    "target_sha256": digest,
    "expected_sha256": EXPECTED_DIGEST,
    "target_matches_creation": digest == EXPECTED_DIGEST,
    "baseline_exists": os.path.lexists(BASELINE),
    "endpoint_exists": os.path.lexists(ENDPOINT),
    "open_fixture_processes": open_fixture_processes(),
    "oa_file": {
        "path": str(OA_FILE),
        "size": len(oa_content),
        "sha256": hashlib.sha256(oa_content).hexdigest(),
    },
    "files": files,
}
print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
"""


def main() -> int:
    """Print the fixed post-exit fixture inspection evidence."""

    profile = load_profile("IC_Server", environ=PROFILE_ENVIRONMENT, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    with tempfile.TemporaryDirectory(prefix="m4-") as control_directory:
        runner = SSHRunner.from_profile(profile, control_directory=control_directory)
        result = runner.run(
            ("python3", "-"),
            input_bytes=_REMOTE_PROGRAM.encode("utf-8"),
            timeout_seconds=30.0,
        )
    if not result.succeeded or result.stderr:
        raise RuntimeError("remote transactional fixture inspection failed")
    decoded = json.loads(result.stdout.decode("ascii", errors="strict"))
    if not isinstance(decoded, dict):
        raise RuntimeError("remote transactional fixture inspection returned invalid evidence")
    print(json.dumps(decoded, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
