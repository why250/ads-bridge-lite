"""Unit tests for loopback-only ControlMaster local forwarding."""

from __future__ import annotations

import socket
import sys
import unittest
from collections.abc import Sequence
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
from ads_bridge.forwarding import (  # noqa: E402
    MAX_FORWARDING_TIMEOUT_SECONDS,
    ForwardingError,
    ForwardingErrorCode,
    LocalPortForward,
    _PortProbe,
)
from ads_bridge.ssh import (  # noqa: E402
    SSHCommandResult,
    SSHRunner,
    SSHTransportError,
    SSHTransportErrorCode,
)


class _FakeForwardingRunner(SSHRunner):
    def __init__(self, profile: BridgeProfile) -> None:
        self._fake_profile = profile
        self.calls: list[tuple[str, float, int | None, int | None]] = []
        self.socket_calls: list[tuple[str, float, int, PurePosixPath]] = []
        self.master_result = self._result()
        self.request_result = self._result()
        self.cancel_result = self._result()
        self.master_error: SSHTransportError | None = None
        self.request_error: SSHTransportError | None = None
        self.cancel_error: SSHTransportError | None = None

    @property
    def profile(self) -> BridgeProfile:
        return self._fake_profile

    def ensure_master(self, *, timeout_seconds: float = 30.0) -> SSHCommandResult:
        self.calls.append(("master", timeout_seconds, None, None))
        if self.master_error is not None:
            raise self.master_error
        return self.master_result

    def request_local_forward(
        self,
        *,
        local_port: int,
        remote_port: int,
        timeout_seconds: float = 30.0,
    ) -> SSHCommandResult:
        self.calls.append(("request", timeout_seconds, local_port, remote_port))
        if self.request_error is not None:
            raise self.request_error
        return self.request_result

    def cancel_local_forward(
        self,
        *,
        local_port: int,
        remote_port: int,
        timeout_seconds: float = 30.0,
    ) -> SSHCommandResult:
        self.calls.append(("cancel", timeout_seconds, local_port, remote_port))
        if self.cancel_error is not None:
            raise self.cancel_error
        return self.cancel_result

    def request_local_socket_forward(
        self,
        *,
        local_port: int,
        remote_socket: PurePosixPath,
        timeout_seconds: float = 30.0,
    ) -> SSHCommandResult:
        self.socket_calls.append(("request", timeout_seconds, local_port, remote_socket))
        if self.request_error is not None:
            raise self.request_error
        return self.request_result

    def cancel_local_socket_forward(
        self,
        *,
        local_port: int,
        remote_socket: PurePosixPath,
        timeout_seconds: float = 30.0,
    ) -> SSHCommandResult:
        self.socket_calls.append(("cancel", timeout_seconds, local_port, remote_socket))
        if self.cancel_error is not None:
            raise self.cancel_error
        return self.cancel_result

    def run(
        self,
        remote_argv: Sequence[str],
        *,
        input_bytes: bytes | None = None,
        timeout_seconds: float = 30.0,
    ) -> SSHCommandResult:  # pragma: no cover - forwarding never calls remote commands
        raise AssertionError((remote_argv, input_bytes, timeout_seconds))

    @staticmethod
    def _result(*, returncode: int = 0) -> SSHCommandResult:
        return SSHCommandResult(returncode=returncode, stdout=b"", stderr=b"", duration_seconds=0)


