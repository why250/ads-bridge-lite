"""One-shot live proof that the M0 client reaches a remote loopback via SSH.

This probe starts an in-memory, one-request M0-shaped HTTP endpoint on
``IC_Server_Local``.  The remote endpoint binds to ``127.0.0.1`` on an
ephemeral port and writes no remote file.  A random token is sent through the
encrypted SSH stdin stream, never through argv, environment, or output.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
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


_REMOTE_SERVER_SOURCE: Final = r'''
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import sys

token = sys.stdin.readline().strip()
if len(token) < 43:
    raise SystemExit("missing probe token")

class ProbeServer(HTTPServer):
    done = False

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        request = json.loads(self.rfile.read(length).decode("utf-8"))
        supplied = self.headers.get("Authorization", "")
        authenticated = hmac.compare_digest(supplied, "Bearer " + token)
        if authenticated and self.path == "/rpc":
            status = 200
            envelope = {
                "protocol": "ads-bridge/1",
                "request_id": request["request_id"],
                "operation": request["operation"],
                "ok": True,
                "status": "succeeded",
                "data": {
                    "probe": "m0-ssh-loopback",
                    "remote_bind_host": self.server.server_address[0],
                    "remote_bind_port": self.server.server_address[1],
                },
                "error": None,
                "warnings": [],
                "meta": {},
            }
        else:
            status = 401
            envelope = {
                "protocol": "ads-bridge/1",
                "request_id": None,
                "operation": None,
                "ok": False,
                "status": "failed",
                "data": None,
                "error": {"code": "UNAUTHORIZED"},
                "warnings": [],
                "meta": {},
            }
        body = json.dumps(envelope, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        self.server.done = True
        self.close_connection = True

server = ProbeServer(("127.0.0.1", 0), Handler)
print("ADS_BRIDGE_M0_REMOTE_READY=" + str(server.server_address[1]), flush=True)
while not server.done:
    server.handle_request()
server.server_close()
'''


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((LOOPBACK_HOST, 0))
        return int(probe.getsockname()[1])


def _remote_command() -> str:
    encoded = base64.b64encode(_REMOTE_SERVER_SOURCE.encode("utf-8")).decode("ascii")
    return f'''python3 -c "import base64;exec(base64.b64decode('{encoded}'))"'''


def main() -> int:
    token = secrets.token_urlsafe(32)
    child_environment = os.environ.copy()
    child_environment.pop(TOKEN_ENVIRONMENT_VARIABLE, None)
    server_process = subprocess.Popen(
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            DEFAULT_SSH_TARGET,
            _remote_command(),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        shell=False,
        env=child_environment,
        creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0),
    )
    try:
        assert server_process.stdin is not None
        assert server_process.stdout is not None
        server_process.stdin.write(token + "\n")
        server_process.stdin.flush()

        ready_line = server_process.stdout.readline().strip()
        prefix = "ADS_BRIDGE_M0_REMOTE_READY="
        if not ready_line.startswith(prefix):
            diagnostic = ""
            if server_process.poll() is not None and server_process.stderr is not None:
                diagnostic = server_process.stderr.read(4_096).strip()[:2_048]
            suffix = f": {diagnostic}" if diagnostic else ""
            raise RuntimeError(f"remote loopback probe did not become ready{suffix}")
        remote_port = int(ready_line.removeprefix(prefix))
        local_port = _free_loopback_port()

        with SshTunnel(local_port=local_port, remote_port=remote_port):
            response = M0Client(port=local_port, token=token).call("capabilities")

        server_process.wait(timeout=5.0)
        if server_process.returncode != 0:
            raise RuntimeError("remote loopback probe exited unsuccessfully")
        data = response.envelope["data"]
        result = {
            "ok": response.ok,
            "http_status": response.http_status,
            "probe": data["probe"],
            "local_bind_host": LOOPBACK_HOST,
            "local_bind_port": local_port,
            "remote_bind_host": data["remote_bind_host"],
            "remote_bind_port": data["remote_bind_port"],
            "ssh_target": DEFAULT_SSH_TARGET,
        }
        print(
            "ADS_BRIDGE_M0_SSH_TUNNEL_RESULT="
            + json.dumps(result, ensure_ascii=False, sort_keys=True),
            flush=True,
        )
        return 0 if response.ok else 1
    finally:
        if server_process.poll() is None:
            server_process.terminate()
            try:
                server_process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                server_process.kill()
                server_process.wait(timeout=5.0)


if __name__ == "__main__":
    raise SystemExit(main())
