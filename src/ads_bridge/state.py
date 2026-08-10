"""Private atomic runtime state and fail-closed local/remote identity checks."""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import stat
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Final
from uuid import UUID

from ads_bridge.config import BridgeProfile
from ads_bridge.reports import HealthReport, HealthState
from ads_bridge.ssh import LOOPBACK_IPV4, SSHCommandResult, SSHRunner, SSHTransportError

STATE_SCHEMA: Final = "ads-bridge-state/1"
MAX_STATE_BYTES: Final = 64 * 1024
_CLIENT_ID_PATTERN: Final = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_PROFILE_SCOPE_PATTERN: Final = re.compile(r"[a-z0-9_]{1,32}-[0-9a-f]{12}")
_DIGEST_PATTERN: Final = re.compile(r"[0-9a-f]{64}")
_RELEASE_ID_PATTERN: Final = re.compile(r"sha256-[0-9a-f]{24}")
_LOCAL_CONNECT_TIMEOUT_SECONDS: Final = 0.5
_MAX_PROCESS_ID: Final = 2**63 - 1


class StateErrorCode(StrEnum):
    """Stable state persistence and identity-validation failure categories."""

    INVALID_STATE = "invalid_state"
    UNSAFE_STATE_PATH = "unsafe_state_path"
    STATE_IO_FAILED = "state_io_failed"
    LOCAL_IDENTITY_FAILED = "local_identity_failed"
    REMOTE_IDENTITY_FAILED = "remote_identity_failed"


class StateError(RuntimeError):
    """A state operation failed without exposing machine paths or SSH output."""

    def __init__(self, code: StateErrorCode, message: str) -> None:
        """Initialize a bounded state error with a stable code."""

        if not isinstance(code, StateErrorCode):
            raise TypeError("code must be a StateErrorCode")
        safe_message = message[:256]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class RuntimeStateStatus(StrEnum):
    """Observed relationship between persisted state and live identities."""

    ABSENT = "absent"
    CURRENT = "current"
    STALE_CONTROL_MASTER = "stale_control_master"
    STALE_MASTER_PID = "stale_master_pid"
    STALE_LOCAL_PORT = "stale_local_port"
    STALE_REMOTE_PROCESS = "stale_remote_process"
    REMOTE_UNAVAILABLE = "remote_unavailable"


@dataclass(frozen=True)
class RemoteProcessIdentity:
    """Stable Linux process identity resistant to ordinary PID reuse."""

    process_id: int
    user_id: int
    start_time_ticks: int

    def __post_init__(self) -> None:
        """Validate bounded PID, UID, and /proc start-time values."""

        if type(self.process_id) is not int or not 1 <= self.process_id <= _MAX_PROCESS_ID:
            raise ValueError("remote process_id must be a positive bounded integer")
        if type(self.user_id) is not int or not 0 <= self.user_id <= _MAX_PROCESS_ID:
            raise ValueError("remote user_id must be a non-negative bounded integer")
        if type(self.start_time_ticks) is not int or not 0 <= self.start_time_ticks <= _MAX_PROCESS_ID:
            raise ValueError("remote start_time_ticks must be a non-negative bounded integer")


