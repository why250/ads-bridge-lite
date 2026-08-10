"""Unit tests for bounded SSH argv execution and ControlMaster reuse."""

from __future__ import annotations

import io
import shlex
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import IO, cast
from unittest.mock import Mock, patch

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
from ads_bridge.ssh import (  # noqa: E402
    MAX_COMMAND_TIMEOUT_SECONDS,
    MAX_CONNECT_TIMEOUT_SECONDS,
    MAX_CONTROL_PERSIST_SECONDS,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    SSHCommandResult,
    SSHRunner,
    SSHTransportError,
    SSHTransportErrorCode,
)


class _FakeProcess:
    def __init__(self, *, stdout: bytes = b"", stderr: bytes = b"", returncode: int | None = 0) -> None:
        self.stdin: IO[bytes] = _RecordingStream()
        self.stdout: IO[bytes] = io.BytesIO(stdout)
        self.stderr: IO[bytes] = io.BytesIO(stderr)
        self.returncode = returncode
        self.terminated = False
        self.killed = False

    def wait(self, timeout: float | None = None) -> int:
        if self.returncode is None:
            raise subprocess.TimeoutExpired("ssh", 0.0 if timeout is None else timeout)
        return self.returncode

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


class _BrokenStream(io.BytesIO):
    def read(self, size: int | None = -1) -> bytes:
        raise OSError("sensitive stream detail")


class _RecordingStream(io.BytesIO):
    def close(self) -> None:
        self.flush()


