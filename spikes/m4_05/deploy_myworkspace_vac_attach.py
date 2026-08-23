"""Deploy the fixed MyWorkspace SRC3.Vac ADS bootstrap."""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import tempfile
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.config import load_profile  # noqa: E402
from ads_bridge.ssh import SSHRunner  # noqa: E402

PROFILE_ENVIRONMENT = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
}
SOURCE_FILE = Path(__file__).with_name("manual_attach_myworkspace_vac.py")

_REMOTE_PROGRAM = r"""\
import base64
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

ROOT = Path("/home/userone/.local/share/ads-bridge/spikes")
digest = sys.argv[1]
content = base64.b64decode(sys.argv[2], validate=True)
if hashlib.sha256(content).hexdigest() != digest:
    raise RuntimeError("MyWorkspace bootstrap transport digest mismatch")

root_metadata = ROOT.lstat()
if stat.S_ISLNK(root_metadata.st_mode) or not stat.S_ISDIR(root_metadata.st_mode):
    raise RuntimeError("MyWorkspace bootstrap root is unsafe")
if root_metadata.st_uid != os.getuid():
    raise RuntimeError("MyWorkspace bootstrap root has the wrong owner")

directory = ROOT / f"m4-myworkspace-vac-{digest[:16]}"
path = directory / "manual_attach_myworkspace_vac.py"
created = False
if not os.path.lexists(directory):
    os.mkdir(directory, 0o700)
directory_metadata = directory.lstat()
if stat.S_ISLNK(directory_metadata.st_mode) or not stat.S_ISDIR(directory_metadata.st_mode):
    raise RuntimeError("MyWorkspace bootstrap directory is unsafe")
if directory_metadata.st_uid != os.getuid() or stat.S_IMODE(directory_metadata.st_mode) != 0o700:
    raise RuntimeError("MyWorkspace bootstrap directory has unsafe metadata")

if os.path.lexists(path):
    path_metadata = path.lstat()
    if stat.S_ISLNK(path_metadata.st_mode) or not stat.S_ISREG(path_metadata.st_mode):
        raise RuntimeError("MyWorkspace bootstrap path is unsafe")
    if path_metadata.st_uid != os.getuid() or stat.S_IMODE(path_metadata.st_mode) != 0o600:
        raise RuntimeError("MyWorkspace bootstrap file has unsafe metadata")
    if path.read_bytes() != content:
        raise RuntimeError("MyWorkspace bootstrap content-address collision")
else:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb", closefd=False) as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.close(descriptor)
    created = True

actual = path.read_bytes()
result = {
    "schema": "ads-bridge-m4-myworkspace-bootstrap-deployment/1",
    "created": created,
    "path": str(path),
    "size": len(actual),
    "sha256": hashlib.sha256(actual).hexdigest(),
    "uid": path.lstat().st_uid,
    "mode": f"{stat.S_IMODE(path.lstat().st_mode):04o}",
}
print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
"""


def main() -> int:
    """Publish and verify one immutable content-addressed MyWorkspace bootstrap."""

    content = SOURCE_FILE.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    encoded = base64.b64encode(content).decode("ascii")
    profile = load_profile("IC_Server", environ=PROFILE_ENVIRONMENT, cwd=SOURCE_ROOT, home=SOURCE_ROOT)
    with tempfile.TemporaryDirectory(prefix="m4-") as control_directory:
        runner = SSHRunner.from_profile(profile, control_directory=control_directory)
        result = runner.run(
            ("python3", "-", digest, encoded),
            input_bytes=_REMOTE_PROGRAM.encode("utf-8"),
            timeout_seconds=30.0,
        )
    if not result.succeeded or result.stderr:
        raise RuntimeError("remote MyWorkspace bootstrap deployment failed")
    decoded = json.loads(result.stdout.decode("ascii", errors="strict"))
    if not isinstance(decoded, dict) or decoded.get("sha256") != digest:
        raise RuntimeError("remote MyWorkspace bootstrap deployment returned invalid evidence")
    print(json.dumps(decoded, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
