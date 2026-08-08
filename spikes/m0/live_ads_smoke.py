"""Call M0 health and capabilities through SSH without exposing the token."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
from typing import Final

from .m0_client import (
    DEFAULT_SSH_TARGET,
    LOOPBACK_HOST,
    M0Client,
    SshTunnel,
    TOKEN_ENVIRONMENT_VARIABLE,
)


REMOTE_PORT: Final = 48_765
REMOTE_TOKEN_PATH: Final = "/home/userone/.ads-bridge-m0-05-token"
_TOKEN_RE: Final = re.compile(r"^[A-Za-z0-9_-]{43,128}$")


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((LOOPBACK_HOST, 0))
        return int(probe.getsockname()[1])


def _read_remote_token() -> str:
    # The token travels only in encrypted SSH stdout captured by this process.
    # It is not placed in argv, environment, the repository, or final output.
    remote_code = (
        "import os,stat,sys;"
        f"p={REMOTE_TOKEN_PATH!r};"
        "s=os.stat(p,follow_symlinks=False);"
        "assert stat.S_ISREG(s.st_mode) and stat.S_IMODE(s.st_mode)==0o600;"
        "sys.stdout.write(open(p,encoding='ascii').read())"
    )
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
            f'python3 -c "{remote_code}"',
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
    if completed.returncode != 0:
        raise RuntimeError("could not read the protected remote M0 token through SSH")
    token = completed.stdout.strip()
    if _TOKEN_RE.fullmatch(token) is None:
        raise RuntimeError("the protected remote M0 token has an invalid shape")
    return token


def main() -> int:
    token = _read_remote_token()
    local_port = _free_loopback_port()
    try:
        with SshTunnel(local_port=local_port, remote_port=REMOTE_PORT):
            client = M0Client(port=local_port, token=token)
            capabilities = client.call("capabilities")
            instance_id = capabilities.envelope["meta"]["server_instance_id"]
            health = client.call("health", server_instance_id=instance_id)
    finally:
        token = ""

    capabilities_data = capabilities.envelope["data"]
    health_data = health.envelope["data"]
    result = {
        "ok": capabilities.ok and health.ok,
        "transport": {
            "local_bind_host": LOOPBACK_HOST,
            "local_bind_port": local_port,
            "remote_bind_host": LOOPBACK_HOST,
            "remote_bind_port": REMOTE_PORT,
            "ssh_target": DEFAULT_SSH_TARGET,
        },
        "capabilities": {
            "dispatcher": capabilities_data["dispatcher"],
            "limits": capabilities_data["limits"],
            "operations": capabilities_data["operations"],
            "security": capabilities_data["security"],
        },
        "health": (
            health_data
            if health.ok
            else {
                "error": health.envelope["error"],
                "http_status": health.http_status,
                "status": health.envelope["status"],
            }
        ),
        "meta": health.envelope["meta"],
    }
    print(
        "ADS_BRIDGE_M0_ADS_SMOKE_RESULT="
        + json.dumps(result, ensure_ascii=False, sort_keys=True),
        flush=True,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
