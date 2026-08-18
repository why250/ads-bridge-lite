"""Inspect or recover the exact remote M4 disposable fixture without deleting data."""

from __future__ import annotations

import argparse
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
import sys
from pathlib import Path

TARGET = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk")
BASELINE = Path("/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1-baseline_wrk")
ENDPOINT = Path("/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock")
EXPECTED_BASELINE = "d850e76e56fa92390e41e3ffb7b02f38e4d9ae770141d7c3a25265bd96d5518c"

def validate_directory(path):
    metadata = path.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise RuntimeError(f"unsafe fixture directory: {path}")
    if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o755:
        raise RuntimeError(f"unexpected fixture owner or mode: {path}")
    return metadata

def tree_digest(root):
    validate_directory(root)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise RuntimeError(f"fixture contains a symbolic link: {path}")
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

def report(action, before_target, baseline, quarantine=None):
    return {
        "schema": "ads-bridge-m4-fixture-preparation/1",
        "action": action,
        "target": str(TARGET),
        "baseline": str(BASELINE),
        "target_before_sha256": before_target,
        "target_after_sha256": tree_digest(TARGET),
        "baseline_sha256": baseline,
        "expected_baseline_sha256": EXPECTED_BASELINE,
        "endpoint_exists": os.path.lexists(ENDPOINT),
        "open_fixture_processes": open_fixture_processes(),
        "quarantine": None if quarantine is None else str(quarantine),
    }

action = sys.argv[1]
target_before = tree_digest(TARGET)
baseline_digest = tree_digest(BASELINE)
if baseline_digest != EXPECTED_BASELINE:
    raise RuntimeError("the immutable baseline digest does not match the recorded R0 evidence")

if action == "inspect":
    result = report(action, target_before, baseline_digest)
elif action == "restore":
    if os.path.lexists(ENDPOINT):
        raise RuntimeError("the ADS Bridge endpoint still exists")
    if open_fixture_processes():
        raise RuntimeError("a process has the disposable fixture open")
    parent = TARGET.parent
    parent_metadata = parent.lstat()
    if stat.S_ISLNK(parent_metadata.st_mode) or not stat.S_ISDIR(parent_metadata.st_mode):
        raise RuntimeError("the fixture parent is unsafe")
    if parent_metadata.st_uid != os.getuid():
        raise RuntimeError("the fixture parent has the wrong owner")
    if TARGET.parent != BASELINE.parent or TARGET.name == BASELINE.name:
        raise RuntimeError("the fixed fixture paths are not distinct siblings")
    if target_before == EXPECTED_BASELINE:
        result = report("already_baseline", target_before, baseline_digest)
    else:
        staging = parent / f".{TARGET.name}.m4-restore-{os.getpid()}"
        quarantine = parent / f"{TARGET.name}-pre-m4-{target_before[:16]}"
        if os.path.lexists(staging) or os.path.lexists(quarantine):
            raise RuntimeError("the fixed recovery staging or quarantine path already exists")
        shutil.copytree(BASELINE, staging, symlinks=False, copy_function=shutil.copy2)
        if tree_digest(staging) != EXPECTED_BASELINE:
            raise RuntimeError("the staged baseline copy failed digest verification")
        os.rename(TARGET, quarantine)
        try:
            os.rename(staging, TARGET)
        except BaseException:
            os.rename(quarantine, TARGET)
            raise
        directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        if tree_digest(TARGET) != EXPECTED_BASELINE:
            raise RuntimeError("the restored target failed final digest verification")
        result = report(action, target_before, baseline_digest, quarantine)
else:
    raise RuntimeError("unsupported fixture preparation action")

print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
"""


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("inspect", "restore"))
    return parser.parse_args()


def main() -> int:
    """Run one fixed remote inspection or recoverable baseline restoration."""

    arguments = _arguments()
    profile = load_profile("IC_Server", environ=PROFILE_ENVIRONMENT, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    with tempfile.TemporaryDirectory(prefix="m4-") as control_directory:
        runner = SSHRunner.from_profile(profile, control_directory=control_directory)
        result = runner.run(
            ("python3", "-", arguments.action),
            input_bytes=_REMOTE_PROGRAM.encode("utf-8"),
            timeout_seconds=30.0,
        )
    if not result.succeeded or result.stderr:
        raise RuntimeError("remote M4 fixture preparation failed")
    decoded = json.loads(result.stdout.decode("ascii", errors="strict"))
    if not isinstance(decoded, dict):
        raise RuntimeError("remote M4 fixture preparation returned an invalid result")
    print(json.dumps(decoded, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
