"""Unit tests for M2 lifecycle orchestration and cleanup ownership."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.config import (  # noqa: E402
    BridgeProfile,
    ConfigurationDiscovery,
    ConfigurationSource,
    ProfileSelectionSource,
)
from ads_bridge.deployment import DeploymentResult, DeploymentState  # noqa: E402
from ads_bridge.forwarding import ForwardingError, ForwardingErrorCode  # noqa: E402
from ads_bridge.lifecycle import (  # noqa: E402
    LIFECYCLE_SCHEMA,
    LifecycleError,
    LifecycleErrorCode,
    LifecycleManager,
    LifecycleReport,
    LifecycleState,
)
from ads_bridge.reports import HealthReport, HealthState  # noqa: E402
from ads_bridge.ssh import (  # noqa: E402
    SSHCommandResult,
    SSHRunner,
    SSHTransportError,
    SSHTransportErrorCode,
)
from ads_bridge.state import (  # noqa: E402
    BridgeRuntimeState,
    RemoteProcessIdentity,
    RuntimeStateInspection,
    RuntimeStateStatus,
    StateError,
    StateErrorCode,
)


class _FakeForwarding:
    def __init__(self, *, stop_error: bool = False) -> None:
        self.active = False
        self.stop_error = stop_error
        self.start_calls = 0
        self.stop_calls = 0
        self.cancel_calls = 0

    def start(self) -> _FakeForwarding:
        self.start_calls += 1
        self.active = True
        return self

    def stop(self) -> None:
        self.stop_calls += 1
        if self.stop_error:
            raise ForwardingError(ForwardingErrorCode.FORWARD_CANCEL_FAILED, "safe fake failure")
        self.active = False

    def cancel_registered(self) -> None:
        self.cancel_calls += 1


class LifecycleManagerTests(unittest.TestCase):
    """Verify safe lifecycle transitions, reports, and exact cleanup decisions."""

    @staticmethod
    def _profile(*, config_path: Path | None = None) -> BridgeProfile:
        source = ConfigurationSource.NONE if config_path is None else ConfigurationSource.EXPLICIT
        return BridgeProfile(
            name="IC_Server",
            ssh_target="IC_Server",
            remote_user="userone",
            remote_root=PurePosixPath("/home/userone/.local/share/ads-bridge"),
            remote_socket=PurePosixPath("/home/userone/runtime/socket/endpoint.sock"),
            local_port=48766,
            remote_token_file=PurePosixPath("/home/userone/private/token"),
            config=ConfigurationDiscovery(path=config_path, source=source),
            selection_source=ProfileSelectionSource.EXPLICIT,
            value_sources={},
        )

    @staticmethod
    def _health(
        *,
        instance_id: str = "11111111-2222-4333-8444-555555555555",
        runtime_release_sha256: str | None = None,
        runtime_client_id: str = "client-a",
    ) -> HealthReport:
        runtime_profile_scope = LifecycleManagerTests._profile().scope_key
        return HealthReport(
            state=HealthState.READY,
            server_instance_id=instance_id,
            started_at="2026-08-09T03:00:00+00:00",
            process_id=4242,
            user_id=1000,
            username="userone",
            is_pde_app=True,
            ads_version="2025",
            pde_version=None,
            workspace_name=None,
            workspace_path=None,
            dispatcher_available=True,
            dispatcher_backend="qt",
            runtime_loader_version=None if runtime_release_sha256 is None else "1",
            runtime_release_sha256=runtime_release_sha256,
            runtime_profile_scope=None if runtime_release_sha256 is None else runtime_profile_scope,
            runtime_client_id=None if runtime_release_sha256 is None else runtime_client_id,
            runtime_generation=None if runtime_release_sha256 is None else 1,
        )

    @staticmethod
    def _success() -> SSHCommandResult:
        return SSHCommandResult(returncode=0, stdout=b"", stderr=b"", duration_seconds=0)

    @classmethod
    def _deployment(cls, profile: BridgeProfile, *, client_id: str = "client-a") -> DeploymentResult:
        digest = "a" * 64
        release = (
            profile.remote_root
            / "profiles"
            / profile.scope_key
            / "clients"
            / client_id
            / "releases"
            / f"sha256-{digest[:24]}"
        )
        return DeploymentResult(
            state=DeploymentState.CREATED,
            release_root=release,
            bundle_sha256=digest,
            file_count=20,
            duration_seconds=0.1,
        )

    @classmethod
    def _state(cls, manager: LifecycleManager) -> BridgeRuntimeState:
        deployment = cls._deployment(manager.profile)
        return BridgeRuntimeState(
            profile_scope=manager.profile.scope_key,
            client_id="client-a",
            control_path=manager.runner.control_path,
            master_process_id=12345,
            local_port=48766,
            remote_port=None,
            remote_socket=manager.profile.remote_socket,
            remote_process=RemoteProcessIdentity(4242, 1000, 999),
            server_instance_id="11111111-2222-4333-8444-555555555555",
            server_started_at="2026-08-09T03:00:00+00:00",
            release_root=deployment.release_root,
            bundle_sha256=deployment.bundle_sha256,
        )

    @staticmethod
    def _manager(temporary: str, profile: BridgeProfile | None = None) -> LifecycleManager:
        root = Path(temporary) / "local"
        with mock.patch("ads_bridge.ssh._MAX_CONTROL_PATH_BYTES", 1_024):
            return LifecycleManager(
                LifecycleManagerTests._profile() if profile is None else profile,
                client_id="client-a",
                control_directory=root / "control",
                state_root=root / "state",
                source_directory=SOURCE_ROOT / "ads_bridge",
                ssh_executable="ssh-test",
            )

    def test_construction_is_side_effect_free_and_profile_report_omits_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            secret_config = Path(temporary) / "do-not-report-config.env"
            with mock.patch("ads_bridge.lifecycle.SSHRunner.from_profile", wraps=SSHRunner.from_profile) as factory:
                manager = self._manager(temporary, self._profile(config_path=secret_config))
            local_root = Path(temporary) / "local"

            self.assertFalse(local_root.exists())
            report = manager.profile_report()

        rendered = json.dumps(report.to_dict(), sort_keys=True)
        self.assertEqual(report.to_dict()["schema"], LIFECYCLE_SCHEMA)
        self.assertEqual(report.state, LifecycleState.PROFILE)
        self.assertNotIn("private/token", rendered)
        self.assertNotIn("do-not-report-config", rendered)
        self.assertIsNone(factory.call_args.kwargs["control_persist_seconds"])

    def test_initialize_deploys_and_closes_only_a_confidently_new_master(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            deployment = self._deployment(manager.profile)
            with (
                mock.patch.object(manager.runner, "master_process_id", side_effect=[None, 12345]),
                mock.patch.object(manager.runner, "ensure_master", return_value=self._success()) as ensure,
                mock.patch.object(manager.runner, "close_master", return_value=True) as close,
                mock.patch.object(manager, "_deploy", return_value=deployment),
            ):
                report = manager.initialize()

            self.assertTrue((Path(temporary) / "local" / "control").is_dir())
            self.assertTrue((Path(temporary) / "local" / "state").is_dir())
            self.assertEqual(report.state, LifecycleState.INITIALIZED)
            self.assertEqual(report.details["deployment_state"], "created")
            ensure.assert_called_once_with()
            close.assert_called_once_with()

            manager = self._manager(temporary)
            with (
                mock.patch.object(manager.runner, "master_process_id", return_value=12345),
                mock.patch.object(manager.runner, "ensure_master", return_value=self._success()),
                mock.patch.object(manager.runner, "close_master", return_value=True) as close_existing,
                mock.patch.object(manager, "_deploy", return_value=deployment),
            ):
                manager.initialize()
            close_existing.assert_not_called()

    def test_owned_master_close_waits_for_the_exact_control_path_to_disappear(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            with (
                mock.patch.object(manager.runner, "master_process_id", return_value=12345),
                mock.patch.object(manager.runner, "close_master", return_value=True) as close,
                mock.patch("ads_bridge.lifecycle.os.path.lexists", side_effect=[True, False]),
                mock.patch("ads_bridge.lifecycle.time.sleep") as sleep,
            ):
                self.assertTrue(manager._close_owned_master())

        close.assert_called_once_with()
        sleep.assert_called_once()

    def test_start_handles_absent_current_and_stale_state_without_unknown_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            state = self._state(manager)
            health = self._health()
            deployment = self._deployment(manager.profile)
            inspector = mock.Mock()
            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.ABSENT, None)
            inspector.capture_and_save.return_value = state
            forwarding = _FakeForwarding()
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile", return_value=forwarding),
                mock.patch.object(manager.runner, "master_process_id", return_value=None),
                mock.patch.object(manager.runner, "ensure_master", return_value=self._success()),
                mock.patch.object(manager, "_deploy", return_value=deployment),
                mock.patch.object(manager, "_read_health", return_value=health),
            ):
                started = manager.start()

            self.assertEqual(started.state, LifecycleState.STARTED)
            self.assertEqual(forwarding.start_calls, 1)
            inspector.capture_and_save.assert_called_once_with(
                health,
                release_root=deployment.release_root,
                bundle_sha256=deployment.bundle_sha256,
            )

            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.CURRENT, state)
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch.object(manager, "_read_health", return_value=health),
                mock.patch.object(manager, "_deploy") as deploy,
            ):
                current = manager.start()
            self.assertEqual(current.state, LifecycleState.ALREADY_STARTED)
            deploy.assert_not_called()

            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.STALE_LOCAL_PORT, state)
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                self.assertRaises(LifecycleError) as stale,
            ):
                manager.start()
            self.assertIs(stale.exception.code, LifecycleErrorCode.STALE_STATE)

    def test_failed_start_cleans_owned_resources_but_never_closes_an_unknown_master(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            inspector = mock.Mock()
            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.ABSENT, None)
            forwarding = _FakeForwarding(stop_error=True)
            unavailable = LifecycleError(LifecycleErrorCode.ADDON_UNAVAILABLE, "Addon unavailable")
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile", return_value=forwarding),
                mock.patch.object(manager.runner, "master_process_id", side_effect=[None, 12345]),
                mock.patch.object(manager.runner, "ensure_master", return_value=self._success()),
                mock.patch.object(manager.runner, "close_master", return_value=True) as close,
                mock.patch.object(manager, "_deploy", return_value=self._deployment(manager.profile)),
                mock.patch.object(manager, "_read_health", side_effect=unavailable),
                self.assertRaises(LifecycleError) as caught,
            ):
                manager.start()

            self.assertIs(caught.exception.code, LifecycleErrorCode.ADDON_UNAVAILABLE)
            self.assertEqual(forwarding.stop_calls, 1)
            close.assert_called_once_with()

            manager = self._manager(temporary)
            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.ABSENT, None)
            forwarding = _FakeForwarding(stop_error=True)
            unknown = SSHTransportError(SSHTransportErrorCode.CONTROL_MASTER_FAILED, "unknown existing master")
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile", return_value=forwarding),
                mock.patch.object(manager.runner, "master_process_id", side_effect=unknown),
                mock.patch.object(manager.runner, "ensure_master", return_value=self._success()),
                mock.patch.object(manager.runner, "close_master", return_value=True) as close_unknown,
                mock.patch.object(manager, "_deploy", return_value=self._deployment(manager.profile)),
                mock.patch.object(manager, "_read_health", side_effect=unavailable),
                self.assertRaises(LifecycleError) as cleanup,
            ):
                manager.start()

            self.assertIs(cleanup.exception.code, LifecycleErrorCode.CLEANUP_FAILED)
            close_unknown.assert_not_called()

    def test_status_requires_current_identity_and_matching_live_health(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            state = self._state(manager)
            inspector = mock.Mock()
            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.CURRENT, state)
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch.object(manager, "_read_health", return_value=self._health()),
            ):
                report = manager.status()
            self.assertEqual(report.state, LifecycleState.CURRENT)

            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch.object(
                    manager,
                    "_read_health",
                    return_value=self._health(instance_id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"),
                ),
                self.assertRaises(LifecycleError) as mismatch,
            ):
                manager.status()
            self.assertIs(mismatch.exception.code, LifecycleErrorCode.STALE_STATE)

    def test_loader_activation_changes_release_without_staling_transport_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            state = self._state(manager)
            active_digest = "b" * 64
            health = self._health(runtime_release_sha256=active_digest)
            inspector = mock.Mock()
            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.CURRENT, state)

            for command in ("start", "status"):
                with (
                    self.subTest(command=command),
                    mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                    mock.patch.object(manager, "_read_health", return_value=health),
                    mock.patch.object(manager, "_deploy") as deploy,
                ):
                    report = getattr(manager, command)()

                self.assertEqual(report.details["active_release_sha256"], active_digest)
                self.assertEqual(
                    report.details["release_root"],
                    str(
                        manager.profile.remote_root
                        / "profiles"
                        / manager.profile.scope_key
                        / "clients"
                        / "client-a"
                        / "releases"
                        / f"sha256-{active_digest[:24]}"
                    ),
                )
                deploy.assert_not_called()

            mismatched = self._health(runtime_release_sha256=active_digest, runtime_client_id="another-client")
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch.object(manager, "_read_health", return_value=mismatched),
                self.assertRaises(LifecycleError) as caught,
            ):
                manager.status()
            self.assertIs(caught.exception.code, LifecycleErrorCode.STALE_STATE)

    def test_stop_only_mutates_a_fully_current_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            state = self._state(manager)
            inspector = mock.Mock()
            forwarding = _FakeForwarding()

            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.ABSENT, None)
            with mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector):
                absent = manager.stop()
            self.assertEqual(absent.state, LifecycleState.ALREADY_STOPPED)

            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.STALE_MASTER_PID, state)
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile") as forwarding_factory,
                self.assertRaises(LifecycleError) as stale,
            ):
                manager.stop()
            self.assertIs(stale.exception.code, LifecycleErrorCode.STALE_STATE)
            forwarding_factory.assert_not_called()

            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.CURRENT, state)
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile", return_value=forwarding),
                mock.patch.object(manager, "_close_owned_master", return_value=True) as close,
                mock.patch.object(manager.store, "clear", return_value=True) as clear,
            ):
                stopped = manager.stop()
            self.assertEqual(stopped.state, LifecycleState.STOPPED)
            self.assertEqual(forwarding.cancel_calls, 1)
            close.assert_called_once_with()
            clear.assert_called_once_with()

    def test_restart_preserves_the_previous_stop_state_in_the_success_report(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            stopped = LifecycleReport(
                command="stop",
                state=LifecycleState.ALREADY_STOPPED,
                profile_scope=manager.profile.scope_key,
                client_id="client-a",
                details={},
            )
            started = LifecycleReport(
                command="start",
                state=LifecycleState.STARTED,
                profile_scope=manager.profile.scope_key,
                client_id="client-a",
                details={"health_state": "ready"},
            )
            with (
                mock.patch.object(manager, "stop", return_value=stopped) as stop,
                mock.patch.object(manager, "start", return_value=started) as start,
            ):
                restarted = manager.restart()

        self.assertEqual(restarted.state, LifecycleState.RESTARTED)
        self.assertEqual(restarted.details["previous_state"], "already_stopped")
        stop.assert_called_once_with()
        start.assert_called_once_with()

    def test_state_inspection_errors_are_mapped_without_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            inspector = mock.Mock()
            inspector.inspect.side_effect = StateError(StateErrorCode.STATE_IO_FAILED, "sensitive state path")
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                self.assertRaises(LifecycleError) as caught,
            ):
                manager.start()

        self.assertIs(caught.exception.code, LifecycleErrorCode.STATE_FAILED)
        self.assertNotIn("sensitive", str(caught.exception))

    def test_every_stale_identity_fails_closed_for_all_lifecycle_commands(self) -> None:
        stale_statuses = (
            RuntimeStateStatus.STALE_CONTROL_MASTER,
            RuntimeStateStatus.STALE_MASTER_PID,
            RuntimeStateStatus.STALE_LOCAL_PORT,
            RuntimeStateStatus.STALE_REMOTE_PROCESS,
            RuntimeStateStatus.REMOTE_UNAVAILABLE,
        )
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            state = self._state(manager)
            for status in stale_statuses:
                for command in ("start", "status", "stop", "restart"):
                    with self.subTest(status=status.value, command=command):
                        inspector = mock.Mock()
                        inspector.inspect.return_value = RuntimeStateInspection(status, state)
                        with (
                            mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                            mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile") as forwarding_factory,
                            mock.patch.object(manager.runner, "ensure_master") as ensure_master,
                            mock.patch.object(manager, "_deploy") as deploy,
                            mock.patch.object(manager, "_read_health") as read_health,
                            mock.patch.object(manager, "_close_owned_master") as close_master,
                            mock.patch.object(manager.store, "clear") as clear,
                            self.assertRaises(LifecycleError) as caught,
                        ):
                            getattr(manager, command)()

                        self.assertIs(caught.exception.code, LifecycleErrorCode.STALE_STATE)
                        forwarding_factory.assert_not_called()
                        ensure_master.assert_not_called()
                        deploy.assert_not_called()
                        read_health.assert_not_called()
                        close_master.assert_not_called()
                        clear.assert_not_called()

    def test_current_identity_with_unavailable_addon_preserves_transport_and_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            state = self._state(manager)
            unavailable = LifecycleError(LifecycleErrorCode.ADDON_UNAVAILABLE, "Addon unavailable")
            for command in ("start", "status"):
                with self.subTest(command=command):
                    inspector = mock.Mock()
                    inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.CURRENT, state)
                    with (
                        mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                        mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile") as forwarding_factory,
                        mock.patch.object(manager, "_read_health", side_effect=unavailable),
                        mock.patch.object(manager, "_deploy") as deploy,
                        mock.patch.object(manager, "_close_owned_master") as close_master,
                        mock.patch.object(manager.store, "clear") as clear,
                        self.assertRaises(LifecycleError) as caught,
                    ):
                        getattr(manager, command)()

                    self.assertIs(caught.exception.code, LifecycleErrorCode.ADDON_UNAVAILABLE)
                    forwarding_factory.assert_not_called()
                    deploy.assert_not_called()
                    close_master.assert_not_called()
                    clear.assert_not_called()

    def test_failed_start_on_reused_master_cancels_only_the_new_forward(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            manager = self._manager(temporary)
            inspector = mock.Mock()
            inspector.inspect.return_value = RuntimeStateInspection(RuntimeStateStatus.ABSENT, None)
            forwarding = _FakeForwarding()
            unavailable = LifecycleError(LifecycleErrorCode.ADDON_UNAVAILABLE, "Addon unavailable")
            with (
                mock.patch("ads_bridge.lifecycle.RuntimeStateInspector", return_value=inspector),
                mock.patch("ads_bridge.lifecycle.LocalPortForward.from_profile", return_value=forwarding),
                mock.patch.object(manager.runner, "master_process_id", return_value=12345),
                mock.patch.object(manager.runner, "ensure_master", return_value=self._success()),
                mock.patch.object(manager.runner, "close_master", return_value=True) as close_master,
                mock.patch.object(manager, "_deploy", return_value=self._deployment(manager.profile)),
                mock.patch.object(manager, "_read_health", side_effect=unavailable),
                self.assertRaises(LifecycleError) as caught,
            ):
                manager.start()

        self.assertIs(caught.exception.code, LifecycleErrorCode.ADDON_UNAVAILABLE)
        self.assertEqual(forwarding.start_calls, 1)
        self.assertEqual(forwarding.stop_calls, 1)
        close_master.assert_not_called()


if __name__ == "__main__":
    unittest.main()
