"""Freeze the cold-start-verified M4 fixture as a new immutable baseline."""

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
import shutil
import stat
from pathlib import Path

TARGET = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk")
BASELINE = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1-baseline_wrk")
ENDPOINT = Path("/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock")
EXPECTED_TARGET = "d850e76e56fa92390e41e3ffb7b02f38e4d9ae770141d7c3a25265bd96d5518c"
EXPECTED_OA = "40479a822f593c41e135a5f02345c74ecfed4416ccef73f8c49d7fe3efc53aae"
OA_RELATIVE = Path("M4SdkFixture_lib/%Parameter%Mutation/schematic/sch.oa")

def validate_directory(path):
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise RuntimeError(f"unsafe M4 fixture directory: {path}")
    if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o755:
        raise RuntimeError(f"unexpected M4 fixture owner or mode: {path}")

def tree_digest(root):
    validate_directory(root)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise RuntimeError(f"M4 fixture contains a symbolic link: {path}")
        if not stat.S_ISREG(metadata.st_mode):
            continue
        relative = path.relative_to(root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()

def open_fixture_processes():
    roots = (str(TARGET) + "/", str(BASELINE) + "/")
    processes = set()
    for process in Path("/proc").glob("[0-9]*"):
        for descriptor in (process / "fd").glob("*"):
            try:
                destination = os.readlink(descriptor)
            except OSError:
                continue
            if destination in {str(TARGET), str(BASELINE)} or destination.startswith(roots):
                processes.add(int(process.name))
    return sorted(processes)

target_digest = tree_digest(TARGET)
if target_digest != EXPECTED_TARGET:
    raise RuntimeError("the cold-start-verified M4 target digest changed before baseline promotion")
if hashlib.sha256((TARGET / OA_RELATIVE).read_bytes()).hexdigest() != EXPECTED_OA:
    raise RuntimeError("the cold-start-verified M4 OA file changed before baseline promotion")
if os.path.lexists(ENDPOINT):
    raise RuntimeError("the ADS Bridge endpoint still exists")
if open_fixture_processes():
    raise RuntimeError("a process still has the new M4 fixture open")
if os.path.lexists(BASELINE):
    raise RuntimeError("the new M4 baseline path already exists")

parent = TARGET.parent
parent_metadata = parent.lstat()
if stat.S_ISLNK(parent_metadata.st_mode) or not stat.S_ISDIR(parent_metadata.st_mode):
    raise RuntimeError("the M4 fixture parent is unsafe")
if parent_metadata.st_uid != os.getuid() or BASELINE.parent != parent:
    raise RuntimeError("the M4 fixture parent has the wrong identity")
staging = parent / f".{BASELINE.name}.promote-{os.getpid()}"
if os.path.lexists(staging):
    raise RuntimeError("the M4 baseline staging path already exists")

shutil.copytree(TARGET, staging, symlinks=False, copy_function=shutil.copy2)
if tree_digest(staging) != EXPECTED_TARGET:
    raise RuntimeError("the staged M4 baseline failed digest verification")
if hashlib.sha256((staging / OA_RELATIVE).read_bytes()).hexdigest() != EXPECTED_OA:
    raise RuntimeError("the staged M4 baseline OA file failed digest verification")
os.rename(staging, BASELINE)
directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
try:
    os.fsync(directory_fd)
finally:
    os.close(directory_fd)

baseline_digest = tree_digest(BASELINE)
result = {
    "schema": "ads-bridge-m4-transactional-fixture-promotion/1",
    "target": str(TARGET),
    "baseline": str(BASELINE),
    "target_sha256": tree_digest(TARGET),
    "baseline_sha256": baseline_digest,
    "oa_sha256": hashlib.sha256((BASELINE / OA_RELATIVE).read_bytes()).hexdigest(),
    "endpoint_exists": os.path.lexists(ENDPOINT),
    "open_fixture_processes": open_fixture_processes(),
}
print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
"""


def main() -> int:
    """Create and verify the fixed baseline without overwriting any path."""

    profile = load_profile("IC_Server", environ=PROFILE_ENVIRONMENT, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    with tempfile.TemporaryDirectory(prefix="m4-") as control_directory:
        runner = SSHRunner.from_profile(profile, control_directory=control_directory)
        result = runner.run(
            ("python3", "-"),
            input_bytes=_REMOTE_PROGRAM.encode("utf-8"),
            timeout_seconds=30.0,
        )
    if not result.succeeded or result.stderr:
        raise RuntimeError("remote transactional fixture promotion failed")
    decoded = json.loads(result.stdout.decode("ascii", errors="strict"))
    if not isinstance(decoded, dict):
        raise RuntimeError("remote transactional fixture promotion returned invalid evidence")
    print(json.dumps(decoded, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
