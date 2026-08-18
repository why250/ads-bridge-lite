"""Compare the fixed M4 fixture copies through read-only remote metadata."""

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
import re
import stat
from pathlib import Path

ROOTS = {
    "baseline": Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1-baseline_wrk"),
    "current": Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1_wrk"),
    "pre_m4": Path("/home/userone/.local/share/ads-bridge/live/r0-04-20260815-a1_wrk-pre-m4-76636397305ae888"),
}
TEXT_FILES = (
    "cds.lib",
    "lib.defs",
    "R0Disposable_lib/.oalib",
    "R0Disposable_lib/%Parameter%Mutation/schematic/master.tag",
)
OA_FILE = "R0Disposable_lib/%Parameter%Mutation/schematic/sch.oa"

def file_records(root):
    metadata = root.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise RuntimeError(f"unsafe fixture root: {root}")
    records = {}
    for path in sorted(root.rglob("*")):
        item_metadata = path.lstat()
        relative = path.relative_to(root).as_posix()
        if stat.S_ISLNK(item_metadata.st_mode):
            records[relative] = {"kind": "symlink", "target": os.readlink(path)}
        elif stat.S_ISDIR(item_metadata.st_mode):
            records[relative] = {
                "kind": "directory",
                "mode": f"{stat.S_IMODE(item_metadata.st_mode):04o}",
            }
        elif stat.S_ISREG(item_metadata.st_mode):
            content = path.read_bytes()
            records[relative] = {
                "kind": "file",
                "mode": f"{stat.S_IMODE(item_metadata.st_mode):04o}",
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        else:
            records[relative] = {"kind": "other"}
    return {
        "mode": f"{stat.S_IMODE(metadata.st_mode):04o}",
        "uid": metadata.st_uid,
        "entries": records,
        "selected_text": {
            relative: (root / relative).read_text(encoding="utf-8", errors="backslashreplace")
            for relative in TEXT_FILES
        },
        "oa_identifiers": sorted(
            {
                match.decode("ascii")
                for match in re.findall(rb"[ -~]{3,}", (root / OA_FILE).read_bytes())
                if any(term in match.lower() for term in (b"r1", b"res", b"ohm", b"parameter"))
            }
        ),
    }

def difference(left, right):
    left_entries = left["entries"]
    right_entries = right["entries"]
    left_names = set(left_entries)
    right_names = set(right_entries)
    return {
        "added": sorted(right_names - left_names),
        "removed": sorted(left_names - right_names),
        "changed": sorted(
            name for name in left_names & right_names if left_entries[name] != right_entries[name]
        ),
    }

roots = {name: file_records(path) for name, path in ROOTS.items()}
result = {
    "schema": "ads-bridge-m4-fixture-file-diagnostic/1",
    "roots": roots,
    "baseline_to_current": difference(roots["baseline"], roots["current"]),
    "baseline_to_pre_m4": difference(roots["baseline"], roots["pre_m4"]),
}
print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
"""


def main() -> int:
    """Print a deterministic metadata comparison for the three fixed fixture copies."""

    profile = load_profile("IC_Server", environ=PROFILE_ENVIRONMENT, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    with tempfile.TemporaryDirectory(prefix="m4-") as control_directory:
        runner = SSHRunner.from_profile(profile, control_directory=control_directory)
        result = runner.run(
            ("python3", "-"),
            input_bytes=_REMOTE_PROGRAM.encode("utf-8"),
            timeout_seconds=30.0,
        )
    if not result.succeeded or result.stderr:
        raise RuntimeError("remote M4 fixture file diagnosis failed")
    decoded = json.loads(result.stdout.decode("ascii", errors="strict"))
    if not isinstance(decoded, dict):
        raise RuntimeError("remote M4 fixture file diagnosis returned an invalid result")
    print(json.dumps(decoded, ensure_ascii=True, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
