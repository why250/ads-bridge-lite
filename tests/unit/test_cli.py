"""Unit tests for the minimal ads-bridge local status CLI."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path, PurePosixPath
from unittest import mock
from uuid import uuid4

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.cli import main  # noqa: E402
from ads_bridge.client import EndpointUnavailableError  # noqa: E402
from ads_bridge.config import (  # noqa: E402
    BridgeProfile,
    ConfigurationDiscovery,
    ConfigurationError,
    ConfigurationSource,
    ProfileSelectionSource,
)
from ads_bridge.lifecycle import (  # noqa: E402
    LIFECYCLE_SCHEMA,
    LifecycleError,
    LifecycleErrorCode,
    LifecycleReport,
    LifecycleState,
)
from ads_bridge.loader_install import (  # noqa: E402
    LOADER_INSTALL_SCHEMA,
    LoaderInstallError,
    LoaderInstallErrorCode,
    LoaderInstallReport,
    LoaderInstallState,
)
from ads_bridge.operations import RAW_DEMO_OPERATION_REGISTRY  # noqa: E402
from ads_bridge.protocol import encode_request  # noqa: E402
from ads_bridge.results import ExecutionResult, ExecutionState, ExecutionStatus  # noqa: E402
from ads_bridge.snapshots import SessionSnapshot  # noqa: E402
from ads_bridge.status import LocalStatusReport, LocalStatusState  # noqa: E402


class CliTests(unittest.TestCase):
    """Verify stable JSON, concise human output, and command usage errors."""

    @staticmethod
    def _ready_report() -> LocalStatusReport:
        request, _frame = encode_request("health")
        health = ExecutionResult.success(request, data={"state": "ready"})
        return LocalStatusReport(
            state=LocalStatusState.READY,
            socket_path="/runtime/endpoint.sock",
            health=health,
        )

    @staticmethod
    def _profile() -> BridgeProfile:
        return BridgeProfile(
            name="IC_Server",
            ssh_target="IC_Server",
            remote_user="userone",
            remote_root=PurePosixPath("/home/userone/.local/share/ads-bridge"),
            remote_socket=PurePosixPath("/home/userone/runtime/socket/endpoint.sock"),
            local_port=48766,
            config=ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE),
            selection_source=ProfileSelectionSource.EXPLICIT,
            value_sources={},
        )

    def test_local_status_json_is_one_machine_readable_object(self) -> None:
        report = self._ready_report()
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli.probe_local_status", return_value=report) as probe,
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "local",
                    "status",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--timeout",
                    "2.5",
                    "--json",
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue()), report.to_dict())
        probe.assert_called_once_with("/runtime/endpoint.sock", timeout_seconds=2.5)

    def test_local_status_human_failure_is_concise_and_nonzero(self) -> None:
        report = LocalStatusReport(
            state=LocalStatusState.ENDPOINT_UNAVAILABLE,
            socket_path="/runtime/endpoint.sock",
            error_code="ENDPOINT_UNAVAILABLE",
            error_message="ADS local endpoint is unavailable, stale, or unsafe.",
        )
        output = io.StringIO()
        with mock.patch("ads_bridge.cli.probe_local_status", return_value=report), redirect_stdout(output):
            exit_code = main(["local", "status", "--socket", "/runtime/endpoint.sock"])

        self.assertEqual(exit_code, 1)
        rendered = output.getvalue()
        self.assertIn("endpoint_unavailable", rendered)
        self.assertIn("ENDPOINT_UNAVAILABLE", rendered)

    def test_missing_explicit_socket_is_usage_error(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as caught:
            main(["local", "status", "--json"])

        self.assertEqual(caught.exception.code, 2)
        self.assertIn("--socket", stderr.getvalue())

    def test_local_session_always_emits_one_formal_json_result(self) -> None:
        request_id = str(uuid4())
        request, _frame = encode_request("session.inspect", request_id=request_id)
        snapshot = SessionSnapshot(False, None, None)
        result = ExecutionResult.success(request, data=snapshot.to_dict())
        read_client = mock.Mock()
        read_client.inspect_session.return_value = mock.Mock(result=result)
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli.AdsClient.local", return_value=mock.sentinel.caller) as local,
            mock.patch("ads_bridge.cli.AdsReadClient", return_value=read_client) as facade,
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "local",
                    "session",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--timeout",
                    "2.5",
                    "--deadline-ms",
                    "1500",
                    "--request-id",
                    request_id,
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue()), result.to_dict())
        local.assert_called_once_with("/runtime/endpoint.sock", timeout_seconds=2.5)
        facade.assert_called_once_with(mock.sentinel.caller)
        read_client.inspect_session.assert_called_once_with(deadline_ms=1500, request_id=request_id)

    def test_local_catalog_and_schematic_build_exact_typed_requests(self) -> None:
        read_client = mock.Mock()
        calls = (
            (
                [
                    "local",
                    "catalog",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--workspace-path",
                    "/workspace",
                    "--library",
                    "Lib",
                    "--name-prefix",
                    "T",
                    "--max-items",
                    "25",
                ],
                "catalog.list",
            ),
            (
                [
                    "local",
                    "schematic",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--workspace-path",
                    "/workspace",
                    "--library",
                    "Lib",
                    "--cell",
                    "Top",
                    "--view",
                    "schematic",
                    "--instance-prefix",
                    "X",
                    "--include-parameter-values",
                ],
                "schematic.inspect",
            ),
        )
        with (
            mock.patch("ads_bridge.cli.AdsClient.local", return_value=mock.sentinel.caller),
            mock.patch("ads_bridge.cli.AdsReadClient", return_value=read_client),
        ):
            for arguments, operation in calls:
                result = ExecutionResult(
                    request_id=str(uuid4()),
                    operation=operation,
                    status=ExecutionStatus.SUCCEEDED,
                    execution_state=ExecutionState.COMPLETED,
                    data={"accepted": True},
                )
                read_client.list_catalog.return_value = mock.Mock(result=result)
                read_client.inspect_schematic.return_value = mock.Mock(result=result)
                output = io.StringIO()
                with self.subTest(operation=operation), redirect_stdout(output):
                    self.assertEqual(main(arguments), 0)
                    self.assertEqual(json.loads(output.getvalue()), result.to_dict())

        catalog_scope, catalog_page = read_client.list_catalog.call_args.args
        self.assertEqual(catalog_scope.library, "Lib")
        self.assertIsNone(catalog_scope.cell)
        self.assertEqual(catalog_page.filter.name_prefix, "T")
        self.assertEqual(catalog_page.max_items, 25)
        schematic_target = read_client.inspect_schematic.call_args.args[0]
        self.assertEqual(schematic_target.lcv_name, "Lib:Top:schematic")
        self.assertEqual(read_client.inspect_schematic.call_args.kwargs["page_request"].filter.instance_prefix, "X")
        self.assertTrue(read_client.inspect_schematic.call_args.kwargs["include_parameter_values"])

    def test_local_read_transport_and_target_configuration_fail_as_stable_json(self) -> None:
        request_id = str(uuid4())
        output = io.StringIO()
        with (
            mock.patch(
                "ads_bridge.cli.AdsClient.local",
                side_effect=EndpointUnavailableError("host-specific detail"),
            ),
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "local",
                    "session",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--request-id",
                    request_id,
                ]
            )
        failure = json.loads(output.getvalue())
        self.assertEqual(exit_code, 1)
        self.assertEqual(failure["request_id"], request_id)
        self.assertEqual(failure["error"]["code"], "ENDPOINT_UNAVAILABLE")
        self.assertNotIn("host-specific", output.getvalue())

        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli.AdsClient.local", return_value=mock.sentinel.caller),
            mock.patch("ads_bridge.cli.AdsReadClient"),
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "local",
                    "schematic",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--workspace-path",
                    "/workspace",
                ]
            )
        self.assertEqual(exit_code, 2)
        self.assertEqual(json.loads(output.getvalue())["error"]["code"], "INVALID_REQUEST")

        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = main(
                [
                    "local",
                    "session",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--request-id",
                    "not-a-uuid",
                ]
            )
        invalid_identity = json.loads(output.getvalue())
        self.assertEqual(exit_code, 2)
        self.assertIsNone(invalid_identity["request_id"])
        self.assertEqual(invalid_identity["error"]["code"], "INVALID_REQUEST")

    def test_script_execute_reads_explicit_utf8_file_and_emits_formal_json(self) -> None:
        profile = self._profile()
        request_id = str(uuid4())
        request, _frame = encode_request(
            "script.execute",
            payload={"language": "python", "source": "bridge_result = 6 * 7\n"},
            request_id=request_id,
            registry=RAW_DEMO_OPERATION_REGISTRY,
        )
        result = ExecutionResult.success(request, data={"schema": "ads-bridge-script-execution/2", "result": 42})
        client = mock.Mock()
        client.execute_script.return_value = result
        output = io.StringIO()

        with tempfile.TemporaryDirectory() as directory:
            source_file = Path(directory) / "smoke.py"
            source_file.write_text("bridge_result = 6 * 7\n", encoding="utf-8", newline="")
            with (
                mock.patch("ads_bridge.cli.load_profile", return_value=profile) as load,
                mock.patch("ads_bridge.cli.ForwardedAdsClient", return_value=client) as forwarded,
                redirect_stdout(output),
            ):
                exit_code = main(
                    [
                        "script",
                        "execute",
                        "--profile",
                        "IC_Server",
                        "--language",
                        "python",
                        "--file",
                        str(source_file),
                        "--deadline-ms",
                        "2500",
                        "--request-id",
                        request_id,
                    ]
                )

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue()), result.to_dict())
        load.assert_called_once_with("IC_Server", config_path=None)
        forwarded.assert_called_once_with(48766, timeout_seconds=30.0)
        client.execute_script.assert_called_once_with(
            "python",
            "bridge_result = 6 * 7\n",
            deadline_ms=2500,
            request_id=request_id,
        )

    def test_script_execute_supports_stdin_and_stable_failures(self) -> None:
        profile = self._profile()
        output = io.StringIO()
        client = mock.Mock()
        client.execute_script.side_effect = EndpointUnavailableError("host-specific tunnel detail")
        with (
            mock.patch("ads_bridge.cli.load_profile", return_value=profile),
            mock.patch("ads_bridge.cli.ForwardedAdsClient", return_value=client),
            mock.patch("sys.stdin", io.StringIO('decl message = "hello";\n')),
            redirect_stdout(output),
        ):
            exit_code = main(["script", "execute", "--language", "ael", "--stdin"])

        failure = json.loads(output.getvalue())
        self.assertEqual(exit_code, 1)
        self.assertEqual(failure["operation"], "script.execute")
        self.assertEqual(failure["error"]["code"], "ENDPOINT_UNAVAILABLE")
        self.assertNotIn("host-specific", output.getvalue())

        oversized = io.StringIO("x" * 16_385)
        output = io.StringIO()
        with mock.patch("sys.stdin", oversized), redirect_stdout(output):
            exit_code = main(["script", "execute", "--language", "python", "--stdin"])

        self.assertEqual(exit_code, 2)
        self.assertEqual(json.loads(output.getvalue())["error"]["code"], "INVALID_REQUEST")

    def test_lifecycle_status_json_loads_exact_profile_and_explicit_paths(self) -> None:
        profile = self._profile()
        report = LifecycleReport(
            command="status",
            state=LifecycleState.ABSENT,
            profile_scope=profile.scope_key,
            client_id="client-a",
            details={"identity_status": "absent"},
        )
        manager = mock.Mock()
        manager.status.return_value = report
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli.load_profile", return_value=profile) as load,
            mock.patch("ads_bridge.cli.LifecycleManager", return_value=manager) as manager_type,
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "status",
                    "--profile",
                    "IC_Server",
                    "--config",
                    "bridge.env",
                    "--client-id",
                    "client-a",
                    "--control-dir",
                    "control",
                    "--state-root",
                    "state",
                    "--source-directory",
                    "src/ads_bridge",
                    "--ssh-executable",
                    "ssh-test",
                    "--json",
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue()), report.to_dict())
        load.assert_called_once_with("IC_Server", config_path="bridge.env")
        manager_type.assert_called_once_with(
            profile,
            client_id="client-a",
            control_directory=(Path.cwd() / "control").resolve(),
            state_root=(Path.cwd() / "state").resolve(),
            source_directory=(Path.cwd() / "src" / "ads_bridge").resolve(),
            ssh_executable="ssh-test",
        )
        manager.status.assert_called_once_with()

    def test_lifecycle_operational_error_has_stable_json_and_exit_code(self) -> None:
        profile = self._profile()
        manager = mock.Mock()
        manager.start.side_effect = LifecycleError(
            LifecycleErrorCode.ADDON_UNAVAILABLE,
            "The deployed Addon is not loaded.",
        )
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli.load_profile", return_value=profile),
            mock.patch("ads_bridge.cli.LifecycleManager", return_value=manager),
            redirect_stdout(output),
        ):
            exit_code = main(["start", "--profile", "IC_Server", "--client-id", "client-a", "--json"])

        failure = json.loads(output.getvalue())
        self.assertEqual(exit_code, 1)
        self.assertEqual(failure["schema"], LIFECYCLE_SCHEMA)
        self.assertFalse(failure["ok"])
        self.assertEqual(failure["command"], "start")
        self.assertEqual(failure["state"], "error")
        self.assertEqual(failure["profile_scope"], profile.scope_key)
        self.assertEqual(failure["error"]["code"], "addon_unavailable")

    def test_lifecycle_configuration_error_is_stable_and_does_not_construct_manager(self) -> None:
        output = io.StringIO()
        configuration_error = ConfigurationError(
            "MISSING_REQUIRED_VALUE",
            "Profile requires ADS_BRIDGE_REMOTE_ROOT_IC_Server.",
        )
        with (
            mock.patch("ads_bridge.cli.load_profile", side_effect=configuration_error),
            mock.patch("ads_bridge.cli.LifecycleManager") as manager_type,
            redirect_stdout(output),
        ):
            exit_code = main(["profile", "--profile", "IC_Server", "--json"])

        failure = json.loads(output.getvalue())
        self.assertEqual(exit_code, 2)
        self.assertEqual(failure["error"]["code"], "invalid_configuration")
        self.assertIsNone(failure["profile_scope"])
        manager_type.assert_not_called()

    def test_runtime_install_deploys_then_installs_the_exact_release(self) -> None:
        profile = self._profile()
        manager = mock.Mock()
        manager.runner = mock.Mock()
        manager.initialize.return_value = LifecycleReport(
            command="init",
            state=LifecycleState.INITIALIZED,
            profile_scope=profile.scope_key,
            client_id="client-a",
            details={"bundle_sha256": "a" * 64},
        )
        installer = mock.Mock()
        installer.install.return_value = LoaderInstallReport(
            command="install",
            state=LoaderInstallState.INSTALLED,
            profile_scope=profile.scope_key,
            client_id="client-a",
            loader_version="1",
            active_release_sha256="a" * 64,
            previous_release_sha256=None,
            generation=1,
        )
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli._runtime_manager", return_value=(profile, manager)),
            mock.patch("ads_bridge.cli.LoaderInstaller", return_value=installer) as installer_type,
            redirect_stdout(output),
        ):
            exit_code = main(["runtime", "install", "--client-id", "client-a", "--json"])

        value = json.loads(output.getvalue())
        self.assertEqual(exit_code, 0)
        self.assertEqual(value["schema"], LOADER_INSTALL_SCHEMA)
        self.assertEqual(value["active_release_sha256"], "a" * 64)
        installer.install.assert_called_once_with(
            initial_release_sha256="a" * 64,
            expected_current_release_sha256=None,
        )
        installer_type.assert_called_once()

    def test_runtime_install_passes_explicit_upgrade_cas(self) -> None:
        profile = self._profile()
        manager = mock.Mock()
        manager.runner = mock.Mock()
        manager.initialize.return_value = LifecycleReport(
            command="init",
            state=LifecycleState.INITIALIZED,
            profile_scope=profile.scope_key,
            client_id="client-a",
            details={"bundle_sha256": "b" * 64},
        )
        installer = mock.Mock()
        installer.install.return_value = LoaderInstallReport(
            command="install",
            state=LoaderInstallState.UPGRADED,
            profile_scope=profile.scope_key,
            client_id="client-a",
            loader_version="1",
            active_release_sha256="b" * 64,
            previous_release_sha256=None,
            generation=2,
        )
        with (
            mock.patch("ads_bridge.cli._runtime_manager", return_value=(profile, manager)),
            mock.patch("ads_bridge.cli.LoaderInstaller", return_value=installer),
            redirect_stdout(io.StringIO()),
        ):
            exit_code = main(
                [
                    "runtime",
                    "install",
                    "--client-id",
                    "client-a",
                    "--expected-current-release",
                    "a" * 64,
                    "--json",
                ]
            )

        self.assertEqual(exit_code, 0)
        installer.install.assert_called_once_with(
            initial_release_sha256="b" * 64,
            expected_current_release_sha256="a" * 64,
        )

    def test_runtime_activate_uses_only_digest_cas_and_canonical_request_id(self) -> None:
        profile = self._profile()
        manager = mock.Mock()
        client = mock.Mock()
        request_id = str(uuid4())
        request, _frame = encode_request(
            "runtime.activate",
            payload={"release_sha256": "b" * 64, "expected_current_release": "a" * 64},
            request_id=request_id,
        )
        client.call.return_value = ExecutionResult.success(request, data={"changed": True})
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli._runtime_manager", return_value=(profile, manager)),
            mock.patch("ads_bridge.cli.ForwardedAdsClient", return_value=client) as client_type,
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "runtime",
                    "activate",
                    "--client-id",
                    "client-a",
                    "--release-sha256",
                    "b" * 64,
                    "--expected-current-release",
                    "a" * 64,
                    "--request-id",
                    request_id,
                    "--json",
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertTrue(json.loads(output.getvalue())["ok"])
        manager.start.assert_called_once_with()
        client_type.assert_called_once_with(48766, timeout_seconds=35)
        client.call.assert_called_once_with(
            "runtime.activate",
            payload={"release_sha256": "b" * 64, "expected_current_release": "a" * 64},
            request_id=request_id,
            deadline_ms=30_000,
        )

    def test_runtime_management_failure_has_stable_loader_schema(self) -> None:
        profile = self._profile()
        manager = mock.Mock()
        manager.runner = mock.Mock()
        installer = mock.Mock()
        installer.check.side_effect = LoaderInstallError(
            LoaderInstallErrorCode.CONTENT_MISMATCH,
            "Managed loader content differs.",
        )
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli._runtime_manager", return_value=(profile, manager)),
            mock.patch("ads_bridge.cli.LoaderInstaller", return_value=installer),
            redirect_stdout(output),
        ):
            exit_code = main(["runtime", "check", "--client-id", "client-a", "--json"])

        failure = json.loads(output.getvalue())
        self.assertEqual(exit_code, 1)
        self.assertEqual(failure["schema"], LOADER_INSTALL_SCHEMA)
        self.assertEqual(failure["command"], "check")
        self.assertEqual(failure["error"]["code"], "content_mismatch")
        self.assertEqual(failure["error"]["message"], "Managed loader content differs.")

    def test_runtime_disable_uses_only_the_external_installer(self) -> None:
        profile = self._profile()
        manager = mock.Mock()
        manager.runner = mock.Mock()
        installer = mock.Mock()
        installer.disable.return_value = LoaderInstallReport(
            command="disable",
            state=LoaderInstallState.DISABLED,
            profile_scope=profile.scope_key,
            client_id="client-a",
            loader_version="1",
            active_release_sha256="a" * 64,
            previous_release_sha256=None,
            generation=2,
        )
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli._runtime_manager", return_value=(profile, manager)),
            mock.patch("ads_bridge.cli.LoaderInstaller", return_value=installer),
            redirect_stdout(output),
        ):
            exit_code = main(["runtime", "disable", "--client-id", "client-a", "--json"])

        value = json.loads(output.getvalue())
        self.assertEqual(exit_code, 0)
        self.assertEqual(value["command"], "disable")
        self.assertEqual(value["state"], "disabled")
        installer.disable.assert_called_once_with()
        installer.install.assert_not_called()
        manager.initialize.assert_not_called()

    def test_runtime_endpoint_failure_preserves_explicit_request_identity(self) -> None:
        profile = self._profile()
        manager = mock.Mock()
        client = mock.Mock()
        client.call.side_effect = EndpointUnavailableError("sensitive endpoint detail")
        request_id = str(uuid4())
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli._runtime_manager", return_value=(profile, manager)),
            mock.patch("ads_bridge.cli.ForwardedAdsClient", return_value=client),
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "runtime",
                    "status",
                    "--client-id",
                    "client-a",
                    "--request-id",
                    request_id,
                    "--json",
                ]
            )

        failure = ExecutionResult.from_dict(json.loads(output.getvalue()))
        self.assertEqual(exit_code, 1)
        self.assertEqual(failure.request_id, request_id)
        self.assertEqual(failure.operation, "runtime.status")
        error = failure.error
        self.assertIsNotNone(error)
        if error is None:  # pragma: no cover - unittest narrowing
            raise AssertionError("runtime endpoint failure did not include an error")
        self.assertEqual(error.code, "ENDPOINT_UNAVAILABLE")
        manager.start.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