@dataclass(frozen=True)
class BridgeRuntimeState:
    """Exact local tunnel, remote process, Addon instance, and release identity."""

    profile_scope: str
    client_id: str
    control_path: Path
    master_process_id: int
    local_port: int
    remote_port: int | None
    remote_socket: PurePosixPath | None
    remote_process: RemoteProcessIdentity
    server_instance_id: str
    server_started_at: str
    release_root: PurePosixPath
    bundle_sha256: str

    def __post_init__(self) -> None:
        """Reject ambiguous or unbounded state before persistence."""

        if not isinstance(self.profile_scope, str) or not _PROFILE_SCOPE_PATTERN.fullmatch(self.profile_scope):
            raise ValueError("state profile_scope is invalid")
        _validate_client_id(self.client_id)
        if not isinstance(self.control_path, Path) or not self.control_path.is_absolute():
            raise ValueError("state control_path must be an absolute local path")
        if ".." in self.control_path.parts or self.control_path == Path(self.control_path.anchor):
            raise ValueError("state control_path must be normalized and non-root")
        if type(self.master_process_id) is not int or not 1 <= self.master_process_id <= _MAX_PROCESS_ID:
            raise ValueError("state master_process_id must be a positive bounded integer")
        _validate_port(self.local_port, field="local_port")
        if (self.remote_port is None) is (self.remote_socket is None):
            raise ValueError("state requires exactly one remote_port or remote_socket")
        if self.remote_port is not None:
            _validate_port(self.remote_port, field="remote_port")
        if self.remote_socket is not None:
            _validate_remote_socket(self.remote_socket)
        if not isinstance(self.remote_process, RemoteProcessIdentity):
            raise TypeError("state remote_process must be a RemoteProcessIdentity")
        _validate_uuid(self.server_instance_id)
        _validate_timestamp(self.server_started_at)
        if not isinstance(self.release_root, PurePosixPath) or not self.release_root.is_absolute():
            raise ValueError("state release_root must be an absolute POSIX path")
        if self.release_root == PurePosixPath("/") or ".." in self.release_root.parts:
            raise ValueError("state release_root must be normalized and non-root")
        if not isinstance(self.bundle_sha256, str) or not _DIGEST_PATTERN.fullmatch(self.bundle_sha256):
            raise ValueError("state bundle_sha256 must be a lowercase SHA-256 digest")
        if self.release_root.name != f"sha256-{self.bundle_sha256[:24]}":
            raise ValueError("state release_root does not match its bundle digest")

    def to_dict(self) -> dict[str, object]:
        """Return the exact JSON object persisted by ``StateStore``."""

        return {
            "schema": STATE_SCHEMA,
            "profile_scope": self.profile_scope,
            "client_id": self.client_id,
            "control_path": str(self.control_path),
            "master_process_id": self.master_process_id,
            "local_port": self.local_port,
            "remote_port": self.remote_port,
            "remote_socket": None if self.remote_socket is None else str(self.remote_socket),
            "remote_process": {
                "pid": self.remote_process.process_id,
                "uid": self.remote_process.user_id,
                "start_time_ticks": self.remote_process.start_time_ticks,
            },
            "server": {
                "instance_id": self.server_instance_id,
                "started_at": self.server_started_at,
            },
            "release": {
                "root": str(self.release_root),
                "bundle_sha256": self.bundle_sha256,
            },
        }

    @classmethod
    def from_dict(cls, value: object) -> BridgeRuntimeState:
        """Decode an exact untrusted state object."""

        if not isinstance(value, Mapping) or set(value) != {
            "schema",
            "profile_scope",
            "client_id",
            "control_path",
            "master_process_id",
            "local_port",
            "remote_port",
            "remote_socket",
            "remote_process",
            "server",
            "release",
        }:
            raise ValueError("state fields do not match the schema")
        if value["schema"] != STATE_SCHEMA:
            raise ValueError("state schema is unsupported")
        remote_process = value["remote_process"]
        server = value["server"]
        release = value["release"]
        if not isinstance(remote_process, Mapping) or set(remote_process) != {"pid", "uid", "start_time_ticks"}:
            raise ValueError("state remote_process fields do not match the schema")
        if not isinstance(server, Mapping) or set(server) != {"instance_id", "started_at"}:
            raise ValueError("state server fields do not match the schema")
        if not isinstance(release, Mapping) or set(release) != {"root", "bundle_sha256"}:
            raise ValueError("state release fields do not match the schema")
        string_fields = (
            value["profile_scope"],
            value["client_id"],
            value["control_path"],
            server["instance_id"],
            server["started_at"],
            release["root"],
            release["bundle_sha256"],
        )
        if any(not isinstance(field, str) for field in string_fields):
            raise ValueError("state string fields are invalid")
        return cls(
            profile_scope=value["profile_scope"],
            client_id=value["client_id"],
            control_path=Path(value["control_path"]),
            master_process_id=_require_int(value["master_process_id"], field="master_process_id", minimum=1),
            local_port=_require_int(value["local_port"], field="local_port", minimum=1),
            remote_port=(
                None
                if value["remote_port"] is None
                else _require_int(value["remote_port"], field="remote_port", minimum=1)
            ),
            remote_socket=(
                None
                if value["remote_socket"] is None
                else PurePosixPath(_require_string(value["remote_socket"], field="remote_socket"))
            ),
            remote_process=RemoteProcessIdentity(
                process_id=_require_int(remote_process["pid"], field="remote_process.pid", minimum=1),
                user_id=_require_int(remote_process["uid"], field="remote_process.uid", minimum=0),
                start_time_ticks=_require_int(
                    remote_process["start_time_ticks"],
                    field="remote_process.start_time_ticks",
                    minimum=0,
                ),
            ),
            server_instance_id=server["instance_id"],
            server_started_at=server["started_at"],
            release_root=PurePosixPath(release["root"]),
            bundle_sha256=release["bundle_sha256"],
        )