class LocalPortForwardTests(unittest.TestCase):
    """Verify configuration, lifecycle, conflicts, cleanup, and safe errors."""

    @staticmethod
    def _profile(
        *,
        local_port: int | None = 48766,
        remote_port: int | None = 48765,
        remote_socket: str | None = None,
    ) -> BridgeProfile:
        return BridgeProfile(
            name="IC_Server",
            ssh_target="sensitive-target",
            remote_user="userone",
            remote_root=PurePosixPath("/home/userone/.local/share/ads-bridge"),
            local_port=local_port,
            remote_port=remote_port,
            remote_socket=None if remote_socket is None else PurePosixPath(remote_socket),
            config=ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE),
            selection_source=ProfileSelectionSource.EXPLICIT,
            value_sources={},
        )

    def test_construction_and_profile_resolution_have_no_runtime_side_effects(self) -> None:
        runner = _FakeForwardingRunner(self._profile())
        forwarding = LocalPortForward.from_profile(runner)

        self.assertEqual(forwarding.local_endpoint, ("127.0.0.1", 48766))
        self.assertEqual(forwarding.remote_endpoint, ("127.0.0.1", 48765))
        self.assertFalse(forwarding.active)
        self.assertEqual(runner.calls, [])

        for profile in (self._profile(local_port=None), self._profile(remote_port=None)):
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                LocalPortForward.from_profile(_FakeForwardingRunner(profile))
        for local_port, remote_port in ((0, 1), (1, 65536), (True, 1)):
            with self.subTest(local_port=local_port, remote_port=remote_port), self.assertRaises(ValueError):
                LocalPortForward(runner, local_port=local_port, remote_port=remote_port)
        with self.assertRaises(ValueError):
            LocalPortForward(runner, local_port=48766)
        with self.assertRaises(ValueError):
            LocalPortForward(
                runner,
                local_port=48766,
                remote_port=48765,
                remote_socket=PurePosixPath("/runtime/endpoint.sock"),
            )

    def test_start_is_idempotent_and_stop_cancels_the_exact_forward(self) -> None:
        runner = _FakeForwardingRunner(self._profile())
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            patch("ads_bridge.forwarding._wait_for_listener", return_value=True),
            patch("ads_bridge.forwarding._wait_for_available_port", return_value=True),
        ):
            self.assertIs(forwarding.start(timeout_seconds=5), forwarding)
            self.assertIs(forwarding.start(timeout_seconds=5), forwarding)
            self.assertTrue(forwarding.active)
            forwarding.stop(timeout_seconds=5)
            forwarding.stop(timeout_seconds=5)

        self.assertFalse(forwarding.active)
        self.assertEqual([call[0] for call in runner.calls], ["master", "request", "cancel"])
        self.assertEqual(runner.calls[1][2:], (48766, 48765))
        self.assertEqual(runner.calls[2][2:], (48766, 48765))

    def test_profile_prefers_formal_remote_unix_socket_destination(self) -> None:
        remote_socket = PurePosixPath("/home/userone/runtime/socket/endpoint.sock")
        runner = _FakeForwardingRunner(self._profile(remote_socket=str(remote_socket)))
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            patch("ads_bridge.forwarding._wait_for_listener", return_value=True),
            patch("ads_bridge.forwarding._wait_for_available_port", return_value=True),
        ):
            forwarding.start()
            forwarding.stop()

        self.assertIsNone(forwarding.remote_port)
        self.assertEqual(forwarding.remote_socket, remote_socket)
        self.assertEqual(forwarding.remote_endpoint, remote_socket)
        self.assertEqual([call[0] for call in runner.calls], ["master"])
        self.assertEqual([call[0] for call in runner.socket_calls], ["request", "cancel"])
        self.assertEqual(runner.socket_calls[0][2:], (48766, remote_socket))

    def test_cancel_registered_uses_exact_persisted_spec_without_starting_master(self) -> None:
        runner = _FakeForwardingRunner(self._profile())
        forwarding = LocalPortForward.from_profile(runner)
        with patch("ads_bridge.forwarding._wait_for_available_port", return_value=True):
            forwarding.cancel_registered(timeout_seconds=5)

        self.assertFalse(forwarding.active)
        self.assertEqual([call[0] for call in runner.calls], ["cancel"])

        runner.cancel_result = runner._result(returncode=255)
        with self.assertRaises(ForwardingError) as caught:
            forwarding.cancel_registered(timeout_seconds=5)
        self.assertIs(caught.exception.code, ForwardingErrorCode.FORWARD_CANCEL_FAILED)

    def test_real_local_listener_is_reported_as_a_conflict_before_ssh(self) -> None:
        runner = _FakeForwardingRunner(self._profile())
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            forwarding = LocalPortForward(runner, local_port=port, remote_port=48765)
            with self.assertRaises(ForwardingError) as caught:
                forwarding.start()

        self.assertIs(caught.exception.code, ForwardingErrorCode.LOCAL_PORT_IN_USE)
        self.assertEqual(runner.calls, [])
        self.assertNotIn("sensitive-target", str(caught.exception))

    def test_master_and_request_failures_are_stable_and_redacted(self) -> None:
        runner = _FakeForwardingRunner(self._profile())
        runner.master_error = SSHTransportError(SSHTransportErrorCode.SPAWN_FAILED, "sensitive transport")
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            self.assertRaises(ForwardingError) as master_error,
        ):
            forwarding.start()
        self.assertIs(master_error.exception.code, ForwardingErrorCode.CONTROL_MASTER_FAILED)
        self.assertNotIn("sensitive", str(master_error.exception))

        runner = _FakeForwardingRunner(self._profile())
        runner.request_result = runner._result(returncode=255)
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            patch("ads_bridge.forwarding._probe_local_port", return_value=_PortProbe.IN_USE),
            self.assertRaises(ForwardingError) as conflict,
        ):
            forwarding.start()
        self.assertIs(conflict.exception.code, ForwardingErrorCode.LOCAL_PORT_IN_USE)

        runner = _FakeForwardingRunner(self._profile())
        runner.request_result = runner._result(returncode=255)
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            patch("ads_bridge.forwarding._probe_local_port", return_value=_PortProbe.AVAILABLE),
            self.assertRaises(ForwardingError) as rejected,
        ):
            forwarding.start()
        self.assertIs(rejected.exception.code, ForwardingErrorCode.FORWARD_REQUEST_FAILED)

    def test_unready_forward_is_cancelled_and_cleanup_failure_takes_precedence(self) -> None:
        runner = _FakeForwardingRunner(self._profile())
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            patch("ads_bridge.forwarding._wait_for_listener", return_value=False),
            self.assertRaises(ForwardingError) as unready,
        ):
            forwarding.start()
        self.assertIs(unready.exception.code, ForwardingErrorCode.FORWARD_NOT_READY)
        self.assertEqual([call[0] for call in runner.calls], ["master", "request", "cancel"])
        self.assertFalse(forwarding.active)

        runner = _FakeForwardingRunner(self._profile())
        runner.cancel_result = runner._result(returncode=255)
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            patch("ads_bridge.forwarding._wait_for_listener", return_value=False),
            self.assertRaises(ForwardingError) as cleanup,
        ):
            forwarding.start()
        self.assertIs(cleanup.exception.code, ForwardingErrorCode.FORWARD_CANCEL_FAILED)
        self.assertTrue(forwarding.active)

    def test_stop_failure_keeps_active_state_and_timeouts_are_bounded(self) -> None:
        runner = _FakeForwardingRunner(self._profile())
        forwarding = LocalPortForward.from_profile(runner)
        with (
            patch("ads_bridge.forwarding._require_available_port"),
            patch("ads_bridge.forwarding._wait_for_listener", return_value=True),
        ):
            forwarding.start()
        runner.cancel_error = SSHTransportError(SSHTransportErrorCode.CONTROL_MASTER_FAILED, "sensitive")
        with self.assertRaises(ForwardingError) as caught:
            forwarding.stop()
        self.assertIs(caught.exception.code, ForwardingErrorCode.FORWARD_CANCEL_FAILED)
        self.assertTrue(forwarding.active)

        for timeout in (0, True, float("nan"), MAX_FORWARDING_TIMEOUT_SECONDS + 1):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                forwarding.stop(timeout_seconds=timeout)


if __name__ == "__main__":
    unittest.main()
