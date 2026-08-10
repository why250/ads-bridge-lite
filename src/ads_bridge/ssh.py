"""Bounded, side-effect-free-until-called SSH command execution."""

from __future__ import annotations

import hashlib
import math
import os
import re
import shlex
import stat
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import IO, Final

from ads_bridge.config import BridgeProfile

DEFAULT_COMMAND_TIMEOUT_SECONDS: Final = 30.0
DEFAULT_CONNECT_TIMEOUT_SECONDS: Final = 10
DEFAULT_CONTROL_PERSIST_SECONDS: Final = 60
DEFAULT_MAX_INPUT_BYTES: Final = 16 * 1024 * 1024
DEFAULT_MAX_OUTPUT_BYTES: Final = 1024 * 1024
MAX_COMMAND_TIMEOUT_SECONDS: Final = 3600.0
MAX_CONNECT_TIMEOUT_SECONDS: Final = 60
MAX_CONTROL_PERSIST_SECONDS: Final = 3600
MAX_INPUT_BYTES: Final = 64 * 1024 * 1024
MAX_OUTPUT_BYTES: Final = 16 * 1024 * 1024
LOOPBACK_IPV4: Final = "127.0.0.1"

_MAX_REMOTE_ARGUMENTS: Final = 256
_MAX_REMOTE_COMMAND_BYTES: Final = 32 * 1024
# OpenSSH creates a temporary ``.<16 chars>`` listener beside ControlPath.
# Keep the configured path below the portable 108-byte Unix socket boundary.
_MAX_CONTROL_PATH_BYTES: Final = 88
_READ_CHUNK_BYTES: Final = 64 * 1024
_WAIT_SLICE_SECONDS: Final = 0.05
_TERMINATE_GRACE_SECONDS: Final = 0.5
_MASTER_PID_PATTERN: Final = re.compile(rb"^Master running \(pid=([1-9][0-9]{0,18})\)\r?$", re.MULTILINE)


class SSHTransportErrorCode(StrEnum):
    """Stable categories for failures before a remote result is available."""

    EXECUTABLE_NOT_FOUND = "executable_not_found"
    SPAWN_FAILED = "spawn_failed"
    TIMED_OUT = "timed_out"
    OUTPUT_LIMIT_EXCEEDED = "output_limit_exceeded"
    STREAM_FAILED = "stream_failed"
    CONTROL_MASTER_FAILED = "control_master_failed"


class SSHTransportError(RuntimeError):
    """An SSH process failed without exposing its target or command in the message."""

    def __init__(self, code: SSHTransportErrorCode, message: str) -> None:
        """Initialize a bounded transport error with a stable code."""

        if not isinstance(code, SSHTransportErrorCode):
            raise TypeError("code must be an SSHTransportErrorCode")
        safe_message = message[:256]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


@dataclass(frozen=True)
class SSHCommandResult:
    """Bounded bytes returned by one completed SSH client process."""

    returncode: int
    stdout: bytes
    stderr: bytes
    duration_seconds: float

    def __post_init__(self) -> None:
        """Reject malformed result values at the public boundary."""

        if type(self.returncode) is not int:
            raise TypeError("returncode must be an integer")
        if not isinstance(self.stdout, bytes) or not isinstance(self.stderr, bytes):
            raise TypeError("stdout and stderr must be bytes")
        if not math.isfinite(self.duration_seconds) or self.duration_seconds < 0:
            raise ValueError("duration_seconds must be finite and non-negative")

    @property
    def succeeded(self) -> bool:
        """Return whether the remote command or control request exited with zero."""

        return self.returncode == 0


@dataclass
class _CaptureState:
    total_bytes: int = 0
    limit_exceeded: bool = False
    stream_failed: bool = False