@dataclass(frozen=True)
class StateLayout:
    """Profile/client-isolated local paths for one runtime state file."""

    state_root: Path
    profiles_root: Path
    profile_root: Path
    clients_root: Path
    client_root: Path
    state_file: Path
    profile_scope: str
    client_id: str


@dataclass(frozen=True)
class RuntimeStateInspection:
    """One non-destructive state identity inspection result."""

    status: RuntimeStateStatus
    state: BridgeRuntimeState | None

    def __post_init__(self) -> None:
        """Require state for every status except absent."""

        if not isinstance(self.status, RuntimeStateStatus):
            raise TypeError("inspection status must be a RuntimeStateStatus")
        if self.status is RuntimeStateStatus.ABSENT:
            if self.state is not None:
                raise ValueError("absent inspection cannot contain state")
        elif not isinstance(self.state, BridgeRuntimeState):
            raise ValueError("non-absent inspection must contain state")


class StateStore:
    """Read, atomically replace, and explicitly clear one private state file."""

    def __init__(self, profile: BridgeProfile, *, client_id: str, state_root: str | os.PathLike[str]) -> None:
        """Build the isolated layout without creating any local filesystem nodes."""

        if not isinstance(profile, BridgeProfile):
            raise TypeError("profile must be a BridgeProfile")
        _validate_client_id(client_id)
        root = _validate_state_root(state_root)
        profiles_root = root / "profiles"
        profile_root = profiles_root / profile.scope_key
        clients_root = profile_root / "clients"
        client_root = clients_root / client_id
        self._profile = profile
        self._layout = StateLayout(
            state_root=root,
            profiles_root=profiles_root,
            profile_root=profile_root,
            clients_root=clients_root,
            client_root=client_root,
            state_file=client_root / "state.json",
            profile_scope=profile.scope_key,
            client_id=client_id,
        )

    @property
    def profile(self) -> BridgeProfile:
        """Return the validated profile that owns this state layout."""

        return self._profile

    @property
    def layout(self) -> StateLayout:
        """Return the deterministic profile/client-isolated local layout."""

        return self._layout

    def load(self) -> BridgeRuntimeState | None:
        """Read and strictly decode state without repairing unsafe nodes."""

        if not self._validate_existing_directory_chain():
            return None
        path = self._layout.state_file
        if not os.path.lexists(path):
            return None
        metadata = _require_private_file(path)
        if metadata.st_size > MAX_STATE_BYTES:
            raise StateError(StateErrorCode.INVALID_STATE, "The runtime state file exceeds its byte limit.")
        raw = _read_state_bytes(path, expected_metadata=metadata)
        try:
            decoded = json.loads(
                raw.decode("utf-8", errors="strict"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_json_constant,
            )
            state = BridgeRuntimeState.from_dict(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            raise StateError(StateErrorCode.INVALID_STATE, "The runtime state file is invalid.") from None
        self._validate_state_identity(state)
        return state

    def save(self, state: BridgeRuntimeState) -> None:
        """Atomically create or replace this exact validated state file."""

        if not isinstance(state, BridgeRuntimeState):
            raise TypeError("state must be a BridgeRuntimeState")
        self._validate_state_identity(state)
        self._ensure_directory_chain()
        if os.path.lexists(self._layout.state_file):
            _require_private_file(self._layout.state_file)
        content = _canonical_state_json(state)
        temporary = self._layout.client_root / f".state-{secrets.token_hex(8)}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor: int | None = None
        try:
            descriptor = os.open(temporary, flags, 0o600)
            os.chmod(temporary, 0o600)
            view = memoryview(content)
            written = 0
            while written < len(view):
                count = os.write(descriptor, view[written:])
                if count <= 0:
                    raise OSError("state write accepted no bytes")
                written += count
            os.fsync(descriptor)
            os.close(descriptor)
            descriptor = None
            os.replace(temporary, self._layout.state_file)
            os.chmod(self._layout.state_file, 0o600)
        except OSError:
            raise StateError(
                StateErrorCode.STATE_IO_FAILED, "The runtime state file could not be saved atomically."
            ) from None
        finally:
            if descriptor is not None:
                with suppress(OSError):
                    os.close(descriptor)
            if os.path.lexists(temporary):
                with suppress(OSError):
                    temporary.unlink()
        _require_private_file(self._layout.state_file)

    def clear(self) -> bool:
        """Delete only this exact known-safe state file; leave all directories intact."""

        if not self._validate_existing_directory_chain() or not os.path.lexists(self._layout.state_file):
            return False
        _require_private_file(self._layout.state_file)
        try:
            self._layout.state_file.unlink()
        except OSError:
            raise StateError(StateErrorCode.STATE_IO_FAILED, "The runtime state file could not be cleared.") from None
        return True

    def _validate_state_identity(self, state: BridgeRuntimeState) -> None:
        layout = self._layout
        expected_release = (
            self._profile.remote_root
            / "profiles"
            / layout.profile_scope
            / "clients"
            / layout.client_id
            / "releases"
            / f"sha256-{state.bundle_sha256[:24]}"
        )
        if (
            state.profile_scope != layout.profile_scope
            or state.client_id != layout.client_id
            or state.release_root != expected_release
            or state.local_port != self._profile.local_port
            or state.remote_socket != self._profile.remote_socket
            or state.remote_port != (None if self._profile.remote_socket is not None else self._profile.remote_port)
        ):
            raise StateError(
                StateErrorCode.INVALID_STATE, "The runtime state identity does not match its profile/client."
            )

    def _validate_existing_directory_chain(self) -> bool:
        for directory in (
            self._layout.state_root,
            self._layout.profiles_root,
            self._layout.profile_root,
            self._layout.clients_root,
            self._layout.client_root,
        ):
            if not os.path.lexists(directory):
                return False
            _require_private_directory(directory)
        return True

    def _ensure_directory_chain(self) -> None:
        parent = self._layout.state_root.parent
        if not parent.is_dir():
            raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "The state root parent directory is unavailable.")
        for directory in (
            self._layout.state_root,
            self._layout.profiles_root,
            self._layout.profile_root,
            self._layout.clients_root,
            self._layout.client_root,
        ):
            if not os.path.lexists(directory):
                try:
                    directory.mkdir(mode=0o700)
                    os.chmod(directory, 0o700)
                except OSError:
                    raise StateError(
                        StateErrorCode.STATE_IO_FAILED, "A private state directory could not be created."
                    ) from None
            _require_private_directory(directory)


class RuntimeStateInspector:
    """Capture and inspect runtime state without cleaning any stale resource."""

    def __init__(self, store: StateStore, runner: SSHRunner) -> None:
        """Bind one state store to the exact profile-isolated SSH runner."""

        if not isinstance(store, StateStore):
            raise TypeError("store must be a StateStore")
        if not isinstance(runner, SSHRunner):
            raise TypeError("runner must be an SSHRunner")
        if (
            store.profile.scope_key != runner.profile.scope_key
            or store.profile.ssh_target != runner.profile.ssh_target
            or store.profile.remote_user != runner.profile.remote_user
        ):
            raise ValueError("store and runner profiles must have the same SSH identity")
        local_port = store.profile.local_port
        remote_socket = store.profile.remote_socket
        remote_port = None if remote_socket is not None else store.profile.remote_port
        if local_port is None or (remote_socket is None and remote_port is None):
            raise ValueError("profile local_port and one remote destination are required for runtime state")
        self._store = store
        self._runner = runner
        self._local_port = local_port
        self._remote_port = remote_port
        self._remote_socket = remote_socket

    def capture_and_save(
        self,
        health: HealthReport,
        *,
        release_root: PurePosixPath,
        bundle_sha256: str,
    ) -> BridgeRuntimeState:
        """Cross-check live identities, then atomically persist one ready state."""

        if not isinstance(health, HealthReport):
            raise TypeError("health must be a HealthReport")
        if health.state is not HealthState.READY or not health.is_pde_app or health.user_id is None:
            raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, "Health is not a ready identified ADS PDE process.")
        try:
            master_process_id = self._runner.master_process_id()
        except SSHTransportError:
            raise StateError(StateErrorCode.LOCAL_IDENTITY_FAILED, "The SSH master identity is unavailable.") from None
        if master_process_id is None or not _local_port_reachable(self._local_port):
            raise StateError(
                StateErrorCode.LOCAL_IDENTITY_FAILED, "The SSH master or local forwarding listener is unavailable."
            )
        try:
            remote_process = _read_remote_process_identity(self._runner, health.process_id)
        except SSHTransportError:
            raise StateError(
                StateErrorCode.REMOTE_IDENTITY_FAILED, "The remote process identity is unavailable."
            ) from None
        if (
            remote_process is None
            or remote_process.process_id != health.process_id
            or remote_process.user_id != health.user_id
        ):
            raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, "Health and remote process identity do not match.")
        state = BridgeRuntimeState(
            profile_scope=self._store.layout.profile_scope,
            client_id=self._store.layout.client_id,
            control_path=self._runner.control_path,
            master_process_id=master_process_id,
            local_port=self._local_port,
            remote_port=self._remote_port,
            remote_socket=self._remote_socket,
            remote_process=remote_process,
            server_instance_id=health.server_instance_id,
            server_started_at=health.started_at,
            release_root=release_root,
            bundle_sha256=bundle_sha256,
        )
        self._store.save(state)
        return state

    def inspect(self) -> RuntimeStateInspection:
        """Compare persisted state to master PID, port, and remote process identity."""

        state = self._store.load()
        if state is None:
            return RuntimeStateInspection(RuntimeStateStatus.ABSENT, None)
        if state.control_path != self._runner.control_path:
            return RuntimeStateInspection(RuntimeStateStatus.STALE_CONTROL_MASTER, state)
        try:
            master_process_id = self._runner.master_process_id()
        except SSHTransportError:
            return RuntimeStateInspection(RuntimeStateStatus.STALE_CONTROL_MASTER, state)
        if master_process_id is None:
            return RuntimeStateInspection(RuntimeStateStatus.STALE_CONTROL_MASTER, state)
        if master_process_id != state.master_process_id:
            return RuntimeStateInspection(RuntimeStateStatus.STALE_MASTER_PID, state)
        if not _local_port_reachable(state.local_port):
            return RuntimeStateInspection(RuntimeStateStatus.STALE_LOCAL_PORT, state)
        try:
            remote_process = _read_remote_process_identity(self._runner, state.remote_process.process_id)
        except SSHTransportError:
            return RuntimeStateInspection(RuntimeStateStatus.REMOTE_UNAVAILABLE, state)
        except StateError:
            return RuntimeStateInspection(RuntimeStateStatus.STALE_REMOTE_PROCESS, state)
        if remote_process != state.remote_process:
            return RuntimeStateInspection(RuntimeStateStatus.STALE_REMOTE_PROCESS, state)
        return RuntimeStateInspection(RuntimeStateStatus.CURRENT, state)


