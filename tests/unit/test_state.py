"""Unit tests for private runtime state and stale identity inspection."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path, PurePosixPath
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.config import (  # noqa: E402
    BridgeProfile,
    ConfigurationDiscovery,
    ConfigurationSource,
    ProfileSelectionSource,
)
from ads_bridge.reports import HealthReport, HealthState  # noqa: E402
from ads_bridge.ssh import (  # noqa: E402
    SSHCommandResult,
    SSHRunner,
    SSHTransportError,
    SSHTransportErrorCode,
)
from ads_bridge.state import (  # noqa: E402
    MAX_STATE_BYTES,
    STATE_SCHEMA,
    BridgeRuntimeState,
    RemoteProcessIdentity,
    RuntimeStateInspector,
    RuntimeStateStatus,
    StateError,
    StateErrorCode,
    StateStore,
    _decode_proc_start_time,
)


class _FakeStateRunner(SSHRunner):
    def __init__(self, profile: BridgeProfile, *, control_path: Path) -> None:
        self._fake_profile = profile
        self._fake_control_path = control_path
        self.master_pid: int | None = 12345
        self.remote_uid = 1000
        self.remote_start_ticks = 987654
        self.remote_missing = False
        self.master_transport_error = False
        self.remote_transport_error = False
        self.calls: list[tuple[str, ...]] = []

    @property
    def profile(self) -> BridgeProfile:
        return self._fake_profile

    @property
    def control_path(self) -> Path:
        return self._fake_control_path

    def master_process_id(self, *, timeout_seconds: float = 30.0) -> int | None:
        if self.master_transport_error:
            raise SSHTransportError(SSHTransportErrorCode.CONTROL_MASTER_FAILED, "sensitive master failure")
        return self.master_pid

    def run(
        self,
        remote_argv: Sequence[str],
        *,
        input_bytes: bytes | None = None,
        timeout_seconds: float = 30.0,
    ) -> SSHCommandResult:
        if input_bytes is not None:
            raise AssertionError("state inspection never sends input")
        argv = tuple(remote_argv)
        self.calls.append(argv)
        if self.remote_transport_error:
            raise SSHTransportError(SSHTransportErrorCode.SPAWN_FAILED, "sensitive remote failure")
        if argv == ("id", "-u"):
            return self._result(stdout=f"{self.remote_uid}\n".encode("ascii"))
        if argv[:4] == ("stat", "-c", "%u", "--"):
            if self.remote_missing:
                return self._result(returncode=1)
            return self._result(stdout=f"{self.remote_uid}\n".encode("ascii"))
        if argv[:2] == ("cat", "--"):
            if self.remote_missing:
                return self._result(returncode=1)
            process_id = int(argv[-1].split("/")[2])
            fields = ["S", *("0" for _index in range(18)), str(self.remote_start_ticks)]
            return self._result(stdout=f"{process_id} (ads python) {' '.join(fields)}\n".encode("ascii"))
        return self._result(returncode=127)

    @staticmethod
    def _result(*, returncode: int = 0, stdout: bytes = b"") -> SSHCommandResult:
        return SSHCommandResult(returncode=returncode, stdout=stdout, stderr=b"", duration_seconds=0)


class RuntimeStateTests(unittest.TestCase):
    """Verify atomic persistence, isolation, strict decoding, and stale statuses."""

    @staticmethod
    def _profile(*, name: str = "IC_Server") -> BridgeProfile:
        return BridgeProfile(
            name=name,
            ssh_target="IC_Server",
            remote_user="userone",
            remote_root=PurePosixPath("/home/userone/.local/share/ads-bridge"),
            remote_socket=PurePosixPath("/home/userone/runtime/socket/endpoint.sock"),
            local_port=48766,
            remote_port=48765,
            config=ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE),
            selection_source=ProfileSelectionSource.EXPLICIT,
            value_sources={},
        )

    @staticmethod
    def _health(*, user_id: int = 1000, process_id: int = 4242) -> HealthReport:
        return HealthReport(
            state=HealthState.READY,
            server_instance_id="11111111-2222-4333-8444-555555555555",
            started_at="2026-08-09T03:00:00+00:00",
            process_id=process_id,
            user_id=user_id,
            username="userone",
            is_pde_app=True,
            ads_version="2025",
            pde_version=None,
            workspace_name=None,
            workspace_path=None,
            dispatcher_available=True,
            dispatcher_backend="qt",
        )

    @staticmethod
    def _bundle_digest() -> str:
        return "a" * 64

    @classmethod
    def _release_root(cls, profile: BridgeProfile, *, client_id: str = "codex-20260809") -> PurePosixPath:
        return (
            profile.remote_root
            / "profiles"
            / profile.scope_key
            / "clients"
            / client_id
            / "releases"
            / f"sha256-{cls._bundle_digest()[:24]}"
        )

    @classmethod
    def _state(cls, profile: BridgeProfile, control_path: Path, *, master_pid: int = 12345) -> BridgeRuntimeState:
        return BridgeRuntimeState(
            profile_scope=profile.scope_key,
            client_id="codex-20260809",
            control_path=control_path,
            master_process_id=master_pid,
            local_port=48766,
            remote_port=None,
            remote_socket=profile.remote_socket,
            remote_process=RemoteProcessIdentity(process_id=4242, user_id=1000, start_time_ticks=987654),
            server_instance_id="11111111-2222-4333-8444-555555555555",
            server_started_at="2026-08-09T03:00:00+00:00",
            release_root=cls._release_root(profile),
            bundle_sha256=cls._bundle_digest(),
        )

    def test_layout_is_profile_client_isolated_and_construction_has_no_side_effects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "state"
            upper = StateStore(self._profile(name="Lab"), client_id="client-a", state_root=root)
            lower = StateStore(self._profile(name="lab"), client_id="client-a", state_root=root)
            other_client = StateStore(self._profile(name="Lab"), client_id="client-b", state_root=root)

            self.assertFalse(root.exists())
            self.assertNotEqual(upper.layout.profile_root, lower.layout.profile_root)
            self.assertNotEqual(upper.layout.client_root, other_client.layout.client_root)
            self.assertEqual(upper.layout.state_file.name, "state.json")

        for client_id in ("", "UPPER", "slash/value", "x" * 65):
            with self.subTest(client_id=client_id), self.assertRaises(ValueError):
                StateStore(self._profile(), client_id=client_id, state_root=Path(temporary) / "state")

    def test_state_round_trip_is_canonical_atomic_and_explicitly_clearable(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "state"
            store = StateStore(profile, client_id="codex-20260809", state_root=root)
            state = self._state(profile, Path(temporary) / "control" / "master")

            self.assertIsNone(store.load())
            store.save(state)
            first_bytes = store.layout.state_file.read_bytes()
            self.assertEqual(store.load(), state)
            self.assertEqual(json.loads(first_bytes)["schema"], STATE_SCHEMA)
            self.assertTrue(first_bytes.endswith(b"\n"))
            self.assertEqual(list(store.layout.client_root.glob(".state-*.tmp")), [])

            replacement = replace(state, master_process_id=54321)
            store.save(replacement)
            self.assertEqual(store.load(), replacement)
            self.assertTrue(store.clear())
            self.assertFalse(store.clear())
            self.assertIsNone(store.load())

    def test_failed_atomic_replace_preserves_old_state_and_cleans_owned_temp(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            store = StateStore(profile, client_id="codex-20260809", state_root=Path(temporary) / "state")
            original = self._state(profile, Path(temporary) / "control" / "master")
            store.save(original)
            with (
                patch("ads_bridge.state.os.replace", side_effect=OSError("sensitive path")),
                self.assertRaises(StateError) as caught,
            ):
                store.save(replace(original, master_process_id=54321))

            self.assertIs(caught.exception.code, StateErrorCode.STATE_IO_FAILED)
            self.assertNotIn("sensitive", str(caught.exception))
            self.assertEqual(store.load(), original)
            self.assertEqual(list(store.layout.client_root.glob(".state-*.tmp")), [])

    def test_invalid_oversize_duplicate_and_unsafe_state_fail_closed(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            store = StateStore(profile, client_id="codex-20260809", state_root=Path(temporary) / "state")
            state = self._state(profile, Path(temporary) / "control" / "master")
            store.save(state)

            invalid_values = (
                b'{"schema":"ads-bridge-state/1","schema":"ads-bridge-state/1"}\n',
                b'{"schema":"ads-bridge-state/1","unknown":true}\n',
                b"x" * (MAX_STATE_BYTES + 1),
            )
            for content in invalid_values:
                with self.subTest(size=len(content)):
                    store.layout.state_file.write_bytes(content)
                    with self.assertRaises(StateError) as caught:
                        store.load()
                    self.assertIs(caught.exception.code, StateErrorCode.INVALID_STATE)

            store.layout.state_file.unlink()
            store.layout.state_file.mkdir()
            with self.assertRaises(StateError) as unsafe:
                store.load()
            self.assertIs(unsafe.exception.code, StateErrorCode.UNSAFE_STATE_PATH)

    def test_capture_cross_checks_health_and_inspection_reports_current(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            store = StateStore(profile, client_id="codex-20260809", state_root=Path(temporary) / "state")
            runner = _FakeStateRunner(profile, control_path=Path(temporary) / "control" / "master")
            inspector = RuntimeStateInspector(store, runner)
            with patch("ads_bridge.state._local_port_reachable", return_value=True):
                state = inspector.capture_and_save(
                    self._health(),
                    release_root=self._release_root(profile),
                    bundle_sha256=self._bundle_digest(),
                )
                inspection = inspector.inspect()

        self.assertEqual(state.remote_process, RemoteProcessIdentity(4242, 1000, 987654))
        self.assertIs(inspection.status, RuntimeStateStatus.CURRENT)
        self.assertEqual(inspection.state, state)
        self.assertEqual(
            runner.calls[:3], [("id", "-u"), ("stat", "-c", "%u", "--", "/proc/4242"), ("cat", "--", "/proc/4242/stat")]
        )

    def test_inspection_distinguishes_each_stale_identity_without_cleanup(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            store = StateStore(profile, client_id="codex-20260809", state_root=Path(temporary) / "state")
            runner = _FakeStateRunner(profile, control_path=Path(temporary) / "control" / "master")
            inspector = RuntimeStateInspector(store, runner)
            self.assertIs(inspector.inspect().status, RuntimeStateStatus.ABSENT)
            store.save(self._state(profile, runner.control_path))

            runner.master_pid = None
            self.assertIs(inspector.inspect().status, RuntimeStateStatus.STALE_CONTROL_MASTER)
            runner.master_pid = 54321
            self.assertIs(inspector.inspect().status, RuntimeStateStatus.STALE_MASTER_PID)
            runner.master_pid = 12345
            with patch("ads_bridge.state._local_port_reachable", return_value=False):
                self.assertIs(inspector.inspect().status, RuntimeStateStatus.STALE_LOCAL_PORT)
            with patch("ads_bridge.state._local_port_reachable", return_value=True):
                runner.remote_missing = True
                self.assertIs(inspector.inspect().status, RuntimeStateStatus.STALE_REMOTE_PROCESS)
                runner.remote_missing = False
                runner.remote_start_ticks += 1
                self.assertIs(inspector.inspect().status, RuntimeStateStatus.STALE_REMOTE_PROCESS)
                runner.remote_transport_error = True
                self.assertIs(inspector.inspect().status, RuntimeStateStatus.REMOTE_UNAVAILABLE)

            self.assertTrue(store.layout.state_file.exists())

    def test_capture_rejects_health_uid_mismatch_and_proc_parser_handles_parentheses(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            store = StateStore(profile, client_id="codex-20260809", state_root=Path(temporary) / "state")
            runner = _FakeStateRunner(profile, control_path=Path(temporary) / "control" / "master")
            inspector = RuntimeStateInspector(store, runner)
            with (
                patch("ads_bridge.state._local_port_reachable", return_value=True),
                self.assertRaises(StateError) as caught,
            ):
                inspector.capture_and_save(
                    self._health(user_id=1001),
                    release_root=self._release_root(profile),
                    bundle_sha256=self._bundle_digest(),
                )

        self.assertIs(caught.exception.code, StateErrorCode.REMOTE_IDENTITY_FAILED)
        fields = [b"S", *(b"0" for _index in range(18)), b"777"]
        raw = b"4242 (ads ) worker) " + b" ".join(fields) + b"\n"
        self.assertEqual(_decode_proc_start_time(raw, expected_pid=4242), 777)


if __name__ == "__main__":
    unittest.main()
