"""Prepare the protected remote token used by the one-time M0 ADS bootstrap."""

from __future__ import annotations

import os
import subprocess
from typing import Final

from .m0_client import DEFAULT_SSH_TARGET, TOKEN_ENVIRONMENT_VARIABLE


REMOTE_TOKEN_PATH: Final = "/home/userone/.ads-bridge-m0-05-token"
REMOTE_PORT: Final = 48_765

_REMOTE_SOURCE: Final = r'''
import os
import secrets
import socket
import stat

path = "/home/userone/.ads-bridge-m0-05-token"
if os.path.lexists(path):
    raise SystemExit("protected M0 token path already exists")

probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    probe.bind(("127.0.0.1", 48765))
finally:
    probe.close()

descriptor = None
created = False
try:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    created = True
    payload = (secrets.token_urlsafe(32) + "\n").encode("ascii")
    if os.write(descriptor, payload) != len(payload):
        raise OSError("short token write")
    os.fsync(descriptor)
finally:
    if descriptor is not None:
        os.close(descriptor)

metadata = os.stat(path, follow_symlinks=False)
if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600:
    if created:
        os.unlink(path)
    raise SystemExit("protected M0 token file validation failed")
print(
    "ADS_BRIDGE_M0_TOKEN_READY="
    + "uid:{},mode:{:o},size:{}".format(
        metadata.st_uid,
        stat.S_IMODE(metadata.st_mode),
        metadata.st_size,
    ),
    flush=True,
)
'''


def main() -> int:
    if "'" in _REMOTE_SOURCE:
        raise RuntimeError("remote bootstrap source must not contain a single quote")
    child_environment = os.environ.copy()
    child_environment.pop(TOKEN_ENVIRONMENT_VARIABLE, None)
    completed = subprocess.run(
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            DEFAULT_SSH_TARGET,
            "python3 -c '" + _REMOTE_SOURCE + "'",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        env=child_environment,
        creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0),
        timeout=20.0,
        check=False,
    )
    output = completed.stdout.strip()
    if completed.returncode != 0 or not output.startswith("ADS_BRIDGE_M0_TOKEN_READY="):
        diagnostic = completed.stderr.strip()[:2_048]
        suffix = f": {diagnostic}" if diagnostic else ""
        raise RuntimeError(f"could not prepare protected remote M0 token{suffix}")
    print(output, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