class SSHRunner:
    """Execute bounded SSH commands for one validated bridge profile."""

    def __init__(
        self,
        profile: BridgeProfile,
        *,
        control_directory: str | os.PathLike[str],
        ssh_executable: str | os.PathLike[str] = "ssh",
        connect_timeout_seconds: int = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        control_persist_seconds: int | None = DEFAULT_CONTROL_PERSIST_SECONDS,
        max_input_bytes: int = DEFAULT_MAX_INPUT_BYTES,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        """Initialize command construction without creating files or processes."""

        if not isinstance(profile, BridgeProfile):
            raise TypeError("profile must be a BridgeProfile")
        if profile.jump_user is not None and profile.jump_host is not None and "@" in profile.jump_host:
            raise ValueError("jump_host must omit a user when jump_user is configured")
        self._profile = profile
        self._control_directory = _validate_control_directory_path(control_directory)
        self._ssh_executable = _validate_executable(ssh_executable)
        self._connect_timeout_seconds = _bounded_integer(
            connect_timeout_seconds,
            field="connect_timeout_seconds",
            maximum=MAX_CONNECT_TIMEOUT_SECONDS,
        )
        self._control_persist_seconds = (
            None
            if control_persist_seconds is None
            else _bounded_integer(
                control_persist_seconds,
                field="control_persist_seconds",
                maximum=MAX_CONTROL_PERSIST_SECONDS,
            )
        )
        self._max_input_bytes = _bounded_integer(
            max_input_bytes,
            field="max_input_bytes",
            maximum=MAX_INPUT_BYTES,
        )
        self._max_output_bytes = _bounded_integer(
            max_output_bytes,
            field="max_output_bytes",
            maximum=MAX_OUTPUT_BYTES,
        )
        self._environment = _sanitize_environment(os.environ if environ is None else environ)
        self._control_path = self._build_control_path()

    @classmethod
    def from_profile(
        cls,
        profile: BridgeProfile,
        *,
        control_directory: str | os.PathLike[str],
        ssh_executable: str | os.PathLike[str] = "ssh",
        connect_timeout_seconds: int = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        control_persist_seconds: int | None = DEFAULT_CONTROL_PERSIST_SECONDS,
        max_input_bytes: int = DEFAULT_MAX_INPUT_BYTES,
        max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
        environ: Mapping[str, str] | None = None,
    ) -> SSHRunner:
        """Create a runner explicitly bound to one parsed profile."""

        return cls(
            profile,
            control_directory=control_directory,
            ssh_executable=ssh_executable,
            connect_timeout_seconds=connect_timeout_seconds,
            control_persist_seconds=control_persist_seconds,
            max_input_bytes=max_input_bytes,
            max_output_bytes=max_output_bytes,
            environ=environ,
        )

    @property
    def profile(self) -> BridgeProfile:
        """Return the validated profile used to build SSH argv."""

        return self._profile

    @property
    def control_path(self) -> Path:
        """Return the deterministic, profile-isolated ControlMaster path."""

        return self._control_path

    def run(
        self,
        remote_argv: Sequence[str],
        *,
        input_bytes: bytes | None = None,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> SSHCommandResult:
        """Execute one POSIX remote argv and return its bounded byte streams."""

        _require_private_control_directory(self._control_directory)
        command = _quote_remote_argv(remote_argv)
        command_input = _validate_input_bytes(input_bytes, maximum=self._max_input_bytes)
        has_control_path = os.path.lexists(self._control_path)
        if has_control_path:
            if not self._control_request("check", timeout_seconds=timeout_seconds).succeeded:
                raise SSHTransportError(
                    SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                    "The SSH ControlPath exists but is not a running owned master.",
                )
            base_argv = self._base_argv(control_master="no", stdin_null=command_input is None)
        else:
            base_argv = self._base_argv(control_master=None, stdin_null=command_input is None)
        local_argv = [*base_argv, self._destination(), command]
        return self._execute(local_argv, timeout_seconds=timeout_seconds, input_bytes=command_input)

    def ensure_master(
        self,
        *,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> SSHCommandResult:
        """Start one background ControlMaster, or reuse the already running one."""

        _require_private_control_directory(self._control_directory)
        if os.path.lexists(self._control_path):
            existing = self._control_request("check", timeout_seconds=timeout_seconds)
            if existing.succeeded:
                return existing
            raise SSHTransportError(
                SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                "The SSH ControlPath exists but is not a running owned master.",
            )
        local_argv = [
            *self._base_argv(control_master="auto"),
            "-N",
            "-f",
            self._destination(),
        ]
        result = self._execute(local_argv, timeout_seconds=timeout_seconds)
        if not result.succeeded:
            raise SSHTransportError(
                SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                "SSH ControlMaster could not be established.",
            )
        if not self._control_request("check", timeout_seconds=timeout_seconds).succeeded:
            raise SSHTransportError(
                SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                "SSH ControlMaster did not become reusable.",
            )
        return result

    def is_master_running(
        self,
        *,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> bool:
        """Check the exact ControlPath without creating or deleting it."""

        _require_private_control_directory(self._control_directory)
        result = self._control_request("check", timeout_seconds=timeout_seconds)
        return result.succeeded

    def master_process_id(
        self,
        *,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> int | None:
        """Return the PID reported by the exact master, or ``None`` if absent."""

        _require_private_control_directory(self._control_directory)
        if not os.path.lexists(self._control_path):
            return None
        result = self._control_request("check", timeout_seconds=timeout_seconds)
        if not result.succeeded:
            return None
        output = result.stdout + result.stderr
        matches = _MASTER_PID_PATTERN.findall(output)
        if len(matches) != 1:
            raise SSHTransportError(
                SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                "The SSH master identity response is malformed.",
            )
        process_id = int(matches[0])
        if process_id > 2**63 - 1:
            raise SSHTransportError(
                SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                "The SSH master identity response is malformed.",
            )
        return process_id

    def close_master(
        self,
        *,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> bool:
        """Request graceful exit of the exact master without unlinking any path."""

        _require_private_control_directory(self._control_directory)
        result = self._control_request("exit", timeout_seconds=timeout_seconds)
        return result.succeeded

    def request_local_forward(
        self,
        *,
        local_port: int,
        remote_port: int,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> SSHCommandResult:
        """Ask the exact running master to add one loopback-only local forward."""

        return self._local_forward_control_request(
            "forward",
            local_port=local_port,
            remote_port=remote_port,
            timeout_seconds=timeout_seconds,
        )

    def cancel_local_forward(
        self,
        *,
        local_port: int,
        remote_port: int,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> SSHCommandResult:
        """Ask the exact running master to cancel one loopback-only local forward."""

        return self._local_forward_control_request(
            "cancel",
            local_port=local_port,
            remote_port=remote_port,
            timeout_seconds=timeout_seconds,
        )

    def request_local_socket_forward(
        self,
        *,
        local_port: int,
        remote_socket: PurePosixPath,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> SSHCommandResult:
        """Ask the exact running master to forward loopback TCP to a remote Unix socket."""

        local = _validate_tcp_port(local_port, field="local_port")
        remote = _validate_remote_socket(remote_socket)
        forwarding = f"{LOOPBACK_IPV4}:{local}:{remote}"
        return self._forward_control_request("forward", forwarding=forwarding, timeout_seconds=timeout_seconds)

    def cancel_local_socket_forward(
        self,
        *,
        local_port: int,
        remote_socket: PurePosixPath,
        timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
    ) -> SSHCommandResult:
        """Cancel one exact loopback-TCP to remote-Unix-socket forwarding."""

        local = _validate_tcp_port(local_port, field="local_port")
        remote = _validate_remote_socket(remote_socket)
        forwarding = f"{LOOPBACK_IPV4}:{local}:{remote}"
        return self._forward_control_request("cancel", forwarding=forwarding, timeout_seconds=timeout_seconds)

    def _local_forward_control_request(
        self,
        operation: str,
        *,
        local_port: int,
        remote_port: int,
        timeout_seconds: float,
    ) -> SSHCommandResult:
        local = _validate_tcp_port(local_port, field="local_port")
        remote = _validate_tcp_port(remote_port, field="remote_port")
        forwarding = f"{LOOPBACK_IPV4}:{local}:{LOOPBACK_IPV4}:{remote}"
        return self._forward_control_request(operation, forwarding=forwarding, timeout_seconds=timeout_seconds)

    def _forward_control_request(
        self,
        operation: str,
        *,
        forwarding: str,
        timeout_seconds: float,
    ) -> SSHCommandResult:
        _require_private_control_directory(self._control_directory)
        if operation not in {"forward", "cancel"}:  # pragma: no cover - private contract
            raise ValueError("unsupported local forwarding control operation")
        if not os.path.lexists(self._control_path):
            raise SSHTransportError(
                SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                "The SSH ControlMaster is unavailable for local forwarding.",
            )
        check = self._control_request("check", timeout_seconds=timeout_seconds)
        if not check.succeeded:
            raise SSHTransportError(
                SSHTransportErrorCode.CONTROL_MASTER_FAILED,
                "The SSH ControlPath is not a running owned master.",
            )
        return self._execute(
            self._isolated_forward_control_argv(operation, forwarding=forwarding),
            timeout_seconds=timeout_seconds,
        )

    def _isolated_forward_control_argv(self, operation: str, *, forwarding: str) -> list[str]:
        options = (
            "BatchMode=yes",
            "PasswordAuthentication=no",
            "KbdInteractiveAuthentication=no",
            "StrictHostKeyChecking=yes",
            "UpdateHostKeys=no",
            "ExitOnForwardFailure=yes",
            "ForwardAgent=no",
            "ForwardX11=no",
            "ForwardX11Trusted=no",
            "PermitLocalCommand=no",
            "RequestTTY=no",
            "StdinNull=yes",
            "ControlMaster=no",
            f"ControlPath={self._control_path}",
        )
        # The master already resolved its Host alias and authentication.  The
        # short-lived control client reads no user configuration, so configured
        # LocalForward/RemoteForward/DynamicForward directives cannot leak into
        # this exact mux request.
        argv = [self._ssh_executable, "-F", "none"]
        for option in options:
            argv.extend(("-o", option))
        argv.append("-T")
        if self._profile.remote_user is not None:
            argv.extend(("-l", self._profile.remote_user))
        argv.extend(("-O", operation, "-L", forwarding, self._destination()))
        return argv

    def _control_request(self, operation: str, *, timeout_seconds: float) -> SSHCommandResult:
        return self._execute(
            [*self._base_argv(control_master="no"), "-O", operation, self._destination()],
            timeout_seconds=timeout_seconds,
        )

    def _destination(self) -> str:
        return self._profile.ssh_target

    def _base_argv(self, *, control_master: str | None, stdin_null: bool = True) -> list[str]:
        options = (
            "BatchMode=yes",
            "PasswordAuthentication=no",
            "KbdInteractiveAuthentication=no",
            "StrictHostKeyChecking=yes",
            "UpdateHostKeys=no",
            "ClearAllForwardings=yes",
            "ForwardAgent=no",
            "ForwardX11=no",
            "ForwardX11Trusted=no",
            "PermitLocalCommand=no",
            "RequestTTY=no",
            f"StdinNull={'yes' if stdin_null else 'no'}",
            "ConnectionAttempts=1",
            f"ConnectTimeout={self._connect_timeout_seconds}",
            "ServerAliveInterval=15",
            "ServerAliveCountMax=2",
        )
        argv = [self._ssh_executable]
        for option in options:
            argv.extend(("-o", option))
        if control_master is not None:
            control_persist = "yes" if self._control_persist_seconds is None else str(self._control_persist_seconds)
            for option in (
                f"ControlMaster={control_master}",
                f"ControlPersist={control_persist}",
                f"ControlPath={self._control_path}",
            ):
                argv.extend(("-o", option))
        argv.append("-T")
        if self._profile.jump_host is not None:
            jump = self._profile.jump_host
            if self._profile.jump_user is not None:
                jump = f"{self._profile.jump_user}@{jump}"
            argv.extend(("-J", jump))
        if self._profile.remote_user is not None:
            argv.extend(("-l", self._profile.remote_user))
        return argv

    def _build_control_path(self) -> Path:
        connection_identity = "\0".join(
            (
                self._profile.ssh_target,
                self._profile.remote_user or "",
                self._profile.jump_host or "",
                self._profile.jump_user or "",
            )
        )
        connection_digest = hashlib.sha256(connection_identity.encode("utf-8")).hexdigest()[:10]
        scope_digest = self._profile.scope_key.rsplit("-", 1)[-1][:8]
        path = self._control_directory / f"ab-{scope_digest}-{connection_digest}"
        if len(os.fsencode(path)) > _MAX_CONTROL_PATH_BYTES:
            raise ValueError(f"control path must fit within {_MAX_CONTROL_PATH_BYTES} filesystem bytes")
        return path

    def _execute(
        self,
        argv: Sequence[str],
        *,
        timeout_seconds: float,
        input_bytes: bytes | None = None,
    ) -> SSHCommandResult:
        timeout = _bounded_timeout(timeout_seconds)
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                list(argv),
                stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self._environment,
                shell=False,
            )
        except FileNotFoundError:
            raise SSHTransportError(
                SSHTransportErrorCode.EXECUTABLE_NOT_FOUND,
                "The configured SSH executable was not found.",
            ) from None
        except OSError:
            raise SSHTransportError(
                SSHTransportErrorCode.SPAWN_FAILED,
                "The SSH client process could not be started.",
            ) from None

        stdout = bytearray()
        stderr = bytearray()
        state = _CaptureState()
        lock = threading.Lock()
        reader_threads = (
            _start_reader(process.stdout, stdout, state, lock, self._max_output_bytes),
            _start_reader(process.stderr, stderr, state, lock, self._max_output_bytes),
        )
        writer_thread = None if input_bytes is None else _start_writer(process.stdin, input_bytes, state, lock)
        deadline = started + timeout
        timed_out = False
        while True:
            with lock:
                output_limit_exceeded = state.limit_exceeded
            if output_limit_exceeded:
                _stop_process(process)
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                _stop_process(process)
                break
            try:
                process.wait(timeout=min(remaining, _WAIT_SLICE_SECONDS))
                break
            except subprocess.TimeoutExpired:
                continue

        io_threads = (*reader_threads, *((writer_thread,) if writer_thread is not None else ()))
        for thread in io_threads:
            thread.join(_TERMINATE_GRACE_SECONDS)
        if any(thread.is_alive() for thread in io_threads):
            _stop_process(process)
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
            for thread in io_threads:
                thread.join(_TERMINATE_GRACE_SECONDS)
        duration = max(0.0, time.monotonic() - started)

        with lock:
            output_limit_exceeded = state.limit_exceeded
            stream_failed = state.stream_failed
        if timed_out:
            raise SSHTransportError(SSHTransportErrorCode.TIMED_OUT, "The SSH operation timed out.")
        if output_limit_exceeded:
            raise SSHTransportError(
                SSHTransportErrorCode.OUTPUT_LIMIT_EXCEEDED,
                "The SSH operation exceeded the combined output limit.",
            )
        if stream_failed or any(thread.is_alive() for thread in io_threads):
            raise SSHTransportError(
                SSHTransportErrorCode.STREAM_FAILED,
                "The SSH process output streams could not be read safely.",
            )
        returncode = process.returncode
        if type(returncode) is not int:
            raise SSHTransportError(
                SSHTransportErrorCode.SPAWN_FAILED,
                "The SSH client process did not return an exit status.",
            )
        return SSHCommandResult(
            returncode=255 if returncode == 0xFFFFFFFF else returncode,
            stdout=bytes(stdout),
            stderr=bytes(stderr),
            duration_seconds=duration,
        )


def _validate_control_directory_path(value: str | os.PathLike[str]) -> Path:
    try:
        path = Path(value)
    except TypeError:
        raise TypeError("control_directory must be path-like") from None
    if not path.is_absolute():
        raise ValueError("control_directory must be an absolute path")
    return path


def _validate_executable(value: str | os.PathLike[str]) -> str:
    try:
        executable = os.fspath(value)
    except TypeError:
        raise TypeError("ssh_executable must be path-like") from None
    if not isinstance(executable, str) or not executable or "\x00" in executable:
        raise ValueError("ssh_executable must be a non-empty text path")
    return executable


def _bounded_integer(value: int, *, field: str, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{field} must be an integer in 1..{maximum}")
    return value


def _validate_tcp_port(value: int, *, field: str) -> int:
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError(f"{field} must be an integer in 1..65535")
    return value


def _validate_remote_socket(value: PurePosixPath) -> str:
    if not isinstance(value, PurePosixPath):
        raise TypeError("remote_socket must be a PurePosixPath")
    text = str(value)
    if (
        not value.is_absolute()
        or value == PurePosixPath("/")
        or ".." in value.parts
        or len(os.fsencode(text)) > 100
        or any(character in text for character in ("\x00", "\r", "\n"))
    ):
        raise ValueError("remote_socket must be a normalized bounded absolute POSIX path")
    return text


def _bounded_timeout(value: float) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
        or not 0 < float(value) <= MAX_COMMAND_TIMEOUT_SECONDS
    ):
        raise ValueError(f"timeout_seconds must be in 0..{MAX_COMMAND_TIMEOUT_SECONDS}")
    return float(value)


def _validate_input_bytes(value: bytes | None, *, maximum: int) -> bytes | None:
    if value is None:
        return None
    if not isinstance(value, bytes):
        raise TypeError("input_bytes must be bytes or None")
    if len(value) > maximum:
        raise ValueError(f"input_bytes must not exceed {maximum} bytes")
    return value


def _sanitize_environment(environ: Mapping[str, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in environ.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise TypeError("child environment keys and values must be strings")
        if not key.upper().startswith("ADS_BRIDGE_"):
            result[key] = value
    return result


def _quote_remote_argv(remote_argv: Sequence[str]) -> str:
    if isinstance(remote_argv, (str, bytes)):
        raise TypeError("remote_argv must be a sequence of text arguments")
    arguments = tuple(remote_argv)
    if not arguments or len(arguments) > _MAX_REMOTE_ARGUMENTS:
        raise ValueError(f"remote_argv must contain 1..{_MAX_REMOTE_ARGUMENTS} arguments")
    if any(not isinstance(argument, str) for argument in arguments):
        raise TypeError("remote_argv arguments must be strings")
    if not arguments[0] or any("\x00" in argument for argument in arguments):
        raise ValueError("remote_argv executable must be non-empty and arguments must omit NUL")
    command = shlex.join(arguments)
    if len(command.encode("utf-8")) > _MAX_REMOTE_COMMAND_BYTES:
        raise ValueError(f"quoted remote command must fit within {_MAX_REMOTE_COMMAND_BYTES} UTF-8 bytes")
    return command


def _require_private_control_directory(path: Path) -> None:
    try:
        metadata = path.lstat()
    except OSError:
        raise SSHTransportError(
            SSHTransportErrorCode.CONTROL_MASTER_FAILED,
            "The SSH control directory is unavailable.",
        ) from None
    file_attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_attribute = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if not stat.S_ISDIR(metadata.st_mode) or path.is_symlink() or bool(file_attributes & reparse_attribute):
        raise SSHTransportError(
            SSHTransportErrorCode.CONTROL_MASTER_FAILED,
            "The SSH control directory is not a private directory.",
        )
    getuid = getattr(os, "getuid", None)
    if getuid is not None and (metadata.st_uid != getuid() or stat.S_IMODE(metadata.st_mode) & 0o077):
        raise SSHTransportError(
            SSHTransportErrorCode.CONTROL_MASTER_FAILED,
            "The SSH control directory is not owned privately by this user.",
        )


def _start_reader(
    stream: IO[bytes] | None,
    destination: bytearray,
    state: _CaptureState,
    lock: threading.Lock,
    limit: int,
) -> threading.Thread:
    if stream is None:  # pragma: no cover - PIPE contract
        raise RuntimeError("SSH process output pipe is unavailable")

    def read_stream() -> None:
        try:
            while chunk := stream.read(_READ_CHUNK_BYTES):
                with lock:
                    remaining = limit - state.total_bytes
                    if len(chunk) > remaining:
                        destination.extend(chunk[: max(0, remaining)])
                        state.total_bytes = limit
                        state.limit_exceeded = True
                        return
                    destination.extend(chunk)
                    state.total_bytes += len(chunk)
        except (OSError, ValueError):
            with lock:
                state.stream_failed = True

    thread = threading.Thread(target=read_stream, name="ads-bridge-ssh-reader", daemon=True)
    thread.start()
    return thread


def _start_writer(
    stream: IO[bytes] | None,
    content: bytes,
    state: _CaptureState,
    lock: threading.Lock,
) -> threading.Thread:
    if stream is None:  # pragma: no cover - PIPE contract
        raise RuntimeError("SSH process input pipe is unavailable")

    def write_stream() -> None:
        offset = 0
        try:
            while offset < len(content):
                written = stream.write(content[offset : offset + _READ_CHUNK_BYTES])
                if written is None or written <= 0:
                    raise OSError("SSH process input pipe accepted no bytes")
                offset += written
            stream.flush()
        except BrokenPipeError:
            pass
        except (OSError, ValueError):
            with lock:
                state.stream_failed = True
        finally:
            try:
                stream.close()
            except (OSError, ValueError):
                with lock:
                    state.stream_failed = True

    thread = threading.Thread(target=write_stream, name="ads-bridge-ssh-writer", daemon=True)
    thread.start()
    return thread


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=_TERMINATE_GRACE_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        try:
            process.kill()
            process.wait(timeout=_TERMINATE_GRACE_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            pass


__all__ = [
    "DEFAULT_COMMAND_TIMEOUT_SECONDS",
    "DEFAULT_CONNECT_TIMEOUT_SECONDS",
    "DEFAULT_CONTROL_PERSIST_SECONDS",
    "DEFAULT_MAX_INPUT_BYTES",
    "DEFAULT_MAX_OUTPUT_BYTES",
    "MAX_COMMAND_TIMEOUT_SECONDS",
    "MAX_CONNECT_TIMEOUT_SECONDS",
    "MAX_CONTROL_PERSIST_SECONDS",
    "MAX_INPUT_BYTES",
    "MAX_OUTPUT_BYTES",
    "LOOPBACK_IPV4",
    "SSHCommandResult",
    "SSHRunner",
    "SSHTransportError",
    "SSHTransportErrorCode",
]