class _DuplicateStateKeyError(ValueError):
    pass


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    decoded: dict[str, object] = {}
    for key, value in pairs:
        if key in decoded:
            raise _DuplicateStateKeyError("duplicate state key")
        decoded[key] = value
    return decoded


def _reject_json_constant(_value: str) -> None:
    raise ValueError("non-finite JSON constant")


def _canonical_state_json(state: BridgeRuntimeState) -> bytes:
    content = (
        json.dumps(state.to_dict(), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    if len(content) > MAX_STATE_BYTES:
        raise StateError(StateErrorCode.INVALID_STATE, "The runtime state exceeds its byte limit.")
    return content


def _validate_state_root(value: str | os.PathLike[str]) -> Path:
    try:
        path = Path(value)
    except TypeError:
        raise TypeError("state_root must be a local filesystem path") from None
    if not path.is_absolute() or ".." in path.parts or path == Path(path.anchor):
        raise ValueError("state_root must be an absolute normalized non-root path")
    return path


def _validate_client_id(value: str) -> None:
    if not isinstance(value, str) or not _CLIENT_ID_PATTERN.fullmatch(value):
        raise ValueError("client_id must use 1..64 lowercase letters, digits, underscores, or hyphens")


def _validate_port(value: int, *, field: str) -> None:
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError(f"{field} must be an integer in 1..65535")


def _require_int(value: object, *, field: str, minimum: int) -> int:
    if type(value) is not int or not minimum <= value <= _MAX_PROCESS_ID:
        raise ValueError(f"state {field} must be a bounded integer")
    return value


def _require_string(value: object, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"state {field} must be a string")
    return value


def _validate_remote_socket(value: PurePosixPath) -> None:
    if not isinstance(value, PurePosixPath):
        raise TypeError("state remote_socket must be a PurePosixPath")
    if (
        not value.is_absolute()
        or value == PurePosixPath("/")
        or ".." in value.parts
        or len(str(value).encode("utf-8")) > 100
    ):
        raise ValueError("state remote_socket must be a normalized bounded absolute POSIX path")


def _validate_uuid(value: str) -> None:
    if not isinstance(value, str):
        raise TypeError("state server_instance_id must be a string")
    try:
        parsed = UUID(value)
    except ValueError:
        raise ValueError("state server_instance_id must be a canonical UUID") from None
    if str(parsed) != value:
        raise ValueError("state server_instance_id must be a canonical UUID")


def _validate_timestamp(value: str) -> None:
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        raise ValueError("state server_started_at must be a bounded timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("state server_started_at must be an ISO-8601 timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("state server_started_at must include a timezone offset")


def _is_reparse(metadata: os.stat_result) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_attribute = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(attributes & reparse_attribute)


def _require_private_directory(path: Path) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "A state directory is unavailable.") from None
    if not stat.S_ISDIR(metadata.st_mode) or path.is_symlink() or _is_reparse(metadata):
        raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "A state path is not a real private directory.")
    getuid = getattr(os, "getuid", None)
    if getuid is not None and (metadata.st_uid != getuid() or stat.S_IMODE(metadata.st_mode) != 0o700):
        raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "A state directory is not owned with mode 0700.")
    return metadata


