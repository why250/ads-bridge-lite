"""Command-line entry point for reads, raw scripts, and lifecycle control."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from uuid import UUID

from ads_bridge._json import JSONValue
from ads_bridge.catalog import CatalogReference
from ads_bridge.client import (
    DEFAULT_LOCAL_TIMEOUT_SECONDS,
    AdsClient,
    EndpointUnavailableError,
    ForwardedAdsClient,
    ResponseProtocolError,
)
from ads_bridge.config import BridgeProfile, ConfigurationError, load_profile
from ads_bridge.errors import BridgeError
from ads_bridge.facade import AdsReadClient, ReadResponseError
from ads_bridge.lifecycle import (
    DEFAULT_CLIENT_ID,
    LIFECYCLE_SCHEMA,
    LifecycleError,
    LifecycleErrorCode,
    LifecycleManager,
    LifecycleReport,
)
from ads_bridge.loader_install import (
    LOADER_INSTALL_SCHEMA,
    LoaderInstaller,
    LoaderInstallError,
    LoaderInstallReport,
    loader_socket_path,
)
from ads_bridge.operations import MAX_SCRIPT_SOURCE_CODEPOINTS
from ads_bridge.paging import CatalogFilter, CatalogPageRequest, SchematicFilter, SchematicPageRequest
from ads_bridge.protocol import ProtocolError, new_request_id
from ads_bridge.results import ExecutionResult, ExecutionState
from ads_bridge.status import DEFAULT_STATUS_TIMEOUT_SECONDS, LocalStatusReport, probe_local_status

DEFAULT_CONTROL_DIRECTORY = Path.home() / ".ads-bridge" / "control"
DEFAULT_STATE_ROOT = Path.home() / ".ads-bridge" / "state"
DEFAULT_SOURCE_DIRECTORY = Path(__file__).resolve().parent
_LIFECYCLE_COMMANDS = ("init", "start", "stop", "restart", "status", "profile")
_RUNTIME_MANAGEMENT_COMMANDS = ("install", "check", "disable", "uninstall")
_RUNTIME_ENDPOINT_COMMANDS = ("status", "activate", "rollback")
_LOCAL_READ_OPERATIONS = {
    "session": "session.inspect",
    "catalog": "catalog.list",
    "schematic": "schematic.inspect",
}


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
    read_options = argparse.ArgumentParser(add_help=False)
    read_options.add_argument("--socket", required=True, dest="socket_path", help="Absolute ADS-local Unix socket path")
    read_options.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_LOCAL_TIMEOUT_SECONDS,
        dest="timeout_seconds",
        help=f"Transport timeout in seconds (default: {DEFAULT_LOCAL_TIMEOUT_SECONDS:g})",
    )
    read_options.add_argument("--deadline-ms", type=int, help="Explicit bounded operation deadline")
    read_options.add_argument("--request-id", help="Canonical request ID for explicit safe replay")
    local_commands.add_parser(
        "session",
        parents=[read_options],
        help="Read one stable session/workspace/window snapshot as JSON",
    )
    catalog = local_commands.add_parser(
        "catalog",
        parents=[read_options],
        help="List one exact workspace/library/cell scope as JSON",
    )
    catalog.add_argument("--workspace-path", required=True, help="Canonical absolute POSIX workspace path")
    catalog.add_argument("--library", help="Exact case-sensitive library name")
    catalog.add_argument("--cell", help="Exact case-sensitive cell name")
    catalog.add_argument("--name-prefix", help="Case-sensitive child name prefix")
    catalog.add_argument("--view-type-name", help="Exact view type filter for a cell scope")
    catalog.add_argument("--max-items", type=int, default=100, help="Maximum catalog entries in this page")
    catalog.add_argument("--cursor", help="Opaque catalog pagination cursor")
    schematic = local_commands.add_parser(
        "schematic",
        parents=[read_options],
        help="Read one exact or focused schematic page as JSON",
    )
    schematic.add_argument("--workspace-path", help="Exact target workspace path; requires the full LCV")
    schematic.add_argument("--library", help="Exact target library; requires the full LCV")
    schematic.add_argument("--cell", help="Exact target cell; requires the full LCV")
    schematic.add_argument("--view", help="Exact target view; requires the full LCV")
    schematic.add_argument("--include-parameter-values", action="store_true")
    schematic.add_argument("--instance-prefix", help="Case-sensitive instance prefix")
    schematic.add_argument("--net-prefix", help="Case-sensitive net prefix")
    schematic.add_argument("--pin-id-prefix", help="Case-sensitive instance-pin ID prefix")
    schematic.add_argument("--parameter-name-prefix", help="Case-sensitive parameter name prefix")
    schematic.add_argument(
        "--max-items-per-section",
        type=int,
        default=100,
        help="Maximum entries returned in each schematic section",
    )
    schematic.add_argument("--cursor", help="Opaque schematic pagination cursor")
    script = commands.add_parser("script", help="Execute raw source through an established SSH forwarding")
    script_commands = script.add_subparsers(dest="script_command", required=True)
    script_execute = script_commands.add_parser(
        "execute",
        help="Execute one explicit Python or AEL source file and emit a formal JSON result",
    )
    script_execute.add_argument("--profile", dest="profile_name", help="Exact case-sensitive profile name")
    script_execute.add_argument("--config", dest="config_path", help="Explicit bridge .env configuration path")
    script_execute.add_argument("--language", required=True, choices=("python", "ael"))
    source = script_execute.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path, dest="source_file", help="Explicit UTF-8 source file")
    source.add_argument("--stdin", action="store_true", help="Read UTF-8 source from standard input")
    script_execute.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_LOCAL_TIMEOUT_SECONDS,
        dest="timeout_seconds",
        help=f"Transport timeout in seconds (default: {DEFAULT_LOCAL_TIMEOUT_SECONDS:g})",
    )
    script_execute.add_argument("--deadline-ms", type=int, help="Explicit bounded host execution deadline")
    script_execute.add_argument("--request-id", help="Canonical request ID; the CLI never retries automatically")
    lifecycle_options = argparse.ArgumentParser(add_help=False)
    lifecycle_options.add_argument("--profile", dest="profile_name", help="Exact case-sensitive profile name")
    lifecycle_options.add_argument("--config", dest="config_path", help="Explicit bridge .env configuration path")
    lifecycle_options.add_argument("--client-id", default=DEFAULT_CLIENT_ID, help="Stable local client identity")
    lifecycle_options.add_argument(
        "--control-dir",
        type=Path,
        default=DEFAULT_CONTROL_DIRECTORY,
        help="Private local SSH ControlMaster directory",
    )
    lifecycle_options.add_argument(
        "--state-root",
        type=Path,
        default=DEFAULT_STATE_ROOT,
        help="Private local lifecycle state root",
    )
    lifecycle_options.add_argument(
        "--source-directory",
        type=Path,
        default=DEFAULT_SOURCE_DIRECTORY,
        help="Flat ads_bridge package directory to deploy",
    )
    lifecycle_options.add_argument(
        "--ssh-executable", default="ssh", help="OpenSSH executable with ControlMaster support"
    )
    lifecycle_options.add_argument("--json", action="store_true", dest="as_json", help="Emit one stable JSON object")
    for command in _LIFECYCLE_COMMANDS:
        commands.add_parser(command, parents=[lifecycle_options], help=f"Run the M2 {command} lifecycle command")
    runtime = commands.add_parser("runtime", help="Manage the fixed Addon loader and verified releases")
    runtime_commands = runtime.add_subparsers(dest="runtime_command", required=True)
    runtime_install = runtime_commands.add_parser(
        "install",
        parents=[lifecycle_options],
        help="Install or CAS-upgrade the fixed loader",
    )
    runtime_install.add_argument(
        "--expected-current-release",
        help="CAS precondition required when a loader upgrade must migrate the active release",
    )
    for command in ("check", "disable", "uninstall"):
        runtime_commands.add_parser(
            command,
            parents=[lifecycle_options],
            help=f"Run the fixed loader {command} command",
        )
    runtime_status = runtime_commands.add_parser(
        "status",
        parents=[lifecycle_options],
        help="Read the active verified release identity",
    )
    runtime_status.add_argument("--request-id", help="Canonical request ID for explicit safe replay")
    for command in ("activate", "rollback"):
        transition = runtime_commands.add_parser(
            command,
            parents=[lifecycle_options],
            help=f"Run one verified runtime {command}",
        )
        transition.add_argument("--release-sha256", required=True, help="Exact selected release SHA-256")
        transition.add_argument(
            "--expected-current-release",
            required=True,
            help="CAS precondition for the current release SHA-256",
        )
        transition.add_argument("--request-id", help="Canonical request ID for explicit safe replay")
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


def _print_lifecycle_report(report: LifecycleReport, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        return
    print(f"ADS bridge {report.command}: {report.state.value}")
    print(f"profile: {report.profile_scope}")
    print(f"client: {report.client_id}")
    for key, value in sorted(report.details.items()):
        print(f"{key}: {value}")


def _print_loader_report(report: LoaderInstallReport, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        return
    print(f"ADS bridge runtime {report.command}: {report.state.value}")
    print(f"profile: {report.profile_scope}")
    print(f"client: {report.client_id}")
    print(f"loader_version: {report.loader_version}")
    if report.active_release_sha256 is not None:
        print(f"active_release_sha256: {report.active_release_sha256}")
    if report.startup_phase is not None:
        print(f"startup_phase: {report.startup_phase}")
    if report.startup_error_code is not None:
        print(f"startup_error_code: {report.startup_error_code}")


def _print_execution_result(result: ExecutionResult) -> None:
    print(json.dumps(result.to_dict(), ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True))


def _read_failure(operation: str, request_id: str | None, code: str, message: str) -> ExecutionResult:
    return ExecutionResult.failure(
        request_id=request_id,
        operation=operation,
        error=BridgeError.from_code(code, message),
        execution_state=ExecutionState.NOT_STARTED,
        metadata={"replayed": False},
    )


def _local_request_id(value: object) -> str:
    if value is None:
        return new_request_id()
    if not isinstance(value, str):  # pragma: no cover - argparse currently returns str or None
        raise TypeError("request ID must be a string")
    try:
        parsed = UUID(value)
    except ValueError:
        raise ValueError("request ID must be a canonical lowercase UUID") from None
    if len(value) != 36 or str(parsed) != value:
        raise ValueError("request ID must be a canonical lowercase UUID")
    return value


def _schematic_target(arguments: argparse.Namespace) -> CatalogReference | None:
    components = (
        arguments.workspace_path,
        arguments.library,
        arguments.cell,
        arguments.view,
    )
    if all(component is None for component in components):
        return None
    if any(component is None for component in components):
        raise ValueError("an explicit schematic target requires workspace, library, cell, and view")
    return CatalogReference(
        arguments.workspace_path,
        arguments.library,
        arguments.cell,
        arguments.view,
    )


def _run_local_read(arguments: argparse.Namespace) -> int:
    local_command: str = arguments.local_command
    operation = _LOCAL_READ_OPERATIONS[local_command]
    request_id: str | None = None
    try:
        request_id = _local_request_id(arguments.request_id)
        client = AdsReadClient(AdsClient.local(arguments.socket_path, timeout_seconds=arguments.timeout_seconds))
        if local_command == "session":
            result = client.inspect_session(deadline_ms=arguments.deadline_ms, request_id=request_id).result
        elif local_command == "catalog":
            scope = CatalogReference(
                arguments.workspace_path,
                library=arguments.library,
                cell=arguments.cell,
            )
            catalog_page_request = CatalogPageRequest(
                CatalogFilter(arguments.name_prefix, arguments.view_type_name),
                max_items=arguments.max_items,
                cursor=arguments.cursor,
            )
            result = client.list_catalog(
                scope,
                catalog_page_request,
                deadline_ms=arguments.deadline_ms,
                request_id=request_id,
            ).result
        elif local_command == "schematic":
            schematic_page_request = SchematicPageRequest(
                SchematicFilter(
                    arguments.instance_prefix,
                    arguments.net_prefix,
                    arguments.pin_id_prefix,
                    arguments.parameter_name_prefix,
                ),
                max_items_per_section=arguments.max_items_per_section,
                cursor=arguments.cursor,
            )
            result = client.inspect_schematic(
                _schematic_target(arguments),
                include_parameter_values=arguments.include_parameter_values,
                page_request=schematic_page_request,
                deadline_ms=arguments.deadline_ms,
                request_id=request_id,
            ).result
        else:  # pragma: no cover - argparse owns the command set
            raise RuntimeError("argparse accepted an unsupported local read command")
        exit_code = 0 if result.ok else 1
    except (TypeError, ValueError):
        result = _read_failure(
            operation,
            request_id,
            "INVALID_REQUEST",
            "Local read command configuration is invalid.",
        )
        exit_code = 2
    except EndpointUnavailableError:
        result = _read_failure(
            operation,
            request_id,
            "ENDPOINT_UNAVAILABLE",
            "ADS local endpoint is unavailable, stale, or unsafe.",
        )
        exit_code = 1
    except (ResponseProtocolError, ReadResponseError):
        result = _read_failure(
            operation,
            request_id,
            "INTERNAL_ERROR",
            "ADS local endpoint returned an invalid structured read response.",
        )
        exit_code = 1
    _print_execution_result(result)
    return exit_code


def _read_script_source(arguments: argparse.Namespace) -> str:
    if arguments.stdin:
        source = sys.stdin.read(MAX_SCRIPT_SOURCE_CODEPOINTS + 1)
    else:
        source_file: Path = arguments.source_file
        with source_file.open("r", encoding="utf-8", newline="") as stream:
            source = stream.read(MAX_SCRIPT_SOURCE_CODEPOINTS + 1)
    if len(source) > MAX_SCRIPT_SOURCE_CODEPOINTS:
        raise ValueError("script source exceeds the protocol code-point limit")
    return source


def _run_script_execute(arguments: argparse.Namespace) -> int:
    request_id: str | None = None
    try:
        request_id = _local_request_id(arguments.request_id)
        source = _read_script_source(arguments)
    except (OSError, TypeError, UnicodeError, ValueError):
        result = _read_failure(
            "script.execute",
            request_id,
            "INVALID_REQUEST",
            "Raw script source or request identity is invalid.",
        )
        _print_execution_result(result)
        return 2
    try:
        profile = load_profile(arguments.profile_name, config_path=arguments.config_path)
        if profile.local_port is None:
            raise ValueError("script execution requires a configured local forwarding port")
    except (ConfigurationError, OSError, TypeError, ValueError):
        result = _read_failure(
            "script.execute",
            request_id,
            "INVALID_REQUEST",
            "Raw script profile or forwarding configuration is invalid.",
        )
        _print_execution_result(result)
        return 2
    try:
        client = ForwardedAdsClient(profile.local_port, timeout_seconds=arguments.timeout_seconds)
        result = client.execute_script(
            arguments.language,
            source,
            deadline_ms=arguments.deadline_ms,
            request_id=request_id,
        )
        exit_code = 0 if result.ok else 1
    except EndpointUnavailableError:
        result = _read_failure(
            "script.execute",
            request_id,
            "ENDPOINT_UNAVAILABLE",
            "The configured raw script endpoint is unavailable.",
        )
        exit_code = 1
    except (ProtocolError, TypeError, ValueError):
        result = _read_failure(
            "script.execute",
            request_id,
            "INVALID_REQUEST",
            "Raw script transport timeout, deadline, language, or payload is invalid.",
        )
        exit_code = 2
    except ResponseProtocolError:
        result = _read_failure(
            "script.execute",
            request_id,
            "INTERNAL_ERROR",
            "The raw script endpoint returned an invalid structured response.",
        )
        exit_code = 1
    _print_execution_result(result)
    return exit_code


def _lifecycle_failure(
    command: str,
    error: LifecycleError,
    *,
    profile_scope: str | None,
    client_id: str,
) -> dict[str, JSONValue]:
    return {
        "schema": LIFECYCLE_SCHEMA,
        "ok": False,
        "command": command,
        "state": "error",
        "profile_scope": profile_scope,
        "client_id": client_id,
        "details": {},
        "error": {"code": error.code.value, "message": error.safe_message},
    }


def _print_lifecycle_failure(failure: dict[str, JSONValue], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(failure, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        return
    print(f"ADS bridge {failure['command']}: error")
    error = failure["error"]
    if isinstance(error, dict):
        print(f"error: {error['code']}: {error['message']}")


def _run_lifecycle(arguments: argparse.Namespace) -> int:
    command: str = arguments.command
    profile_scope: str | None = None
    try:
        profile = load_profile(arguments.profile_name, config_path=arguments.config_path)
        profile_scope = profile.scope_key
        manager = LifecycleManager(
            profile,
            client_id=arguments.client_id,
            control_directory=arguments.control_dir.expanduser().resolve(),
            state_root=arguments.state_root.expanduser().resolve(),
            source_directory=arguments.source_directory.expanduser().resolve(),
            ssh_executable=arguments.ssh_executable,
        )
        if command == "init":
            report = manager.initialize()
        elif command == "start":
            report = manager.start()
        elif command == "stop":
            report = manager.stop()
        elif command == "restart":
            report = manager.restart()
        elif command == "status":
            report = manager.status()
        elif command == "profile":
            report = manager.profile_report()
        else:  # pragma: no cover - argparse owns the command set
            raise RuntimeError("argparse accepted an unsupported lifecycle command")
    except ConfigurationError as error:
        lifecycle_error = LifecycleError(LifecycleErrorCode.INVALID_CONFIGURATION, error.safe_message)
        failure = _lifecycle_failure(
            command,
            lifecycle_error,
            profile_scope=profile_scope,
            client_id=arguments.client_id,
        )
        _print_lifecycle_failure(failure, as_json=arguments.as_json)
        return 2
    except (TypeError, ValueError, OSError):
        lifecycle_error = LifecycleError(
            LifecycleErrorCode.INVALID_CONFIGURATION,
            "Lifecycle command configuration is invalid.",
        )
        failure = _lifecycle_failure(
            command,
            lifecycle_error,
            profile_scope=profile_scope,
            client_id=arguments.client_id,
        )
        _print_lifecycle_failure(failure, as_json=arguments.as_json)
        return 2
    except LifecycleError as error:
        failure = _lifecycle_failure(
            command,
            error,
            profile_scope=profile_scope,
            client_id=arguments.client_id,
        )
        _print_lifecycle_failure(failure, as_json=arguments.as_json)
        return 2 if error.code is LifecycleErrorCode.INVALID_CONFIGURATION else 1
    _print_lifecycle_report(report, as_json=arguments.as_json)
    return 0


def _loader_failure(
    command: str,
    code: str,
    message: str,
    *,
    profile_scope: str | None,
    client_id: str,
) -> dict[str, JSONValue]:
    return {
        "schema": LOADER_INSTALL_SCHEMA,
        "ok": False,
        "command": command,
        "state": "error",
        "profile_scope": profile_scope,
        "client_id": client_id,
        "loader_version": None,
        "active_release_sha256": None,
        "previous_release_sha256": None,
        "generation": None,
        "startup_phase": None,
        "startup_process_id": None,
        "startup_gui_thread_id": None,
        "startup_error_code": None,
        "error": {"code": code, "message": message[:256]},
    }


def _print_loader_failure(failure: dict[str, JSONValue], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(failure, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        return
    print(f"ADS bridge runtime {failure['command']}: error")
    error = failure["error"]
    if isinstance(error, dict):
        print(f"error: {error['code']}: {error['message']}")


def _runtime_manager(arguments: argparse.Namespace) -> tuple[BridgeProfile, LifecycleManager]:
    configured_profile = load_profile(arguments.profile_name, config_path=arguments.config_path)
    profile = replace(
        configured_profile,
        remote_socket=loader_socket_path(configured_profile, client_id=arguments.client_id),
    )
    manager = LifecycleManager(
        profile,
        client_id=arguments.client_id,
        control_directory=arguments.control_dir.expanduser().resolve(),
        state_root=arguments.state_root.expanduser().resolve(),
        source_directory=arguments.source_directory.expanduser().resolve(),
        ssh_executable=arguments.ssh_executable,
    )
    return profile, manager


def _run_runtime(arguments: argparse.Namespace) -> int:
    command: str = arguments.runtime_command
    profile_scope: str | None = None
    request_id: str | None = None
    try:
        profile, manager = _runtime_manager(arguments)
        profile_scope = profile.scope_key
        if command in _RUNTIME_MANAGEMENT_COMMANDS:
            installer = LoaderInstaller(
                manager.runner,
                client_id=arguments.client_id,
                source_file=arguments.source_directory.expanduser().resolve() / "loader_template.py",
            )
            if command == "install":
                deployment = manager.initialize()
                digest = deployment.details.get("bundle_sha256")
                if not isinstance(digest, str):
                    raise LifecycleError(
                        LifecycleErrorCode.DEPLOYMENT_FAILED,
                        "The initialized release identity is invalid.",
                    )
                report = installer.install(
                    initial_release_sha256=digest,
                    expected_current_release_sha256=arguments.expected_current_release,
                )
            elif command == "check":
                report = installer.check()
            elif command == "disable":
                report = installer.disable()
            elif command == "uninstall":
                report = installer.uninstall()
            else:  # pragma: no cover - argparse owns the command set
                raise RuntimeError("argparse accepted an unsupported runtime management command")
            _print_loader_report(report, as_json=arguments.as_json)
            return 0

        manager.start()
        local_port = profile.local_port
        if local_port is None:
            raise LifecycleError(LifecycleErrorCode.INVALID_CONFIGURATION, "Profile local_port is required.")
        request_id = _local_request_id(arguments.request_id)
        if command == "status":
            result = ForwardedAdsClient(local_port).call("runtime.status", request_id=request_id)
        elif command in {"activate", "rollback"}:
            result = ForwardedAdsClient(local_port, timeout_seconds=35).call(
                f"runtime.{command}",
                payload={
                    "release_sha256": arguments.release_sha256,
                    "expected_current_release": arguments.expected_current_release,
                },
                request_id=request_id,
                deadline_ms=30_000,
            )
        else:  # pragma: no cover - argparse owns the command set
            raise RuntimeError("argparse accepted an unsupported runtime endpoint command")
        _print_execution_result(result)
        return 0 if result.ok else 1
    except ConfigurationError as error:
        failure = _loader_failure(
            command,
            "invalid_configuration",
            error.safe_message,
            profile_scope=profile_scope,
            client_id=arguments.client_id,
        )
        _print_loader_failure(failure, as_json=arguments.as_json)
        return 2
    except (EndpointUnavailableError, ResponseProtocolError):
        result = _read_failure(
            f"runtime.{command}",
            request_id,
            "ENDPOINT_UNAVAILABLE",
            "The verified runtime endpoint is unavailable or invalid.",
        )
        _print_execution_result(result)
        return 1
    except (TypeError, ValueError, OSError):
        failure = _loader_failure(
            command,
            "invalid_configuration",
            "Runtime command configuration is invalid.",
            profile_scope=profile_scope,
            client_id=arguments.client_id,
        )
        _print_loader_failure(failure, as_json=arguments.as_json)
        return 2
    except LoaderInstallError as error:
        failure = _loader_failure(
            command,
            error.code.value,
            error.safe_message,
            profile_scope=profile_scope,
            client_id=arguments.client_id,
        )
        _print_loader_failure(failure, as_json=arguments.as_json)
        return 1
    except LifecycleError as error:
        failure = _loader_failure(
            command,
            error.code.value,
            error.safe_message,
            profile_scope=profile_scope,
            client_id=arguments.client_id,
        )
        _print_loader_failure(failure, as_json=arguments.as_json)
        return 2 if error.code is LifecycleErrorCode.INVALID_CONFIGURATION else 1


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
    if arguments.command == "local" and arguments.local_command in _LOCAL_READ_OPERATIONS:
        return _run_local_read(arguments)
    if arguments.command == "script" and arguments.script_command == "execute":
        return _run_script_execute(arguments)
    if arguments.command in _LIFECYCLE_COMMANDS:
        return _run_lifecycle(arguments)
    if arguments.command == "runtime":
        return _run_runtime(arguments)
    raise RuntimeError("argparse accepted an unsupported command")  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["main"]
