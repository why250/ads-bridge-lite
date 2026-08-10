"""High-level M2 deployment, forwarding, state, and health orchestration."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Final, cast

from ads_bridge._json import JSONValue, copy_json_object
from ads_bridge.client import EndpointUnavailableError, ForwardedAdsClient, ResponseProtocolError
from ads_bridge.config import BridgeProfile
from ads_bridge.deployment import (
    DeploymentError,
    DeploymentLayout,
    DeploymentManager,
    DeploymentResult,
    build_deployment_bundle,
)
from ads_bridge.forwarding import ForwardingError, LocalPortForward
from ads_bridge.reports import HealthReport
from ads_bridge.ssh import SSHRunner, SSHTransportError
from ads_bridge.state import RuntimeStateInspector, RuntimeStateStatus, StateError, StateStore

LIFECYCLE_SCHEMA: Final = "ads-bridge-lifecycle/1"
DEFAULT_CLIENT_ID: Final = "default"
_MASTER_CLOSE_TIMEOUT_SECONDS: Final = 5.0
_MASTER_CLOSE_POLL_SECONDS: Final = 0.02


class LifecycleErrorCode(StrEnum):
    """Stable orchestration failure categories exposed by the M2 CLI."""

    INVALID_CONFIGURATION = "invalid_configuration"
    DEPLOYMENT_FAILED = "deployment_failed"
    FORWARDING_FAILED = "forwarding_failed"
    ADDON_UNAVAILABLE = "addon_unavailable"
    INVALID_HEALTH = "invalid_health"
    STATE_FAILED = "state_failed"
    STALE_STATE = "stale_state"
    STOP_FAILED = "stop_failed"
    CLEANUP_FAILED = "cleanup_failed"


class LifecycleError(RuntimeError):
    """A lifecycle transition failed without retaining secrets or diagnostics."""

    def __init__(self, code: LifecycleErrorCode, message: str) -> None:
        """Initialize one bounded stable lifecycle error."""

        if not isinstance(code, LifecycleErrorCode):
            raise TypeError("code must be a LifecycleErrorCode")
        safe_message = message[:256]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class LifecycleState(StrEnum):
    """Successful lifecycle and diagnostic outcomes."""

    INITIALIZED = "initialized"
    STARTED = "started"
    ALREADY_STARTED = "already_started"
    STOPPED = "stopped"
    ALREADY_STOPPED = "already_stopped"
    RESTARTED = "restarted"
    CURRENT = "current"
    ABSENT = "absent"
    PROFILE = "profile"


@dataclass(frozen=True)
class LifecycleReport:
    """Exact JSON-ready successful lifecycle result."""

    command: str
    state: LifecycleState
    profile_scope: str
    client_id: str
    details: Mapping[str, JSONValue]

    def __post_init__(self) -> None:
        """Freeze one bounded detail object and stable identity."""

        if self.command not in {"init", "start", "stop", "restart", "status", "profile"}:
            raise ValueError("lifecycle command is invalid")
        if not isinstance(self.state, LifecycleState):
            raise TypeError("lifecycle state must be a LifecycleState")
        if not isinstance(self.profile_scope, str) or not self.profile_scope:
            raise ValueError("lifecycle profile_scope is invalid")
        if not isinstance(self.client_id, str) or not self.client_id:
            raise ValueError("lifecycle client_id is invalid")
        copied = copy_json_object(self.details, path="lifecycle.details", max_nesting=6, max_string_codepoints=4_096)
        object.__setattr__(self, "details", MappingProxyType(copied))

    def to_dict(self) -> dict[str, JSONValue]:
        """Return the exact successful lifecycle response schema."""

        return {
            "schema": LIFECYCLE_SCHEMA,
            "ok": True,
            "command": self.command,
            "state": self.state.value,
            "profile_scope": self.profile_scope,
            "client_id": self.client_id,
            "details": dict(self.details),
            "error": None,
        }


class LifecycleManager:
    """Compose profile, SSH, deployment, forwarding, state, and health."""

    def __init__(
        self,
        profile: BridgeProfile,
        *,
        client_id: str,
        control_directory: str | os.PathLike[str],
        state_root: str | os.PathLike[str],
        source_directory: str | os.PathLike[str],
        ssh_executable: str | os.PathLike[str] = "ssh",
    ) -> None:
        """Construct all components without local writes, SSH, or endpoint access."""

        if not isinstance(profile, BridgeProfile):
            raise TypeError("profile must be a BridgeProfile")
        self._profile = profile
        self._client_id = client_id
        self._control_directory = Path(control_directory)
        self._state_root = Path(state_root)
        self._source_directory = Path(source_directory)
        self._runner = SSHRunner.from_profile(
            profile,
            control_directory=self._control_directory,
            ssh_executable=ssh_executable,
            control_persist_seconds=None,
        )
        self._store = StateStore(profile, client_id=client_id, state_root=self._state_root)

    @property
    def profile(self) -> BridgeProfile:
        """Return the validated lifecycle profile."""

        return self._profile

    @property
    def runner(self) -> SSHRunner:
        """Return the exact profile-isolated runner used by this manager."""

        return self._runner

    @property
    def store(self) -> StateStore:
        """Return the exact profile/client-isolated state store."""

        return self._store

    def profile_report(self) -> LifecycleReport:
        """Return resolved non-secret profile fields without side effects."""

        profile = self._profile
        details: dict[str, JSONValue] = {
            "name": profile.name,
            "ssh_target": profile.ssh_target,
            "remote_user": profile.remote_user,
            "jump_host": profile.jump_host,
            "jump_user": profile.jump_user,
            "remote_root": str(profile.remote_root),
            "remote_socket": None if profile.remote_socket is None else str(profile.remote_socket),
            "remote_port": profile.remote_port,
            "local_port": profile.local_port,
            "ads_install_root": None if profile.ads_install_root is None else str(profile.ads_install_root),
            "test_workspace": None if profile.test_workspace is None else str(profile.test_workspace),
            "config_source": profile.config.source.value,
        }
        return self._report("profile", LifecycleState.PROFILE, details)

    def initialize(self) -> LifecycleReport:
        """Create private local roots and create or reuse the immutable remote release."""

        self._ensure_local_directories()
        master_was_absent = self._master_was_absent()
        try:
            master = self._runner.ensure_master()
            if not master.succeeded:
                raise LifecycleError(LifecycleErrorCode.DEPLOYMENT_FAILED, "The SSH master could not be initialized.")
            deployment = self._deploy()
        except LifecycleError as error:
            if master_was_absent and not self._close_owned_master():
                raise LifecycleError(
                    LifecycleErrorCode.CLEANUP_FAILED,
                    "The bridge initialization failed and its owned SSH master could not be closed.",
                ) from error
            raise
        except (SSHTransportError, DeploymentError) as error:
            if master_was_absent and not self._close_owned_master():
                raise LifecycleError(
                    LifecycleErrorCode.CLEANUP_FAILED,
                    "The bridge initialization failed and its owned SSH master could not be closed.",
                ) from error
            raise LifecycleError(
                LifecycleErrorCode.DEPLOYMENT_FAILED, "The bridge release could not be initialized."
            ) from error
        if master_was_absent and not self._close_owned_master():
            raise LifecycleError(
                LifecycleErrorCode.CLEANUP_FAILED,
                "The initialized release is ready but its owned SSH master could not be closed.",
            )
        return self._deployment_report("init", LifecycleState.INITIALIZED, deployment)

    def start(self) -> LifecycleReport:
        """Deploy, start socket forwarding, verify health identity, and persist state."""

        self._require_remote_socket_profile()
        self._ensure_local_directories()
        inspector = RuntimeStateInspector(self._store, self._runner)
        try:
            existing = inspector.inspect()
        except StateError as error:
            raise LifecycleError(
                LifecycleErrorCode.STATE_FAILED, "Runtime state could not be inspected safely."
            ) from error
        if existing.status is RuntimeStateStatus.CURRENT:
            health = self._read_health()
            if existing.state is None or not _health_matches_state(health, existing.state):
                raise LifecycleError(
                    LifecycleErrorCode.STALE_STATE, "Persisted state does not match the current Addon health."
                )
            active_root = self._release_root_for_health(health, fallback=existing.state.release_root)
            return self._running_report("start", LifecycleState.ALREADY_STARTED, active_root, health)
        if existing.status is not RuntimeStateStatus.ABSENT:
            raise LifecycleError(
                LifecycleErrorCode.STALE_STATE, "Persisted runtime state is stale and was not cleaned automatically."
            )

        master_was_absent = self._master_was_absent()
        forwarding = LocalPortForward.from_profile(self._runner)
        started_forwarding = False
        try:
            master = self._runner.ensure_master()
            if not master.succeeded:
                raise LifecycleError(LifecycleErrorCode.FORWARDING_FAILED, "The SSH master could not be started.")
            deployment = self._deploy()
            forwarding.start()
            started_forwarding = True
            health = self._read_health()
            active_sha256 = health.runtime_release_sha256 or deployment.bundle_sha256
            active_root = self._release_root_for_health(health, fallback=deployment.release_root)
            state = inspector.capture_and_save(
                health,
                release_root=active_root,
                bundle_sha256=active_sha256,
            )
        except LifecycleError:
            self._cleanup_failed_start(forwarding, started=started_forwarding, close_master=master_was_absent)
            raise
        except (SSHTransportError, DeploymentError) as error:
            self._cleanup_failed_start(forwarding, started=started_forwarding, close_master=master_was_absent)
            raise LifecycleError(
                LifecycleErrorCode.DEPLOYMENT_FAILED, "The bridge release could not be prepared."
            ) from error
        except ForwardingError as error:
            self._cleanup_failed_start(forwarding, started=started_forwarding, close_master=master_was_absent)
            raise LifecycleError(
                LifecycleErrorCode.FORWARDING_FAILED, "The loopback forwarding could not be started."
            ) from error
        except StateError as error:
            self._cleanup_failed_start(forwarding, started=started_forwarding, close_master=master_was_absent)
            raise LifecycleError(
                LifecycleErrorCode.STATE_FAILED, "Runtime identity could not be persisted safely."
            ) from error
        return self._running_report("start", LifecycleState.STARTED, state.release_root, health)

    def status(self) -> LifecycleReport:
        """Inspect persisted identities and, when current, call fixed health."""

        self._require_remote_socket_profile()
        inspector = RuntimeStateInspector(self._store, self._runner)
        try:
            inspection = inspector.inspect()
        except StateError as error:
            raise LifecycleError(
                LifecycleErrorCode.STATE_FAILED, "Runtime state could not be inspected safely."
            ) from error
        if inspection.status is RuntimeStateStatus.ABSENT:
            return self._report("status", LifecycleState.ABSENT, {"identity_status": inspection.status.value})
        if inspection.status is not RuntimeStateStatus.CURRENT or inspection.state is None:
            raise LifecycleError(
                LifecycleErrorCode.STALE_STATE,
                f"Runtime state identity is {inspection.status.value} and was not cleaned automatically.",
            )
        health = self._read_health()
        if not _health_matches_state(health, inspection.state):
            raise LifecycleError(
                LifecycleErrorCode.STALE_STATE, "Current process identity does not match Addon health."
            )
        active_root = self._release_root_for_health(health, fallback=inspection.state.release_root)
        return self._running_report("status", LifecycleState.CURRENT, active_root, health)

    def stop(self) -> LifecycleReport:
        """Cancel only a fully current persisted forward, then clear its state."""

        self._require_remote_socket_profile()
        inspector = RuntimeStateInspector(self._store, self._runner)
        try:
            inspection = inspector.inspect()
        except StateError as error:
            raise LifecycleError(
                LifecycleErrorCode.STATE_FAILED, "Runtime state could not be inspected safely."
            ) from error
        if inspection.status is RuntimeStateStatus.ABSENT:
            return self._report("stop", LifecycleState.ALREADY_STOPPED, {})
        if inspection.status is not RuntimeStateStatus.CURRENT:
            raise LifecycleError(
                LifecycleErrorCode.STALE_STATE,
                f"Runtime state identity is {inspection.status.value} and was not cleaned automatically.",
            )
        forwarding = LocalPortForward.from_profile(self._runner)
        try:
            forwarding.cancel_registered()
            if not self._close_owned_master():
                raise LifecycleError(LifecycleErrorCode.STOP_FAILED, "The exact SSH master could not be closed.")
            if not self._store.clear():
                raise LifecycleError(LifecycleErrorCode.STOP_FAILED, "The exact runtime state could not be cleared.")
        except (ForwardingError, SSHTransportError, StateError) as error:
            raise LifecycleError(
                LifecycleErrorCode.STOP_FAILED, "The current runtime could not be stopped cleanly."
            ) from error
        return self._report("stop", LifecycleState.STOPPED, {})

    def restart(self) -> LifecycleReport:
        """Stop a current runtime if present, then perform a fresh start."""

        stopped = self.stop()
        started = self.start()
        details = dict(started.details)
        details["previous_state"] = stopped.state.value
        return self._report("restart", LifecycleState.RESTARTED, details)

    def _deploy(self) -> DeploymentResult:
        bundle = build_deployment_bundle(
            self._profile,
            client_id=self._client_id,
            source_directory=self._source_directory,
        )
        return DeploymentManager(self._runner).deploy(bundle)

    def _read_health(self) -> HealthReport:
        if self._profile.local_port is None:
            raise LifecycleError(LifecycleErrorCode.INVALID_CONFIGURATION, "Profile local_port is required.")
        try:
            result = ForwardedAdsClient(self._profile.local_port, timeout_seconds=5).call("health")
        except (EndpointUnavailableError, ResponseProtocolError):
            raise LifecycleError(
                LifecycleErrorCode.ADDON_UNAVAILABLE,
                "The deployed Addon is not loaded or its remote socket is unavailable.",
            ) from None
        if not result.ok or not isinstance(result.data, dict):
            raise LifecycleError(LifecycleErrorCode.INVALID_HEALTH, "The Addon health operation did not succeed.")
        try:
            return HealthReport.from_dict(cast(Mapping[str, object], result.data))
        except (TypeError, ValueError):
            raise LifecycleError(LifecycleErrorCode.INVALID_HEALTH, "The Addon health payload is invalid.") from None

    def _require_remote_socket_profile(self) -> None:
        if self._profile.local_port is None or self._profile.remote_socket is None:
            raise LifecycleError(
                LifecycleErrorCode.INVALID_CONFIGURATION,
                "Lifecycle start/status/stop requires profile local_port and remote_socket.",
            )

    def _master_was_absent(self) -> bool:
        """Return true only when the exact master was confidently absent."""

        try:
            return self._runner.master_process_id() is None and not os.path.lexists(self._runner.control_path)
        except SSHTransportError:
            return False

    def _cleanup_failed_start(self, forwarding: LocalPortForward, *, started: bool, close_master: bool) -> None:
        forwarding_cleanup_failed = False
        if started or forwarding.active:
            try:
                forwarding.stop()
            except ForwardingError:
                forwarding_cleanup_failed = True
        if close_master:
            if not self._close_owned_master():
                raise LifecycleError(
                    LifecycleErrorCode.CLEANUP_FAILED,
                    "A failed start left an owned SSH master that could not be closed.",
                )
            return
        if forwarding_cleanup_failed:
            raise LifecycleError(
                LifecycleErrorCode.CLEANUP_FAILED,
                "A failed start left an exact forwarding that could not be cancelled.",
            )

    def _close_owned_master(self) -> bool:
        try:
            if self._runner.master_process_id() is None:
                return not os.path.lexists(self._runner.control_path)
            if not self._runner.close_master():
                return False
        except SSHTransportError:
            return False
        deadline = time.monotonic() + _MASTER_CLOSE_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if not os.path.lexists(self._runner.control_path):
                return True
            time.sleep(min(_MASTER_CLOSE_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        return False

    def _ensure_local_directories(self) -> None:
        parents = {self._control_directory.parent, self._state_root.parent}
        for parent in sorted(parents, key=lambda path: len(path.parts)):
            _create_private_directory(parent)
        _create_private_directory(self._control_directory)
        _create_private_directory(self._state_root)

    def _deployment_report(self, command: str, state: LifecycleState, deployment: DeploymentResult) -> LifecycleReport:
        return self._report(
            command,
            state,
            {
                "deployment_state": deployment.state.value,
                "release_root": str(deployment.release_root),
                "bundle_sha256": deployment.bundle_sha256,
                "file_count": deployment.file_count,
            },
        )

    def _release_root_for_health(self, health: HealthReport, *, fallback: PurePosixPath) -> PurePosixPath:
        """Resolve a verified loader release without coupling tunnel state to activation."""

        release_sha256 = health.runtime_release_sha256
        if release_sha256 is None:
            return fallback
        if health.runtime_profile_scope != self._profile.scope_key or health.runtime_client_id != self._client_id:
            raise LifecycleError(
                LifecycleErrorCode.INVALID_HEALTH,
                "The Addon runtime identity does not match the selected profile and client.",
            )
        return DeploymentLayout.from_profile(
            self._profile,
            client_id=self._client_id,
            bundle_sha256=release_sha256,
        ).release_root

    def _running_report(
        self,
        command: str,
        state: LifecycleState,
        release_root: object,
        health: HealthReport,
    ) -> LifecycleReport:
        return self._report(
            command,
            state,
            {
                "release_root": str(release_root),
                "local_endpoint": f"127.0.0.1:{self._profile.local_port}",
                "remote_socket": None if self._profile.remote_socket is None else str(self._profile.remote_socket),
                "server_instance_id": health.server_instance_id,
                "process_id": health.process_id,
                "user_id": health.user_id,
                "health_state": health.state.value,
                "loader_version": health.runtime_loader_version,
                "active_release_sha256": health.runtime_release_sha256,
                "activation_generation": health.runtime_generation,
            },
        )

    def _report(self, command: str, state: LifecycleState, details: Mapping[str, JSONValue]) -> LifecycleReport:
        return LifecycleReport(
            command=command,
            state=state,
            profile_scope=self._profile.scope_key,
            client_id=self._client_id,
            details=details,
        )


def _health_matches_state(health: HealthReport, state: object) -> bool:
    from ads_bridge.state import BridgeRuntimeState

    if not isinstance(state, BridgeRuntimeState):
        return False
    return (
        health.server_instance_id == state.server_instance_id
        and health.started_at == state.server_started_at
        and health.process_id == state.remote_process.process_id
        and health.user_id == state.remote_process.user_id
        and (
            health.runtime_release_sha256 is None
            or (health.runtime_profile_scope == state.profile_scope and health.runtime_client_id == state.client_id)
        )
    )


def _create_private_directory(path: Path) -> None:
    if not path.is_absolute() or path == Path(path.anchor) or ".." in path.parts:
        raise LifecycleError(
            LifecycleErrorCode.INVALID_CONFIGURATION, "Local lifecycle directories must be absolute and non-root."
        )
    if not os.path.lexists(path):
        if not path.parent.is_dir():
            raise LifecycleError(
                LifecycleErrorCode.INVALID_CONFIGURATION, "A local lifecycle directory parent is unavailable."
            )
        try:
            path.mkdir(mode=0o700)
            os.chmod(path, 0o700)
        except OSError:
            raise LifecycleError(
                LifecycleErrorCode.STATE_FAILED, "A private local lifecycle directory could not be created."
            ) from None
    try:
        metadata = path.lstat()
    except OSError:
        raise LifecycleError(
            LifecycleErrorCode.STATE_FAILED, "A private local lifecycle directory is unavailable."
        ) from None
    attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_attribute = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if not stat.S_ISDIR(metadata.st_mode) or path.is_symlink() or bool(attributes & reparse_attribute):
        raise LifecycleError(LifecycleErrorCode.STATE_FAILED, "A local lifecycle path is not a real private directory.")
    getuid = getattr(os, "getuid", None)
    if getuid is not None and (metadata.st_uid != getuid() or stat.S_IMODE(metadata.st_mode) != 0o700):
        raise LifecycleError(
            LifecycleErrorCode.STATE_FAILED, "A local lifecycle directory is not owned with mode 0700."
        )


__all__ = [
    "DEFAULT_CLIENT_ID",
    "LIFECYCLE_SCHEMA",
    "LifecycleError",
    "LifecycleErrorCode",
    "LifecycleManager",
    "LifecycleReport",
    "LifecycleState",
]