def _require_private_file(path: Path) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "The runtime state file is unavailable.") from None
    if not stat.S_ISREG(metadata.st_mode) or path.is_symlink() or _is_reparse(metadata):
        raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "The runtime state path is not a real private file.")
    getuid = getattr(os, "getuid", None)
    if getuid is not None and (metadata.st_uid != getuid() or stat.S_IMODE(metadata.st_mode) != 0o600):
        raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "The runtime state file is not owned with mode 0600.")
    return metadata


def _read_state_bytes(path: Path, *, expected_metadata: os.stat_result) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    try:
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_dev != expected_metadata.st_dev
            or opened.st_ino != expected_metadata.st_ino
            or opened.st_size != expected_metadata.st_size
        ):
            raise StateError(StateErrorCode.INVALID_STATE, "The runtime state file changed while being opened.")
        getuid = getattr(os, "getuid", None)
        if getuid is not None and (opened.st_uid != getuid() or stat.S_IMODE(opened.st_mode) != 0o600):
            raise StateError(StateErrorCode.UNSAFE_STATE_PATH, "The runtime state file is not owned with mode 0600.")
        content = bytearray()
        while chunk := os.read(descriptor, min(64 * 1024, MAX_STATE_BYTES + 1 - len(content))):
            content.extend(chunk)
            if len(content) > MAX_STATE_BYTES:
                raise StateError(StateErrorCode.INVALID_STATE, "The runtime state file exceeds its byte limit.")
    except StateError:
        raise
    except OSError:
        raise StateError(StateErrorCode.STATE_IO_FAILED, "The runtime state file could not be read.") from None
    finally:
        if descriptor is not None:
            with suppress(OSError):
                os.close(descriptor)
    if len(content) != expected_metadata.st_size:
        raise StateError(StateErrorCode.INVALID_STATE, "The runtime state file changed while being read.")
    return bytes(content)


