"""Command-line entry point for explicit ADS-local bridge diagnostics."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from ads_bridge.status import DEFAULT_STATUS_TIMEOUT_SECONDS, LocalStatusReport, probe_local_status


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ads-bridge")
    commands = parser.add_subparsers(dest="command", required=True)
    local = commands.add_parser("local", help="Operate on an explicit same-host Unix socket")
    local_commands = local.add_subparsers(dest="local_command", required=True)
    status = local_commands.add_parser("status", help="Probe endpoint safety and the fixed health operation")
    status.add_argument("--socket", required=True, dest="socket_path", help="Absolute ADS-local Unix socket path")
    status.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_STATUS_TIMEOUT_SECONDS,
        dest="timeout_seconds",
        help=f"Transport timeout in seconds (default: {DEFAULT_STATUS_TIMEOUT_SECONDS:g})",
    )
    status.add_argument("--json", action="store_true", dest="as_json", help="Emit one stable JSON object")
    return parser


def _print_status(report: LocalStatusReport, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        return
    print(f"ADS bridge local status: {report.state.value}")
    print(f"socket: {report.socket_path}")
    if report.health is not None:
        print(f"health: {report.health.status.value}")
    status_value = report.to_dict()
    error = status_value["error"]
    if isinstance(error, dict):
        print(f"error: {error['code']}: {error['message']}")


def main(argv: Sequence[str] | None = None) -> int:
    """Parse one command, print deterministic status, and return its exit code."""

    arguments = _build_parser().parse_args(argv)
    if arguments.command == "local" and arguments.local_command == "status":
        report = probe_local_status(
            arguments.socket_path,
            timeout_seconds=arguments.timeout_seconds,
        )
        _print_status(report, as_json=arguments.as_json)
        return report.exit_code
    raise RuntimeError("argparse accepted an unsupported command")  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["main"]
