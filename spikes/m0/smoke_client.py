"""Command-line smoke client for one M0 operation through an SSH tunnel."""

from __future__ import annotations

import argparse
import json
import os
from typing import Sequence

from .m0_client import M0Client, SshTunnel, TOKEN_ENVIRONMENT_VARIABLE


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Call the loopback-only ADS M0 bridge through IC_Server_Local",
    )
    parser.add_argument("operation", choices=("health", "capabilities"))
    parser.add_argument("--local-port", type=int, required=True)
    parser.add_argument("--remote-port", type=int, required=True)
    parser.add_argument("--deadline-ms", type=int, default=5_000)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    token = os.environ.get(TOKEN_ENVIRONMENT_VARIABLE)
    if not token:
        raise SystemExit(
            f"set {TOKEN_ENVIRONMENT_VARIABLE} in the current process; "
            "the token is intentionally not accepted as a command-line argument"
        )

    with SshTunnel(
        local_port=arguments.local_port,
        remote_port=arguments.remote_port,
    ):
        response = M0Client(port=arguments.local_port, token=token).call(
            arguments.operation,
            deadline_ms=arguments.deadline_ms,
        )
    print(json.dumps(response.envelope, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if response.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