def _local_port_reachable(port: int) -> bool:
    try:
        with socket.create_connection((LOOPBACK_IPV4, port), timeout=_LOCAL_CONNECT_TIMEOUT_SECONDS):
            return True
    except OSError:
        return False


def _require_successful_ascii_integer(result: SSHCommandResult, *, field: str) -> int:
    if not result.succeeded:
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, f"Remote {field} is unavailable.")
    try:
        text = result.stdout.decode("ascii", errors="strict").strip()
        value = int(text)
    except (UnicodeDecodeError, ValueError):
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, f"Remote {field} is malformed.") from None
    if not text.isdecimal() or not 0 <= value <= _MAX_PROCESS_ID:
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, f"Remote {field} is malformed.")
    return value


def _read_remote_process_identity(runner: SSHRunner, process_id: int) -> RemoteProcessIdentity | None:
    _require_int(process_id, field="remote_process.pid", minimum=1)
    session_uid = _require_successful_ascii_integer(runner.run(("id", "-u")), field="session UID")
    proc_path = f"/proc/{process_id}"
    uid_result = runner.run(("stat", "-c", "%u", "--", proc_path))
    if not uid_result.succeeded:
        return None
    process_uid = _require_successful_ascii_integer(uid_result, field="process UID")
    if process_uid != session_uid:
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, "The remote process is owned by another UID.")
    stat_result = runner.run(("cat", "--", f"{proc_path}/stat"))
    if not stat_result.succeeded:
        return None
    start_time_ticks = _decode_proc_start_time(stat_result.stdout, expected_pid=process_id)
    return RemoteProcessIdentity(process_id=process_id, user_id=process_uid, start_time_ticks=start_time_ticks)