class SSHRunnerTests(unittest.TestCase):
    """Verify safe construction, quoting, bounds, and control operations."""

    @staticmethod
    def _profile(
        *,
        name: str | None = "Lab",
        target: str = "IC_Server",
        remote_user: str | None = "userone",
        jump_host: str | None = None,
        jump_user: str | None = None,
    ) -> BridgeProfile:
        return BridgeProfile(
            name=name,
            ssh_target=target,
            remote_root=PurePosixPath("/home/userone/ads-bridge"),
            config=ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE),
            selection_source=ProfileSelectionSource.EXPLICIT,
            value_sources={},
            remote_user=remote_user,
            jump_host=jump_host,
            jump_user=jump_user,
        )

    @staticmethod
    def _popen_arguments(mocked_popen: Mock) -> tuple[list[str], Mapping[str, object]]:
        call = mocked_popen.call_args
        if call is None:  # pragma: no cover - test helper misuse
            raise AssertionError("Popen mock was not called")
        return cast(list[str], call.args[0]), cast(Mapping[str, object], call.kwargs)

    def test_construction_has_no_filesystem_or_process_side_effects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "not-created"
            with patch("ads_bridge.ssh.subprocess.Popen") as popen:
                runner = SSHRunner.from_profile(self._profile(), control_directory=missing)

            self.assertFalse(missing.exists())
            self.assertFalse(runner.control_path.exists())
            popen.assert_not_called()

    def test_run_uses_fixed_options_jump_host_exact_quoting_and_scrubbed_environment(self) -> None:
        process = _FakeProcess(stdout=b"remote stdout", stderr=b"remote stderr", returncode=7)
        profile = self._profile(jump_host="jump.example", jump_user="jumper")
        remote_argv = ("printf", "%s|%s|%s", "space value", "semi;colon", "")
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(
                profile,
                control_directory=temporary,
                environ={
                    "PATH": "safe-path",
                    "ADS_BRIDGE_TOKEN": "secret-one",
                    "ads_bridge_profile": "secret-two",
                },
            )
            with patch("ads_bridge.ssh.subprocess.Popen", return_value=process) as popen:
                result = runner.run(remote_argv)

        argv, keywords = self._popen_arguments(popen)
        self.assertEqual(argv[-2], "IC_Server")
        self.assertEqual(argv[-1], shlex.join(remote_argv))
        self.assertIn("BatchMode=yes", argv)
        self.assertIn("PasswordAuthentication=no", argv)
        self.assertIn("StrictHostKeyChecking=yes", argv)
        self.assertIn("UpdateHostKeys=no", argv)
        self.assertIn("ClearAllForwardings=yes", argv)
        self.assertIn("ForwardX11=no", argv)
        self.assertIn("StdinNull=yes", argv)
        self.assertFalse(any(argument.startswith("ControlMaster=") for argument in argv))
        self.assertFalse(any(argument.startswith("ControlPath=") for argument in argv))
        self.assertIn("-T", argv)
        self.assertEqual(argv[argv.index("-J") + 1], "jumper@jump.example")
        self.assertEqual(argv[argv.index("-l") + 1], "userone")
        self.assertIs(keywords["shell"], False)
        self.assertIs(keywords["stdin"], subprocess.DEVNULL)
        self.assertEqual(keywords["env"], {"PATH": "safe-path"})
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, b"remote stdout")
        self.assertEqual(result.stderr, b"remote stderr")
        self.assertFalse(result.succeeded)
        self.assertGreaterEqual(result.duration_seconds, 0)

    def test_run_reuses_only_an_existing_verified_master(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            runner.control_path.write_bytes(b"mock master socket")
            processes = (_FakeProcess(returncode=0), _FakeProcess(stdout=b"reused", returncode=0))
            with patch("ads_bridge.ssh.subprocess.Popen", side_effect=processes) as popen:
                result = runner.run(("printf", "reused"))

            calls = popen.call_args_list

        self.assertEqual(result.stdout, b"reused")
        self.assertIn("check", cast(list[str], calls[0].args[0]))
        command_argv = cast(list[str], calls[1].args[0])
        self.assertIn("ControlMaster=no", command_argv)
        self.assertIn(f"ControlPath={runner.control_path}", command_argv)

    def test_success_result_is_bytes_and_reports_success(self) -> None:
        result = SSHCommandResult(returncode=0, stdout=b"ok", stderr=b"", duration_seconds=0.25)

        self.assertTrue(result.succeeded)
        with self.assertRaises(TypeError):
            SSHCommandResult(returncode=True, stdout=b"", stderr=b"", duration_seconds=0)
        with self.assertRaises(TypeError):
            SSHCommandResult(returncode=0, stdout=cast(bytes, "text"), stderr=b"", duration_seconds=0)
        with self.assertRaises(ValueError):
            SSHCommandResult(returncode=0, stdout=b"", stderr=b"", duration_seconds=float("inf"))

    def test_win32_unsigned_ssh_failure_code_is_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            process = _FakeProcess(returncode=0xFFFFFFFF)
            with patch("ads_bridge.ssh.subprocess.Popen", return_value=process):
                result = runner.run(("false",))

        self.assertEqual(result.returncode, 255)

    def test_bounded_input_bytes_are_streamed_without_using_the_shell(self) -> None:
        process = _FakeProcess(stdout=b"accepted")
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary, max_input_bytes=5)
            with patch("ads_bridge.ssh.subprocess.Popen", return_value=process) as popen:
                result = runner.run(("consume",), input_bytes=b"12345")

            with self.assertRaises(ValueError):
                runner.run(("consume",), input_bytes=b"123456")
            with self.assertRaises(TypeError):
                runner.run(("consume",), input_bytes=cast(bytes, bytearray(b"123")))

        argv, keywords = self._popen_arguments(popen)
        self.assertIn("StdinNull=no", argv)
        self.assertNotIn("StdinNull=yes", argv)
        self.assertIs(keywords["stdin"], subprocess.PIPE)
        self.assertIs(keywords["shell"], False)
        self.assertEqual(cast(io.BytesIO, process.stdin).getvalue(), b"12345")
        self.assertEqual(result.stdout, b"accepted")

    def test_remote_argv_validation_rejects_strings_nul_empty_and_oversize_values(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)

            invalid: tuple[object, ...] = (
                "printf",
                b"printf",
                (),
                ("",),
                ("printf", "nul\x00value"),
                ("printf", *("x" for _ in range(256))),
                ("printf", "x" * (32 * 1024)),
                ("printf", 1),
            )
            for remote_argv in invalid:
                with self.subTest(remote_argv_type=type(remote_argv)), self.assertRaises((TypeError, ValueError)):
                    runner.run(cast(tuple[str, ...], remote_argv))

    def test_missing_executable_and_spawn_failure_have_stable_redacted_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(target="sensitive-host"), control_directory=temporary)
            failures = (
                (FileNotFoundError("secret command"), SSHTransportErrorCode.EXECUTABLE_NOT_FOUND),
                (OSError("secret command"), SSHTransportErrorCode.SPAWN_FAILED),
            )
            for failure, expected_code in failures:
                with (
                    self.subTest(expected_code=expected_code),
                    patch("ads_bridge.ssh.subprocess.Popen", side_effect=failure),
                    self.assertRaises(SSHTransportError) as caught,
                ):
                    runner.run(("printf", "secret argument"))

                self.assertIs(caught.exception.code, expected_code)
                self.assertNotIn("sensitive-host", str(caught.exception))
                self.assertNotIn("secret", str(caught.exception))
                self.assertIsNone(caught.exception.__cause__)

    def test_timeout_terminates_then_kills_and_redacts_the_command(self) -> None:
        process = _FakeProcess(returncode=None)
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            with (
                patch("ads_bridge.ssh.subprocess.Popen", return_value=process),
                self.assertRaises(SSHTransportError) as caught,
            ):
                runner.run(("printf", "highly-sensitive"), timeout_seconds=0.01)

        self.assertIs(caught.exception.code, SSHTransportErrorCode.TIMED_OUT)
        self.assertNotIn("highly-sensitive", str(caught.exception))
        self.assertTrue(process.terminated)
        self.assertTrue(process.killed)

    def test_combined_output_limit_stops_capture_with_a_stable_error(self) -> None:
        process = _FakeProcess(stdout=b"1234", stderr=b"5678")
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary, max_output_bytes=7)
            with (
                patch("ads_bridge.ssh.subprocess.Popen", return_value=process),
                self.assertRaises(SSHTransportError) as caught,
            ):
                runner.run(("true",))

        self.assertIs(caught.exception.code, SSHTransportErrorCode.OUTPUT_LIMIT_EXCEEDED)

    def test_stream_failure_is_redacted(self) -> None:
        process = _FakeProcess()
        process.stdout = _BrokenStream()
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            with (
                patch("ads_bridge.ssh.subprocess.Popen", return_value=process),
                self.assertRaises(SSHTransportError) as caught,
            ):
                runner.run(("true",))

        self.assertIs(caught.exception.code, SSHTransportErrorCode.STREAM_FAILED)
        self.assertNotIn("sensitive", str(caught.exception))

    def test_control_operations_use_one_exact_path_and_never_unlink_it(self) -> None:
        processes = (
            _FakeProcess(returncode=0),
            _FakeProcess(returncode=0),
            _FakeProcess(returncode=0),
            _FakeProcess(returncode=0),
            _FakeProcess(returncode=255),
        )
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            marker = runner.control_path
            with patch("ads_bridge.ssh.subprocess.Popen", side_effect=processes) as popen:
                established = runner.ensure_master()
                running = runner.is_master_running()
                closed = runner.close_master()
                absent = runner.is_master_running()

            calls = popen.call_args_list

        self.assertTrue(established.succeeded)
        self.assertTrue(running)
        self.assertTrue(closed)
        self.assertFalse(absent)
        for call in calls:
            argv = cast(list[str], call.args[0])
            self.assertIn(f"ControlPath={marker}", argv)
        self.assertEqual(cast(list[str], calls[0].args[0])[-3:-1], ["-N", "-f"])
        self.assertIn("ControlMaster=auto", cast(list[str], calls[0].args[0]))
        self.assertIn("check", cast(list[str], calls[1].args[0]))
        self.assertIn("check", cast(list[str], calls[2].args[0]))
        self.assertIn("exit", cast(list[str], calls[3].args[0]))
        self.assertIn("ControlMaster=no", cast(list[str], calls[4].args[0]))

    def test_indefinite_control_persist_is_explicit_opt_in(self) -> None:
        processes = (_FakeProcess(returncode=0), _FakeProcess(returncode=0))
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(
                self._profile(),
                control_directory=temporary,
                control_persist_seconds=None,
            )
            with patch("ads_bridge.ssh.subprocess.Popen", side_effect=processes) as popen:
                runner.ensure_master()

        master_argv = cast(list[str], popen.call_args_list[0].args[0])
        self.assertIn("ControlPersist=yes", master_argv)
        self.assertFalse(any(argument == "ControlPersist=None" for argument in master_argv))

    def test_local_forward_control_is_loopback_only_and_ignores_user_forwarding_config(self) -> None:
        processes = tuple(_FakeProcess(returncode=0) for _index in range(4))
        profile = self._profile(jump_host="jump.example", jump_user="jumper")
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(profile, control_directory=temporary, environ={"PATH": "safe-path"})
            runner.control_path.write_bytes(b"mock master socket")
            with patch("ads_bridge.ssh.subprocess.Popen", side_effect=processes) as popen:
                started = runner.request_local_forward(local_port=48766, remote_port=48765)
                stopped = runner.cancel_local_forward(local_port=48766, remote_port=48765)

            calls = popen.call_args_list

        self.assertTrue(started.succeeded)
        self.assertTrue(stopped.succeeded)
        self.assertEqual(len(calls), 4)
        self.assertIn("check", cast(list[str], calls[0].args[0]))
        self.assertIn("check", cast(list[str], calls[2].args[0]))
        for call, operation in ((calls[1], "forward"), (calls[3], "cancel")):
            argv = cast(list[str], call.args[0])
            self.assertEqual(argv[1:3], ["-F", "none"])
            self.assertIn("ControlMaster=no", argv)
            self.assertIn(f"ControlPath={runner.control_path}", argv)
            self.assertIn("ExitOnForwardFailure=yes", argv)
            self.assertNotIn("ClearAllForwardings=yes", argv)
            self.assertNotIn("-J", argv)
            self.assertEqual(argv[argv.index("-O") + 1], operation)
            self.assertEqual(argv.count("-L"), 1)
            self.assertEqual(argv[argv.index("-L") + 1], "127.0.0.1:48766:127.0.0.1:48765")
            self.assertEqual(argv[-1], "IC_Server")
            self.assertEqual(call.kwargs["env"], {"PATH": "safe-path"})

    def test_local_forward_control_validates_ports_and_requires_a_running_master(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            for local_port, remote_port in ((0, 1), (1, 65536), (True, 1)):
                with self.subTest(local_port=local_port, remote_port=remote_port), self.assertRaises(ValueError):
                    runner.request_local_forward(
                        local_port=local_port,
                        remote_port=remote_port,
                    )

            with self.assertRaises(SSHTransportError) as missing:
                runner.request_local_forward(local_port=48766, remote_port=48765)
            self.assertIs(missing.exception.code, SSHTransportErrorCode.CONTROL_MASTER_FAILED)

            runner.control_path.write_bytes(b"stale master socket")
            with (
                patch("ads_bridge.ssh.subprocess.Popen", return_value=_FakeProcess(returncode=255)) as popen,
                self.assertRaises(SSHTransportError) as stale,
            ):
                runner.cancel_local_forward(local_port=48766, remote_port=48765)

        self.assertIs(stale.exception.code, SSHTransportErrorCode.CONTROL_MASTER_FAILED)
        self.assertEqual(popen.call_count, 1)

    def test_master_process_id_is_exact_bounded_and_absent_safe(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            with patch("ads_bridge.ssh.subprocess.Popen") as popen:
                self.assertIsNone(runner.master_process_id())
            popen.assert_not_called()

            runner.control_path.write_bytes(b"mock master socket")
            process = _FakeProcess(stderr=b"Master running (pid=12345)\n")
            with patch("ads_bridge.ssh.subprocess.Popen", return_value=process):
                self.assertEqual(runner.master_process_id(), 12345)

            for malformed in (b"", b"Master running (pid=0)\n", b"Master running (pid=1)\nMaster running (pid=2)\n"):
                with (
                    self.subTest(malformed=malformed),
                    patch("ads_bridge.ssh.subprocess.Popen", return_value=_FakeProcess(stderr=malformed)),
                    self.assertRaises(SSHTransportError) as caught,
                ):
                    runner.master_process_id()
                self.assertIs(caught.exception.code, SSHTransportErrorCode.CONTROL_MASTER_FAILED)

    def test_remote_unix_socket_forward_uses_one_exact_streamlocal_specification(self) -> None:
        remote_socket = PurePosixPath("/home/userone/runtime/socket/endpoint.sock")
        processes = tuple(_FakeProcess(returncode=0) for _index in range(4))
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            runner.control_path.write_bytes(b"mock master socket")
            with patch("ads_bridge.ssh.subprocess.Popen", side_effect=processes) as popen:
                started = runner.request_local_socket_forward(local_port=48766, remote_socket=remote_socket)
                stopped = runner.cancel_local_socket_forward(local_port=48766, remote_socket=remote_socket)

            calls = popen.call_args_list

        self.assertTrue(started.succeeded)
        self.assertTrue(stopped.succeeded)
        for call, operation in ((calls[1], "forward"), (calls[3], "cancel")):
            argv = cast(list[str], call.args[0])
            self.assertEqual(argv[argv.index("-O") + 1], operation)
            self.assertEqual(argv[argv.index("-L") + 1], f"127.0.0.1:48766:{remote_socket}")
            self.assertEqual(argv[1:3], ["-F", "none"])

        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(), control_directory=temporary)
            for invalid in (
                PurePosixPath("relative.sock"),
                PurePosixPath("/"),
                PurePosixPath("/" + "x" * 101),
                cast(PurePosixPath, "/runtime/endpoint.sock"),
            ):
                with self.subTest(invalid=invalid), self.assertRaises((TypeError, ValueError)):
                    runner.request_local_socket_forward(local_port=48766, remote_socket=invalid)

    def test_control_master_failure_is_stable_and_does_not_delete_stale_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runner = SSHRunner(self._profile(target="sensitive-host"), control_directory=temporary)
            stale = runner.control_path
            stale.write_bytes(b"stale but unknown")
            with (
                patch("ads_bridge.ssh.subprocess.Popen", return_value=_FakeProcess(returncode=255)),
                self.assertRaises(SSHTransportError) as caught,
            ):
                runner.ensure_master()

            self.assertEqual(stale.read_bytes(), b"stale but unknown")
            with (
                patch("ads_bridge.ssh.subprocess.Popen", return_value=_FakeProcess(returncode=255)),
                self.assertRaises(SSHTransportError) as run_caught,
            ):
                runner.run(("true",))
            self.assertEqual(stale.read_bytes(), b"stale but unknown")

        self.assertIs(caught.exception.code, SSHTransportErrorCode.CONTROL_MASTER_FAILED)
        self.assertIs(run_caught.exception.code, SSHTransportErrorCode.CONTROL_MASTER_FAILED)
        self.assertNotIn("sensitive-host", str(caught.exception))

    def test_control_directory_must_exist_and_be_a_real_directory_when_used(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            missing = root / "missing"
            file_path = root / "file"
            file_path.write_text("not a directory", encoding="utf-8")
            for path in (missing, file_path):
                runner = SSHRunner(self._profile(), control_directory=path)
                with self.subTest(path=path), self.assertRaises(SSHTransportError) as caught:
                    runner.is_master_running()
                self.assertIs(caught.exception.code, SSHTransportErrorCode.CONTROL_MASTER_FAILED)

    def test_profile_and_constructor_bounds_are_validated_without_spawning(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(ValueError):
                SSHRunner(self._profile(jump_host="user@jump", jump_user="user"), control_directory=root)
            with self.assertRaises(ValueError):
                SSHRunner(self._profile(), control_directory=Path("relative"))
            with self.assertRaises(ValueError):
                SSHRunner(self._profile(), control_directory=root / ("x" * 89))
            with self.assertRaises(ValueError):
                SSHRunner(self._profile(), control_directory=root, ssh_executable="")
            with self.assertRaises(ValueError):
                SSHRunner(
                    self._profile(),
                    control_directory=root,
                    connect_timeout_seconds=MAX_CONNECT_TIMEOUT_SECONDS + 1,
                )
            with self.assertRaises(ValueError):
                SSHRunner(
                    self._profile(),
                    control_directory=root,
                    control_persist_seconds=MAX_CONTROL_PERSIST_SECONDS + 1,
                )
            with self.assertRaises(ValueError):
                SSHRunner(self._profile(), control_directory=root, max_output_bytes=MAX_OUTPUT_BYTES + 1)
            with self.assertRaises(ValueError):
                SSHRunner(self._profile(), control_directory=root, max_input_bytes=MAX_INPUT_BYTES + 1)

            runner = SSHRunner(self._profile(), control_directory=root)
            for timeout in (0, True, float("nan"), MAX_COMMAND_TIMEOUT_SECONDS + 1):
                with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                    runner.run(("true",), timeout_seconds=cast(float, timeout))

    def test_control_path_is_short_deterministic_and_profile_case_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = SSHRunner(self._profile(name="Lab"), control_directory=root)
            repeated = SSHRunner(self._profile(name="Lab"), control_directory=root)
            different_case = SSHRunner(self._profile(name="lab"), control_directory=root)
            different_target = SSHRunner(self._profile(name="Lab", target="other-host"), control_directory=root)

        self.assertEqual(first.control_path, repeated.control_path)
        self.assertNotEqual(first.control_path, different_case.control_path)
        self.assertNotEqual(first.control_path, different_target.control_path)
        self.assertLessEqual(len(str(first.control_path).encode()), 88)


if __name__ == "__main__":
    unittest.main()