def _decode_proc_start_time(raw: bytes, *, expected_pid: int) -> int:
    prefix = f"{expected_pid} (".encode("ascii")
    if not raw.startswith(prefix) or len(raw) > 16 * 1024:
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, "The remote process stat response is malformed.")
    closing = raw.rfind(b") ")
    if closing < len(prefix):
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, "The remote process stat response is malformed.")
    fields = raw[closing + 2 :].strip().split()
    if len(fields) < 20:
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, "The remote process stat response is malformed.")
    try:
        start_time_ticks = int(fields[19].decode("ascii", errors="strict"))
    except (UnicodeDecodeError, ValueError):
        raise StateError(
            StateErrorCode.REMOTE_IDENTITY_FAILED, "The remote process stat response is malformed."
        ) from None
    if not 0 <= start_time_ticks <= _MAX_PROCESS_ID:
        raise StateError(StateErrorCode.REMOTE_IDENTITY_FAILED, "The remote process stat response is malformed.")
    return start_time_ticks


__all__ = [
    "MAX_STATE_BYTES",
    "STATE_SCHEMA",
    "BridgeRuntimeState",
    "RemoteProcessIdentity",
    "RuntimeStateInspection",
    "RuntimeStateInspector",
    "RuntimeStateStatus",
    "StateError",
    "StateErrorCode",
    "StateLayout",
    "StateStore",
]
