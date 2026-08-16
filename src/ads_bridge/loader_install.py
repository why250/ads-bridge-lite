"""Safe external installation and verification of the fixed ADS user Addon loader."""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Final, NoReturn, cast

from ads_bridge._json import JSONValue
from ads_bridge.config import BridgeProfile
from ads_bridge.loader_template import (
    ACTIVATION_STATE_SCHEMA,
    LOADER_CONFIG_SCHEMA,
    LOADER_MANIFEST_SCHEMA,
    LOADER_VERSION,
    STARTUP_STATE_SCHEMA,
)
from ads_bridge.ssh import SSHCommandResult, SSHRunner

LOADER_INSTALL_SCHEMA: Final = "ads-bridge-loader-install/1"
ADDON_NAME: Final = "ADSBridgeLiteLoader"
MAX_REMOTE_JSON_BYTES: Final = 512 * 1024
DEFAULT_LOADER_TIMEOUT_SECONDS: Final = 60.0
MAX_LOADER_TIMEOUT_SECONDS: Final = 600.0
_DIGEST_PATTERN: Final = re.compile(r"[0-9a-f]{64}")
_CLIENT_PATTERN: Final = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_REQUEST_ID_PATTERN: Final = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_KNOWN_LEGACY_LOADER_SHA256: Final = frozenset({"ed3c8ce8feb44dee432b5035e258f8c2badfb8678ea8faa26b3216fab4f1bb89"})
_KNOWN_LOCKED_LOADER_SHA256: Final = frozenset({"7f079f03aaa9c0ee3538947a861c2eda99da2c11881cf9ff1ff3e6ef44e16bca"})
_KNOWN_LEGACY_BYTECODE: Final = frozenset(
    {
        (
            "__init__.cpython-312.pyc",
            "2685ff707accb7aba00bdce204fc6351a85a8b0fc2558b4048e23a7f9fe377b3",
        )
    }
)
_LOADER_PACKAGE_MODE: Final = 0o500
_LEGACY_LOADER_PACKAGE_MODE: Final = 0o700
_LEGACY_BYTECODE_DIRECTORY_MODE: Final = 0o755
_STARTUP_PHASES: Final = frozenset({"starting", "ready", "failed"})
_STARTUP_INTERNAL_STAGES: Final = (
    "VERIFY_LOADER",
    "READ_ACTIVATION",
    "READ_PREVIOUS_STARTUP",
    "LOAD_RELEASE",
    "CREATE_RUNTIME",
    "BUILD_STARTING_STATE",
    "WRITE_STARTING_STATE",
    "QUEUE_GUI_START",
)
_STARTUP_ERROR_CODES: Final = frozenset(
    {
        "GUI_DISPATCH_UNAVAILABLE",
        "GUI_CAPABILITY_UNAVAILABLE",
        "STARTUP_CANCELLED",
        "STARTUP_FAILED",
        "INTERNAL_ERROR",
    }
) | frozenset(f"INTERNAL_ERROR_{stage}" for stage in _STARTUP_INTERNAL_STAGES)


def loader_socket_path(profile: BridgeProfile, *, client_id: str) -> PurePosixPath:
    """Return the only profile/client-derived endpoint accepted by the loader."""

    if not isinstance(profile, BridgeProfile):
        raise TypeError("profile must be a BridgeProfile")
    _validate_client_id(client_id)
    socket_scope = hashlib.sha256(
        b"ads-bridge-loader-socket\0" + profile.scope_key.encode("ascii") + b"\0" + client_id.encode("ascii")
    ).hexdigest()[:16]
    path = profile.remote_root / "sockets" / socket_scope / "endpoint.sock"
    if len(str(path).encode("utf-8")) > 100:
        raise ValueError("profile remote_root is too long for the loader Unix socket")
    return path


class LoaderInstallErrorCode(StrEnum):
    """Stable external loader management failure categories."""

    INVALID_CONFIGURATION = "invalid_configuration"
    ADS_RUNNING = "ads_running"
    REMOTE_COMMAND_FAILED = "remote_command_failed"
    UNSAFE_LAYOUT = "unsafe_layout"
    CONTENT_MISMATCH = "content_mismatch"
    RELEASE_INVALID = "release_invalid"
    INSTALL_FAILED = "install_failed"
    UNINSTALL_FAILED = "uninstall_failed"


class LoaderInstallError(RuntimeError):
    """A loader operation failed without retaining remote output or paths."""

    def __init__(self, code: LoaderInstallErrorCode, message: str) -> None:
        if not isinstance(code, LoaderInstallErrorCode):
            raise TypeError("loader install error code is invalid")
        safe_message = message[:256]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class LoaderInstallState(StrEnum):
    """Successful loader management outcomes."""

    INSTALLED = "installed"
    REPAIRED = "repaired"
    UPGRADED = "upgraded"
    ALREADY_INSTALLED = "already_installed"
    CHECKED = "checked"
    DISABLED = "disabled"
    UNINSTALLED = "uninstalled"
    ALREADY_UNINSTALLED = "already_uninstalled"


class _AddonRegistrationKind(StrEnum):
    """Exact supported states of the one managed Addon registration."""

    CURRENT_ENABLED = "current_enabled"
    CURRENT_DISABLED = "current_disabled"
    LEGACY_DIRECTORY_ENABLED = "legacy_directory_enabled"
    LEGACY_DIRECTORY_DISABLED = "legacy_directory_disabled"


@dataclass(frozen=True)
class LoaderLayout:
    """Exact remote trust-root, state, and ADS user configuration paths."""

    client_root: PurePosixPath
    loader_root: PurePosixPath
    package_root: PurePosixPath
    package_init: PurePosixPath
    package_config: PurePosixPath
    manifest_path: PurePosixPath
    runtime_root: PurePosixPath
    activation_path: PurePosixPath
    startup_path: PurePosixPath
    socket_root: PurePosixPath
    socket_path: PurePosixPath
    user_home: PurePosixPath
    hpeesof_root: PurePosixPath
    addon_config_root: PurePosixPath
    addon_xml_path: PurePosixPath
    profile_scope: str
    client_id: str

    @classmethod
    def from_profile(cls, profile: BridgeProfile, *, client_id: str, user_home: PurePosixPath) -> LoaderLayout:
        """Derive every path from fixed profile/client and server account roots."""

        if not isinstance(profile, BridgeProfile):
            raise TypeError("profile must be a BridgeProfile")
        _validate_client_id(client_id)
        _validate_absolute_path(user_home, field="user_home")
        client_root = profile.remote_root / "profiles" / profile.scope_key / "clients" / client_id
        loader_root = client_root / "loader"
        package_root = loader_root / "ads_bridge_loader"
        runtime_root = client_root / "runtime"
        socket_root = loader_socket_path(profile, client_id=client_id).parent
        hpeesof_root = user_home / "hpeesof"
        addon_config_root = hpeesof_root / "config"
        return cls(
            client_root=client_root,
            loader_root=loader_root,
            package_root=package_root,
            package_init=package_root / "__init__.py",
            package_config=package_root / "config.json",
            manifest_path=loader_root / "manifest.json",
            runtime_root=runtime_root,
            activation_path=runtime_root / "activation.json",
            startup_path=runtime_root / "startup.json",
            socket_root=socket_root,
            socket_path=socket_root / "endpoint.sock",
            user_home=user_home,
            hpeesof_root=hpeesof_root,
            addon_config_root=addon_config_root,
            addon_xml_path=addon_config_root / "eesof_addons.xml",
            profile_scope=profile.scope_key,
            client_id=client_id,
        )


@dataclass(frozen=True)
class LoaderArtifact:
    """Canonical fixed files and first activation state for one installation."""

    layout: LoaderLayout
    loader_source: bytes
    config_bytes: bytes
    manifest_bytes: bytes
    activation_bytes: bytes
    addon_xml_bytes: bytes
    initial_release_sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.layout, LoaderLayout):
            raise TypeError("loader artifact layout is invalid")
        if not _is_digest(self.initial_release_sha256):
            raise ValueError("initial release digest is invalid")
        for content in (
            self.loader_source,
            self.config_bytes,
            self.manifest_bytes,
            self.activation_bytes,
            self.addon_xml_bytes,
        ):
            if not isinstance(content, bytes) or not content:
                raise ValueError("loader artifact files must be non-empty bytes")


@dataclass(frozen=True)
class LoaderInstallReport:
    """Stable JSON-ready result of one external loader operation."""

    command: str
    state: LoaderInstallState
    profile_scope: str
    client_id: str
    loader_version: str
    active_release_sha256: str | None
    previous_release_sha256: str | None
    generation: int | None
    startup_phase: str | None = None
    startup_process_id: int | None = None
    startup_gui_thread_id: int | None = None
    startup_error_code: str | None = None

    def to_dict(self) -> dict[str, JSONValue]:
        """Return a path-free, non-secret management report."""

        return {
            "schema": LOADER_INSTALL_SCHEMA,
            "ok": True,
            "command": self.command,
            "state": self.state.value,
            "profile_scope": self.profile_scope,
            "client_id": self.client_id,
            "loader_version": self.loader_version,
            "active_release_sha256": self.active_release_sha256,
            "previous_release_sha256": self.previous_release_sha256,
            "generation": self.generation,
            "startup_phase": self.startup_phase,
            "startup_process_id": self.startup_process_id,
            "startup_gui_thread_id": self.startup_gui_thread_id,
            "startup_error_code": self.startup_error_code,
            "error": None,
        }


@dataclass(frozen=True)
class _CheckedArtifact:
    activation: Mapping[str, object]
    startup: Mapping[str, object] | None


def build_loader_artifact(
    profile: BridgeProfile,
    *,
    client_id: str,
    user_home: PurePosixPath,
    initial_release_sha256: str,
    source_file: str | os.PathLike[str] | None = None,
) -> LoaderArtifact:
    """Build canonical loader/config/manifest/state/XML bytes without side effects."""

    if not isinstance(profile, BridgeProfile):
        raise TypeError("profile must be a BridgeProfile")
    _validate_client_id(client_id)
    if not _is_digest(initial_release_sha256):
        raise ValueError("initial_release_sha256 must be a lowercase SHA-256 digest")
    layout = LoaderLayout.from_profile(profile, client_id=client_id, user_home=user_home)
    actual_source = Path(__file__).with_name("loader_template.py") if source_file is None else Path(source_file)
    loader_source = _read_loader_source(actual_source)
    config_bytes = _canonical_json(
        {
            "schema": LOADER_CONFIG_SCHEMA,
            "loader_version": LOADER_VERSION,
            "profile_scope": layout.profile_scope,
            "client_id": layout.client_id,
            "socket_path": str(layout.socket_path),
        }
    )
    files = [
        _file_record("ads_bridge_loader/__init__.py", loader_source),
        _file_record("ads_bridge_loader/config.json", config_bytes),
    ]
    manifest_bytes = _canonical_json(
        {
            "schema": LOADER_MANIFEST_SCHEMA,
            "loader_version": LOADER_VERSION,
            "profile_scope": layout.profile_scope,
            "client_id": layout.client_id,
            "files": files,
        }
    )
    activation_bytes = _canonical_json(
        {
            "schema": ACTIVATION_STATE_SCHEMA,
            "loader_version": LOADER_VERSION,
            "profile_scope": layout.profile_scope,
            "client_id": layout.client_id,
            "generation": 1,
            "active_release_sha256": initial_release_sha256,
            "previous_release_sha256": None,
            "last_request_id": None,
        }
    )
    addon_xml_bytes = _addon_xml_bytes(layout.package_init, enabled=True)
    return LoaderArtifact(
        layout=layout,
        loader_source=loader_source,
        config_bytes=config_bytes,
        manifest_bytes=manifest_bytes,
        activation_bytes=activation_bytes,
        addon_xml_bytes=addon_xml_bytes,
        initial_release_sha256=initial_release_sha256,
    )


class LoaderInstaller:
    """Install, check, or uninstall one exact fixed loader through SSH argv calls."""

    def __init__(
        self,
        runner: SSHRunner,
        *,
        client_id: str,
        source_file: str | os.PathLike[str] | None = None,
        timeout_seconds: float = DEFAULT_LOADER_TIMEOUT_SECONDS,
    ) -> None:
        if not isinstance(runner, SSHRunner):
            raise TypeError("runner must be an SSHRunner")
        _validate_client_id(client_id)
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not math.isfinite(float(timeout_seconds))
            or not 0 < float(timeout_seconds) <= MAX_LOADER_TIMEOUT_SECONDS
        ):
            raise ValueError("loader timeout is out of range")
        self._runner = runner
        self._profile = runner.profile
        self._client_id = client_id
        self._source_file = None if source_file is None else Path(source_file)
        self._timeout_seconds = float(timeout_seconds)

    def install(
        self,
        *,
        initial_release_sha256: str,
        expected_current_release_sha256: str | None = None,
    ) -> LoaderInstallReport:
        """Install or exactly upgrade the fixed trust root while ADS is stopped."""

        if expected_current_release_sha256 is not None and not _is_digest(expected_current_release_sha256):
            raise ValueError("expected_current_release_sha256 must be a lowercase SHA-256 digest")

        self._require_ads_stopped()
        uid, home = self._remote_identity()
        artifact = build_loader_artifact(
            self._profile,
            client_id=self._client_id,
            user_home=home,
            initial_release_sha256=initial_release_sha256,
            source_file=self._source_file,
        )
        layout = artifact.layout
        self._require_existing_private_directory(layout.client_root, expected_uid=uid)
        existing = self._installation_presence(layout)
        if existing == "complete":
            registration, registered_bytes = self._read_addon_registration(artifact, expected_uid=uid)
            upgraded = False
            try:
                checked = self._check_artifact(artifact, expected_uid=uid, addon_xml_bytes=registered_bytes)
            except LoaderInstallError as error:
                if error.code not in {
                    LoaderInstallErrorCode.CONTENT_MISMATCH,
                    LoaderInstallErrorCode.UNSAFE_LAYOUT,
                }:
                    raise
                checked = self._upgrade_known_loader(
                    artifact,
                    expected_uid=uid,
                    addon_xml_bytes=registered_bytes,
                    expected_current_release_sha256=expected_current_release_sha256,
                )
                upgraded = True
            else:
                self._require_expected_current(checked.activation, expected_current_release_sha256)
            if registration is _AddonRegistrationKind.CURRENT_ENABLED:
                install_state = LoaderInstallState.UPGRADED if upgraded else LoaderInstallState.ALREADY_INSTALLED
                return self._report("install", install_state, checked.activation, checked.startup)
            self._replace_exact_file(
                layout.addon_xml_path,
                registered_bytes,
                artifact.addon_xml_bytes,
                expected_uid=uid,
            )
            checked = self._check_artifact(artifact, expected_uid=uid)
            install_state = LoaderInstallState.UPGRADED if upgraded else LoaderInstallState.REPAIRED
            return self._report("install", install_state, checked.activation, checked.startup)
        if existing == "partial":
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "A partial or different loader installation already exists.",
            )
        if expected_current_release_sha256 is not None:
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "An expected current release was supplied for an absent installation.",
            )

        for directory in (
            layout.loader_root,
            layout.package_root,
            layout.runtime_root,
            layout.socket_root.parent,
            layout.socket_root,
        ):
            self._ensure_private_directory(directory, expected_uid=uid)
        for directory in (layout.hpeesof_root, layout.addon_config_root):
            self._ensure_user_directory(directory, expected_uid=uid)
        self._write_new_file(layout.package_init, artifact.loader_source, expected_uid=uid)
        self._write_new_file(layout.package_config, artifact.config_bytes, expected_uid=uid)
        self._change_directory_mode(
            layout.package_root,
            current_mode=_LEGACY_LOADER_PACKAGE_MODE,
            replacement_mode=_LOADER_PACKAGE_MODE,
            expected_uid=uid,
        )
        self._write_new_file(layout.manifest_path, artifact.manifest_bytes, expected_uid=uid)
        self._write_new_file(layout.activation_path, artifact.activation_bytes, expected_uid=uid)
        self._write_new_file(layout.addon_xml_path, artifact.addon_xml_bytes, expected_uid=uid)
        checked = self._check_artifact(artifact, expected_uid=uid)
        return self._report("install", LoaderInstallState.INSTALLED, checked.activation, checked.startup)

    def check(self) -> LoaderInstallReport:
        """Revalidate fixed files, state, XML, and the selected release without mutation."""

        uid, home = self._remote_identity()
        layout = LoaderLayout.from_profile(self._profile, client_id=self._client_id, user_home=home)
        if self._installation_presence(layout) != "complete":
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "The fixed loader installation is absent or incomplete.",
            )
        state = self._read_activation(layout, expected_uid=uid)
        artifact = build_loader_artifact(
            self._profile,
            client_id=self._client_id,
            user_home=home,
            initial_release_sha256=str(state["active_release_sha256"]),
            source_file=self._source_file,
        )
        registration, registered_bytes = self._read_addon_registration(artifact, expected_uid=uid)
        checked = self._check_artifact(artifact, expected_uid=uid, addon_xml_bytes=registered_bytes)
        if registration is _AddonRegistrationKind.CURRENT_ENABLED:
            return self._report("check", LoaderInstallState.CHECKED, checked.activation, checked.startup)
        if registration is _AddonRegistrationKind.CURRENT_DISABLED:
            return self._report("check", LoaderInstallState.DISABLED, checked.activation, checked.startup)
        raise LoaderInstallError(
            LoaderInstallErrorCode.CONTENT_MISMATCH,
            "The managed Addon uses a legacy startup path and requires a stopped-ADS repair.",
        )

    def disable(self) -> LoaderInstallReport:
        """Disable only the exact verified Addon registration while ADS is stopped."""

        self._require_ads_stopped()
        uid, home = self._remote_identity()
        layout = LoaderLayout.from_profile(self._profile, client_id=self._client_id, user_home=home)
        if self._installation_presence(layout) != "complete":
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "The fixed loader installation is absent or incomplete.",
            )
        state = self._read_activation(layout, expected_uid=uid)
        artifact = build_loader_artifact(
            self._profile,
            client_id=self._client_id,
            user_home=home,
            initial_release_sha256=str(state["active_release_sha256"]),
            source_file=self._source_file,
        )
        registration, registered_bytes = self._read_addon_registration(artifact, expected_uid=uid)
        checked = self._check_artifact(artifact, expected_uid=uid, addon_xml_bytes=registered_bytes)
        if registration is _AddonRegistrationKind.CURRENT_DISABLED:
            return self._report("disable", LoaderInstallState.DISABLED, checked.activation, checked.startup)
        if registration is not _AddonRegistrationKind.CURRENT_ENABLED:
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "The managed Addon uses a legacy startup path and was not disabled.",
            )
        disabled_bytes = _addon_xml_bytes(layout.package_init, enabled=False)
        self._replace_exact_file(
            layout.addon_xml_path,
            registered_bytes,
            disabled_bytes,
            expected_uid=uid,
        )
        disabled_registration, disabled_registered_bytes = self._read_addon_registration(
            artifact,
            expected_uid=uid,
        )
        if disabled_registration is not _AddonRegistrationKind.CURRENT_DISABLED:
            raise LoaderInstallError(
                LoaderInstallErrorCode.INSTALL_FAILED,
                "The managed Addon registration did not remain disabled.",
            )
        checked = self._check_artifact(
            artifact,
            expected_uid=uid,
            addon_xml_bytes=disabled_registered_bytes,
        )
        return self._report("disable", LoaderInstallState.DISABLED, checked.activation, checked.startup)

    def uninstall(self) -> LoaderInstallReport:
        """Delete only an exact fully verified installation while ADS is stopped."""

        self._require_ads_stopped()
        uid, home = self._remote_identity()
        layout = LoaderLayout.from_profile(self._profile, client_id=self._client_id, user_home=home)
        presence = self._installation_presence(layout)
        if presence == "absent":
            return self._report("uninstall", LoaderInstallState.ALREADY_UNINSTALLED, None)
        if presence != "complete":
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "A partial or different loader installation was not removed.",
            )
        state = self._read_activation(layout, expected_uid=uid)
        artifact = build_loader_artifact(
            self._profile,
            client_id=self._client_id,
            user_home=home,
            initial_release_sha256=str(state["active_release_sha256"]),
            source_file=self._source_file,
        )
        _, registered_bytes = self._read_addon_registration(artifact, expected_uid=uid)
        checked = self._check_artifact(artifact, expected_uid=uid, addon_xml_bytes=registered_bytes)
        self._require_empty_socket_root(layout)
        self._change_directory_mode(
            layout.package_root,
            current_mode=_LOADER_PACKAGE_MODE,
            replacement_mode=_LEGACY_LOADER_PACKAGE_MODE,
            expected_uid=uid,
            failure_code=LoaderInstallErrorCode.UNINSTALL_FAILED,
        )
        exact_files = [
            (layout.addon_xml_path, registered_bytes),
            (layout.activation_path, _canonical_json(checked.activation)),
            (layout.manifest_path, artifact.manifest_bytes),
            (layout.package_config, artifact.config_bytes),
            (layout.package_init, artifact.loader_source),
        ]
        if checked.startup is not None:
            exact_files.insert(1, (layout.startup_path, _canonical_json(checked.startup)))
        for path, content in exact_files:
            self._remove_exact_file(path, content, expected_uid=uid)
        for directory in (layout.runtime_root, layout.socket_root, layout.package_root, layout.loader_root):
            self._require_success(
                self._run(("rmdir", "--", str(directory))),
                LoaderInstallErrorCode.UNINSTALL_FAILED,
                "An exact empty loader directory could not be removed.",
            )
        return self._report("uninstall", LoaderInstallState.UNINSTALLED, checked.activation, checked.startup)

    def _check_artifact(
        self,
        artifact: LoaderArtifact,
        *,
        expected_uid: int,
        addon_xml_bytes: bytes | None = None,
        package_mode: int = _LOADER_PACKAGE_MODE,
        package_entries: Mapping[str, str] | None = None,
    ) -> _CheckedArtifact:
        layout = artifact.layout
        expected_addon_xml = artifact.addon_xml_bytes if addon_xml_bytes is None else addon_xml_bytes
        for directory in (
            layout.client_root,
            layout.loader_root,
            layout.runtime_root,
            layout.socket_root.parent,
            layout.socket_root,
        ):
            self._require_existing_private_directory(directory, expected_uid=expected_uid)
        self._require_directory_mode(
            layout.package_root,
            expected_uid=expected_uid,
            mode=package_mode,
        )
        for directory in (layout.hpeesof_root, layout.addon_config_root):
            self._require_owned_directory(directory, expected_uid=expected_uid, require_private=False)
        self._verify_entry_set(layout.loader_root, {"ads_bridge_loader": "d", "manifest.json": "f"})
        self._verify_entry_set(
            layout.package_root,
            {"__init__.py": "f", "config.json": "f"} if package_entries is None else package_entries,
        )
        runtime_entries = {"activation.json": "f"}
        if self._node_exists(layout.startup_path):
            runtime_entries["startup.json"] = "f"
        self._verify_entry_set(layout.runtime_root, runtime_entries)
        self._verify_socket_root(layout, expected_uid=expected_uid)
        for path, content in (
            (layout.package_init, artifact.loader_source),
            (layout.package_config, artifact.config_bytes),
            (layout.manifest_path, artifact.manifest_bytes),
            (layout.addon_xml_path, expected_addon_xml),
        ):
            self._verify_file(path, content, expected_uid=expected_uid)
        state = self._read_activation(layout, expected_uid=expected_uid)
        startup = self._read_startup(layout, expected_uid=expected_uid)
        self._verify_release(layout, str(state["active_release_sha256"]), expected_uid=expected_uid)
        previous = state["previous_release_sha256"]
        if isinstance(previous, str):
            self._verify_release(layout, previous, expected_uid=expected_uid)
        return _CheckedArtifact(activation=state, startup=startup)

    def _upgrade_known_loader(
        self,
        artifact: LoaderArtifact,
        *,
        expected_uid: int,
        addon_xml_bytes: bytes,
        expected_current_release_sha256: str | None,
    ) -> _CheckedArtifact:
        """Atomically upgrade a frozen loader and any required active release."""

        layout = artifact.layout
        prior_source = self._read_file(layout.package_init, expected_uid=expected_uid)
        prior_digest = hashlib.sha256(prior_source).hexdigest()
        if prior_digest in _KNOWN_LEGACY_LOADER_SHA256:
            prior_package_mode = _LEGACY_LOADER_PACKAGE_MODE
            prior_bytecode = self._read_known_legacy_bytecode(layout, expected_uid=expected_uid)
        elif prior_digest in _KNOWN_LOCKED_LOADER_SHA256:
            prior_package_mode = _LOADER_PACKAGE_MODE
            prior_bytecode = None
        else:
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "The installed loader is not an allowlisted prior implementation.",
            )
        prior_manifest = _canonical_json(
            {
                "schema": LOADER_MANIFEST_SCHEMA,
                "loader_version": LOADER_VERSION,
                "profile_scope": layout.profile_scope,
                "client_id": layout.client_id,
                "files": [
                    _file_record("ads_bridge_loader/__init__.py", prior_source),
                    _file_record("ads_bridge_loader/config.json", artifact.config_bytes),
                ],
            }
        )
        prior_artifact = LoaderArtifact(
            layout=layout,
            loader_source=prior_source,
            config_bytes=artifact.config_bytes,
            manifest_bytes=prior_manifest,
            activation_bytes=artifact.activation_bytes,
            addon_xml_bytes=artifact.addon_xml_bytes,
            initial_release_sha256=artifact.initial_release_sha256,
        )
        prior_entries = {"__init__.py": "f", "config.json": "f"}
        if prior_bytecode is not None:
            prior_entries["__pycache__"] = "d"
        prior_checked = self._check_artifact(
            prior_artifact,
            expected_uid=expected_uid,
            addon_xml_bytes=addon_xml_bytes,
            package_mode=prior_package_mode,
            package_entries=prior_entries,
        )
        self._require_expected_current(prior_checked.activation, expected_current_release_sha256)
        self._verify_release(layout, artifact.initial_release_sha256, expected_uid=expected_uid)
        prior_activation = dict(prior_checked.activation)
        replacement_activation = _loader_upgrade_activation(
            prior_activation,
            layout,
            target_release_sha256=artifact.initial_release_sha256,
            expected_current_release_sha256=expected_current_release_sha256,
        )
        prior_activation_bytes = _canonical_json(prior_activation)
        replacement_activation_bytes = (
            None if replacement_activation is None else _canonical_json(replacement_activation)
        )
        self._verify_loader_package(
            layout.package_root,
            source=prior_source,
            config=artifact.config_bytes,
            expected_uid=expected_uid,
            mode=prior_package_mode,
            bytecode=prior_bytecode,
        )

        nonce = secrets.token_hex(8)
        staged_package = layout.client_root / f".ads_bridge_loader-{nonce}.replacement"
        backup_package = layout.client_root / f".ads_bridge_loader-{nonce}.backup"
        self._stage_loader_package(
            staged_package,
            source=artifact.loader_source,
            config=artifact.config_bytes,
            expected_uid=expected_uid,
        )
        prior_archive_mode = _LEGACY_LOADER_PACKAGE_MODE
        prior_unlocked = False
        prior_isolated = False
        replacement_published = False
        replacement_locked = False
        manifest_replaced = False
        activation_replaced = False
        try:
            refreshed = self._check_artifact(
                prior_artifact,
                expected_uid=expected_uid,
                addon_xml_bytes=addon_xml_bytes,
                package_mode=prior_package_mode,
                package_entries=prior_entries,
            )
            self._require_expected_current(refreshed.activation, expected_current_release_sha256)
            if dict(refreshed.activation) != prior_activation:
                raise LoaderInstallError(
                    LoaderInstallErrorCode.CONTENT_MISMATCH,
                    "Activation state changed before the loader upgrade.",
                )
            self._verify_loader_package(
                layout.package_root,
                source=prior_source,
                config=artifact.config_bytes,
                expected_uid=expected_uid,
                mode=prior_package_mode,
                bytecode=prior_bytecode,
            )
            if prior_package_mode != prior_archive_mode:
                self._change_directory_mode(
                    layout.package_root,
                    current_mode=prior_package_mode,
                    replacement_mode=prior_archive_mode,
                    expected_uid=expected_uid,
                )
                prior_unlocked = True
                self._check_artifact(
                    prior_artifact,
                    expected_uid=expected_uid,
                    addon_xml_bytes=addon_xml_bytes,
                    package_mode=prior_archive_mode,
                    package_entries=prior_entries,
                )
                self._verify_loader_package(
                    layout.package_root,
                    source=prior_source,
                    config=artifact.config_bytes,
                    expected_uid=expected_uid,
                    mode=prior_archive_mode,
                    bytecode=prior_bytecode,
                )
            self._move_new_path(
                layout.package_root,
                backup_package,
                code=LoaderInstallErrorCode.INSTALL_FAILED,
                message="The prior loader package could not be isolated for upgrade.",
            )
            prior_isolated = True
            self._verify_loader_package(
                backup_package,
                source=prior_source,
                config=artifact.config_bytes,
                expected_uid=expected_uid,
                mode=prior_archive_mode,
                bytecode=prior_bytecode,
            )
            self._move_new_path(
                staged_package,
                layout.package_root,
                code=LoaderInstallErrorCode.INSTALL_FAILED,
                message="The replacement loader package could not be published.",
            )
            replacement_published = True
            self._verify_loader_package(
                layout.package_root,
                source=artifact.loader_source,
                config=artifact.config_bytes,
                expected_uid=expected_uid,
                mode=_LEGACY_LOADER_PACKAGE_MODE,
                bytecode=None,
            )
            self._change_directory_mode(
                layout.package_root,
                current_mode=_LEGACY_LOADER_PACKAGE_MODE,
                replacement_mode=_LOADER_PACKAGE_MODE,
                expected_uid=expected_uid,
            )
            replacement_locked = True
            self._verify_loader_package(
                layout.package_root,
                source=artifact.loader_source,
                config=artifact.config_bytes,
                expected_uid=expected_uid,
                mode=_LOADER_PACKAGE_MODE,
                bytecode=None,
            )
            self._replace_exact_file(
                layout.manifest_path,
                prior_manifest,
                artifact.manifest_bytes,
                expected_uid=expected_uid,
            )
            manifest_replaced = True
            if replacement_activation_bytes is not None:
                self._replace_exact_file(
                    layout.activation_path,
                    prior_activation_bytes,
                    replacement_activation_bytes,
                    expected_uid=expected_uid,
                )
                activation_replaced = True
            checked = self._check_artifact(artifact, expected_uid=expected_uid, addon_xml_bytes=addon_xml_bytes)
        except LoaderInstallError as original:
            try:
                if activation_replaced and replacement_activation_bytes is not None:
                    self._replace_exact_file(
                        layout.activation_path,
                        replacement_activation_bytes,
                        prior_activation_bytes,
                        expected_uid=expected_uid,
                    )
                if manifest_replaced:
                    self._replace_exact_file(
                        layout.manifest_path,
                        artifact.manifest_bytes,
                        prior_manifest,
                        expected_uid=expected_uid,
                    )
                if replacement_published:
                    if replacement_locked:
                        self._change_directory_mode(
                            layout.package_root,
                            current_mode=_LOADER_PACKAGE_MODE,
                            replacement_mode=_LEGACY_LOADER_PACKAGE_MODE,
                            expected_uid=expected_uid,
                        )
                    self._move_new_path(
                        layout.package_root,
                        staged_package,
                        code=LoaderInstallErrorCode.INSTALL_FAILED,
                        message="The rejected replacement loader package could not be isolated.",
                    )
                if prior_isolated:
                    self._move_new_path(
                        backup_package,
                        layout.package_root,
                        code=LoaderInstallErrorCode.INSTALL_FAILED,
                        message="The prior loader package could not be restored.",
                    )
                if prior_unlocked:
                    self._change_directory_mode(
                        layout.package_root,
                        current_mode=prior_archive_mode,
                        replacement_mode=prior_package_mode,
                        expected_uid=expected_uid,
                    )
                self._check_artifact(
                    prior_artifact,
                    expected_uid=expected_uid,
                    addon_xml_bytes=addon_xml_bytes,
                    package_mode=prior_package_mode,
                    package_entries=prior_entries,
                )
                self._remove_loader_package(
                    staged_package,
                    source=artifact.loader_source,
                    config=artifact.config_bytes,
                    expected_uid=expected_uid,
                    mode=_LEGACY_LOADER_PACKAGE_MODE,
                    bytecode=None,
                )
            except LoaderInstallError as recovery_error:
                raise LoaderInstallError(
                    LoaderInstallErrorCode.INSTALL_FAILED,
                    "The prior loader package could not be restored after a failed upgrade.",
                ) from recovery_error
            raise original

        self._remove_loader_package(
            backup_package,
            source=prior_source,
            config=artifact.config_bytes,
            expected_uid=expected_uid,
            mode=prior_archive_mode,
            bytecode=prior_bytecode,
        )
        return checked

    def _read_known_legacy_bytecode(
        self,
        layout: LoaderLayout,
        *,
        expected_uid: int,
    ) -> tuple[str, bytes] | None:
        """Accept either no cache or the one frozen cache created by the live prior loader."""

        base_entries = {"__init__.py": "f", "config.json": "f"}
        actual = self._read_entry_set(layout.package_root)
        if actual == base_entries:
            return None
        if actual != {**base_entries, "__pycache__": "d"}:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "The prior loader entry set is unknown.")
        cache_root = layout.package_root / "__pycache__"
        self._require_directory_mode(
            cache_root,
            expected_uid=expected_uid,
            mode=_LEGACY_BYTECODE_DIRECTORY_MODE,
        )
        cache_entries = self._read_entry_set(cache_root)
        if len(cache_entries) != 1:
            raise LoaderInstallError(
                LoaderInstallErrorCode.UNSAFE_LAYOUT, "The prior loader cache entry set is unknown."
            )
        name, kind = next(iter(cache_entries.items()))
        if kind != "f":
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "The prior loader cache type is unsafe.")
        content = self._read_file(cache_root / name, expected_uid=expected_uid)
        identity = (name, hashlib.sha256(content).hexdigest())
        if identity not in _KNOWN_LEGACY_BYTECODE:
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "The prior loader cache is not an allowlisted exact artifact.",
            )
        return name, content

    def _verify_loader_package(
        self,
        package_root: PurePosixPath,
        *,
        source: bytes,
        config: bytes,
        expected_uid: int,
        mode: int,
        bytecode: tuple[str, bytes] | None,
    ) -> None:
        self._require_directory_mode(package_root, expected_uid=expected_uid, mode=mode)
        entries = {"__init__.py": "f", "config.json": "f"}
        if bytecode is not None:
            entries["__pycache__"] = "d"
        self._verify_entry_set(package_root, entries)
        self._verify_file(package_root / "__init__.py", source, expected_uid=expected_uid)
        self._verify_file(package_root / "config.json", config, expected_uid=expected_uid)
        if bytecode is None:
            return
        cache_root = package_root / "__pycache__"
        name, content = bytecode
        self._require_directory_mode(
            cache_root,
            expected_uid=expected_uid,
            mode=_LEGACY_BYTECODE_DIRECTORY_MODE,
        )
        self._verify_entry_set(cache_root, {name: "f"})
        self._verify_file(cache_root / name, content, expected_uid=expected_uid)

    def _stage_loader_package(
        self,
        package_root: PurePosixPath,
        *,
        source: bytes,
        config: bytes,
        expected_uid: int,
    ) -> None:
        if self._node_exists(package_root):
            raise LoaderInstallError(LoaderInstallErrorCode.INSTALL_FAILED, "A loader upgrade staging path collided.")
        self._require_success(
            self._run(("mkdir", "-m", "700", "--", str(package_root))),
            LoaderInstallErrorCode.INSTALL_FAILED,
            "A replacement loader package could not be staged.",
        )
        source_written = False
        config_written = False
        try:
            self._require_directory_mode(
                package_root,
                expected_uid=expected_uid,
                mode=_LEGACY_LOADER_PACKAGE_MODE,
            )
            self._write_new_file(package_root / "__init__.py", source, expected_uid=expected_uid)
            source_written = True
            self._write_new_file(package_root / "config.json", config, expected_uid=expected_uid)
            config_written = True
            self._verify_loader_package(
                package_root,
                source=source,
                config=config,
                expected_uid=expected_uid,
                mode=_LEGACY_LOADER_PACKAGE_MODE,
                bytecode=None,
            )
        except LoaderInstallError:
            with suppress_loader_error():
                if config_written:
                    self._remove_exact_file(
                        package_root / "config.json",
                        config,
                        expected_uid=expected_uid,
                        failure_code=LoaderInstallErrorCode.INSTALL_FAILED,
                    )
                if source_written:
                    self._remove_exact_file(
                        package_root / "__init__.py",
                        source,
                        expected_uid=expected_uid,
                        failure_code=LoaderInstallErrorCode.INSTALL_FAILED,
                    )
                self._require_success(
                    self._run(("rmdir", "--", str(package_root))),
                    LoaderInstallErrorCode.INSTALL_FAILED,
                    "A failed loader package staging directory could not be removed.",
                )
            raise

    def _remove_loader_package(
        self,
        package_root: PurePosixPath,
        *,
        source: bytes,
        config: bytes,
        expected_uid: int,
        mode: int,
        bytecode: tuple[str, bytes] | None,
    ) -> None:
        self._verify_loader_package(
            package_root,
            source=source,
            config=config,
            expected_uid=expected_uid,
            mode=mode,
            bytecode=bytecode,
        )
        if mode != _LEGACY_LOADER_PACKAGE_MODE:
            self._change_directory_mode(
                package_root,
                current_mode=mode,
                replacement_mode=_LEGACY_LOADER_PACKAGE_MODE,
                expected_uid=expected_uid,
            )
        if bytecode is not None:
            name, content = bytecode
            cache_root = package_root / "__pycache__"
            self._remove_exact_file(
                cache_root / name,
                content,
                expected_uid=expected_uid,
                failure_code=LoaderInstallErrorCode.INSTALL_FAILED,
            )
            self._require_success(
                self._run(("rmdir", "--", str(cache_root))),
                LoaderInstallErrorCode.INSTALL_FAILED,
                "The verified prior loader cache directory could not be removed.",
            )
        for path, content in (
            (package_root / "config.json", config),
            (package_root / "__init__.py", source),
        ):
            self._remove_exact_file(
                path,
                content,
                expected_uid=expected_uid,
                failure_code=LoaderInstallErrorCode.INSTALL_FAILED,
            )
        self._require_success(
            self._run(("rmdir", "--", str(package_root))),
            LoaderInstallErrorCode.INSTALL_FAILED,
            "The verified prior loader package directory could not be removed.",
        )
        if self._node_exists(package_root):
            raise LoaderInstallError(LoaderInstallErrorCode.INSTALL_FAILED, "A loader package remains after cleanup.")

    def _move_new_path(
        self,
        source: PurePosixPath,
        destination: PurePosixPath,
        *,
        code: LoaderInstallErrorCode,
        message: str,
    ) -> None:
        if not self._node_exists(source) or self._node_exists(destination):
            raise LoaderInstallError(code, message)
        self._require_success(self._run(("mv", "-T", "-n", "--", str(source), str(destination))), code, message)
        if self._node_exists(source) or not self._node_exists(destination):
            raise LoaderInstallError(code, message)

    def _read_addon_registration(
        self,
        artifact: LoaderArtifact,
        *,
        expected_uid: int,
    ) -> tuple[_AddonRegistrationKind, bytes]:
        """Classify only exact current or known legacy registration bytes."""

        layout = artifact.layout
        content = self._read_file(layout.addon_xml_path, expected_uid=expected_uid)
        candidates = (
            (_AddonRegistrationKind.CURRENT_ENABLED, artifact.addon_xml_bytes),
            (_AddonRegistrationKind.CURRENT_DISABLED, _addon_xml_bytes(layout.package_init, enabled=False)),
            (
                _AddonRegistrationKind.LEGACY_DIRECTORY_ENABLED,
                _addon_xml_bytes(layout.package_root, enabled=True),
            ),
            (
                _AddonRegistrationKind.LEGACY_DIRECTORY_DISABLED,
                _addon_xml_bytes(layout.package_root, enabled=False),
            ),
        )
        for kind, expected in candidates:
            if content == expected:
                return kind, content
        raise LoaderInstallError(
            LoaderInstallErrorCode.CONTENT_MISMATCH,
            "The user Addon registration differs from every exact managed form.",
        )

    def _verify_socket_root(self, layout: LoaderLayout, *, expected_uid: int) -> None:
        result = self._run(
            ("find", str(layout.socket_root), "-mindepth", "1", "-maxdepth", "1", "-printf", "%P\\0%y\\0")
        )
        self._require_success(result, LoaderInstallErrorCode.UNSAFE_LAYOUT, "Endpoint entries could not be listed.")
        if result.stdout == b"":
            return
        if result.stdout != b"endpoint.sock\0s\0":
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Endpoint entry set is invalid.")
        metadata = self._run(("stat", "--printf=%F\\0%u\\0%a\\0", "--", str(layout.socket_path)))
        self._require_success(metadata, LoaderInstallErrorCode.UNSAFE_LAYOUT, "Endpoint metadata is unavailable.")
        try:
            kind, uid_text, mode_text, empty = metadata.stdout.decode("ascii", errors="strict").split("\0")
            valid = not empty and kind == "socket" and int(uid_text) == expected_uid and int(mode_text, 8) == 0o600
        except (UnicodeDecodeError, ValueError):
            valid = False
        if not valid:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Endpoint metadata is unsafe.")

    def _require_empty_socket_root(self, layout: LoaderLayout) -> None:
        result = self._run(
            ("find", str(layout.socket_root), "-mindepth", "1", "-maxdepth", "1", "-printf", "%P\\0%y\\0")
        )
        self._require_success(result, LoaderInstallErrorCode.UNINSTALL_FAILED, "Endpoint entries could not be listed.")
        if result.stdout:
            raise LoaderInstallError(
                LoaderInstallErrorCode.UNINSTALL_FAILED,
                "The stopped Addon endpoint directory is not empty and was not modified.",
            )

    def _read_activation(self, layout: LoaderLayout, *, expected_uid: int) -> dict[str, object]:
        content = self._read_file(layout.activation_path, expected_uid=expected_uid)
        state = _decode_json(content)
        _validate_activation(state, layout)
        if content != _canonical_json(state):
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "Activation state is not canonical JSON.",
            )
        return state

    def _read_startup(self, layout: LoaderLayout, *, expected_uid: int) -> dict[str, object] | None:
        if not self._node_exists(layout.startup_path):
            return None
        content = self._read_file(layout.startup_path, expected_uid=expected_uid)
        state = _decode_json(content)
        _validate_startup(state, layout)
        if content != _canonical_json(state):
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "Startup state is not canonical JSON.",
            )
        return state

    @staticmethod
    def _require_expected_current(
        activation: Mapping[str, object],
        expected_current_release_sha256: str | None,
    ) -> None:
        if expected_current_release_sha256 is None:
            return
        if activation.get("active_release_sha256") != expected_current_release_sha256:
            raise LoaderInstallError(
                LoaderInstallErrorCode.CONTENT_MISMATCH,
                "The expected current release does not match activation state.",
            )

    def _verify_release(self, layout: LoaderLayout, release_sha256: str, *, expected_uid: int) -> None:
        if not _is_digest(release_sha256):
            raise LoaderInstallError(LoaderInstallErrorCode.RELEASE_INVALID, "Release identity is invalid.")
        release_root = layout.client_root / "releases" / f"sha256-{release_sha256[:24]}"
        package_root = release_root / "ads_bridge"
        for directory in (layout.client_root / "releases", release_root, package_root):
            self._require_existing_private_directory(directory, expected_uid=expected_uid)
        self._verify_entry_set(release_root, {"ads_bridge": "d", "manifest.json": "f"})
        manifest_bytes = self._read_file(release_root / "manifest.json", expected_uid=expected_uid)
        manifest = _decode_json(manifest_bytes)
        if manifest_bytes != _canonical_deployment_json(manifest):
            self._release_invalid()
        expected_fields = {"schema", "bundle_sha256", "client_id", "profile_scope", "release_id", "files"}
        if (
            set(manifest) != expected_fields
            or manifest["schema"] != "ads-bridge-deployment/1"
            or manifest["bundle_sha256"] != release_sha256
            or manifest["client_id"] != layout.client_id
            or manifest["profile_scope"] != layout.profile_scope
            or manifest["release_id"] != release_root.name
        ):
            self._release_invalid()
        records = manifest["files"]
        if not isinstance(records, list) or not 1 <= len(records) <= 128:
            self._release_invalid()
        expected_entries: dict[str, str] = {}
        total_bytes = 0
        for record in records:
            if not isinstance(record, dict) or set(record) != {"path", "size_bytes", "sha256", "mode"}:
                self._release_invalid()
            raw_path = record["path"]
            size = record["size_bytes"]
            digest = record["sha256"]
            if (
                not isinstance(raw_path, str)
                or not raw_path.startswith("ads_bridge/")
                or "/" in raw_path.removeprefix("ads_bridge/")
                or type(size) is not int
                or not 0 <= size <= 1024 * 1024
                or record["mode"] != "0600"
                or not _is_digest(digest)
            ):
                self._release_invalid()
            name = raw_path.removeprefix("ads_bridge/")
            if name in expected_entries:
                self._release_invalid()
            expected_entries[name] = "f"
            total_bytes += size
            if total_bytes > 8 * 1024 * 1024:
                self._release_invalid()
            content = self._read_file(release_root / raw_path, expected_uid=expected_uid)
            if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
                self._release_invalid()
        self._verify_entry_set(package_root, expected_entries)
        file_set = _canonical_deployment_json({"schema": "ads-bridge-file-set/1", "files": records})
        if hashlib.sha256(file_set).hexdigest() != release_sha256:
            self._release_invalid()

    def _remote_identity(self) -> tuple[int, PurePosixPath]:
        uid_result = self._run(("id", "-u"))
        self._require_success(
            uid_result,
            LoaderInstallErrorCode.REMOTE_COMMAND_FAILED,
            "Remote user identity is unavailable.",
        )
        try:
            uid_text = uid_result.stdout.decode("ascii", errors="strict").strip()
            uid = int(uid_text)
        except (UnicodeDecodeError, ValueError):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Remote user identity is invalid.") from None
        if not uid_text.isdecimal() or uid < 0:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Remote user identity is invalid.")
        passwd = self._run(("getent", "passwd", str(uid)))
        self._require_success(
            passwd,
            LoaderInstallErrorCode.REMOTE_COMMAND_FAILED,
            "Remote account home is unavailable.",
        )
        try:
            fields = passwd.stdout.decode("utf-8", errors="strict").strip().split(":")
        except UnicodeDecodeError:
            raise LoaderInstallError(
                LoaderInstallErrorCode.UNSAFE_LAYOUT, "Remote account record is invalid."
            ) from None
        if len(fields) != 7 or fields[2] != str(uid):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Remote account record is invalid.")
        home = PurePosixPath(fields[5])
        _validate_absolute_path(home, field="remote account home")
        self._require_owned_directory(home, expected_uid=uid, require_private=False)
        return uid, home

    def _require_ads_stopped(self) -> None:
        uid_result = self._run(("id", "-u"))
        self._require_success(
            uid_result,
            LoaderInstallErrorCode.REMOTE_COMMAND_FAILED,
            "Remote user identity is unavailable.",
        )
        try:
            uid = uid_result.stdout.decode("ascii", errors="strict").strip()
        except UnicodeDecodeError:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Remote user identity is invalid.") from None
        if not uid.isdecimal():
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Remote user identity is invalid.")
        for process_name in ("hpeesofde", "hpeesofdds"):
            result = self._run(("pgrep", "-u", uid, "-x", process_name))
            if result.returncode == 0:
                raise LoaderInstallError(
                    LoaderInstallErrorCode.ADS_RUNNING,
                    "ADS must be fully stopped before changing the user Addon installation.",
                )
            if result.returncode != 1:
                raise LoaderInstallError(
                    LoaderInstallErrorCode.REMOTE_COMMAND_FAILED,
                    "ADS process state could not be checked safely.",
                )

    def _installation_presence(self, layout: LoaderLayout) -> str:
        nodes = (
            layout.loader_root,
            layout.package_root,
            layout.package_init,
            layout.package_config,
            layout.manifest_path,
            layout.runtime_root,
            layout.socket_root,
            layout.activation_path,
            layout.addon_xml_path,
        )
        present = tuple(self._node_exists(node) for node in nodes)
        if all(present):
            return "complete"
        if any(present):
            return "partial"
        return "absent"

    def _node_exists(self, path: PurePosixPath) -> bool:
        link = self._run(("test", "-L", str(path)))
        if link.returncode not in {0, 1}:
            self._remote_failed()
        if link.succeeded:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "A managed path is a symbolic link.")
        exists = self._run(("test", "-e", str(path)))
        if exists.returncode not in {0, 1}:
            self._remote_failed()
        return exists.succeeded

    def _ensure_private_directory(self, path: PurePosixPath, *, expected_uid: int) -> None:
        if not self._node_exists(path):
            result = self._run(("mkdir", "-m", "700", "--", str(path)))
            if not result.succeeded and not self._node_exists(path):
                raise LoaderInstallError(
                    LoaderInstallErrorCode.INSTALL_FAILED,
                    "A private loader directory could not be created.",
                )
        self._require_existing_private_directory(path, expected_uid=expected_uid)

    def _ensure_user_directory(self, path: PurePosixPath, *, expected_uid: int) -> None:
        if not self._node_exists(path):
            result = self._run(("mkdir", "-m", "700", "--", str(path)))
            if not result.succeeded and not self._node_exists(path):
                raise LoaderInstallError(
                    LoaderInstallErrorCode.INSTALL_FAILED,
                    "An ADS user configuration directory could not be created.",
                )
        self._require_owned_directory(path, expected_uid=expected_uid, require_private=False)

    def _require_existing_private_directory(self, path: PurePosixPath, *, expected_uid: int) -> None:
        self._require_owned_directory(path, expected_uid=expected_uid, require_private=True)

    def _require_directory_mode(self, path: PurePosixPath, *, expected_uid: int, mode: int) -> None:
        if not self._node_exists(path):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "A required directory is unavailable.")
        result = self._run(("stat", "--printf=%F\\0%u\\0%a\\0", "--", str(path)))
        self._require_success(result, LoaderInstallErrorCode.UNSAFE_LAYOUT, "Directory metadata is unavailable.")
        try:
            kind, uid_text, mode_text, empty = result.stdout.decode("ascii", errors="strict").split("\0")
            actual_uid = int(uid_text)
            actual_mode = int(mode_text, 8)
        except (UnicodeDecodeError, ValueError):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Directory metadata is invalid.") from None
        if empty or kind != "directory" or actual_uid != expected_uid or actual_mode != mode:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Directory metadata is unsafe.")

    def _change_directory_mode(
        self,
        path: PurePosixPath,
        *,
        current_mode: int,
        replacement_mode: int,
        expected_uid: int,
        failure_code: LoaderInstallErrorCode = LoaderInstallErrorCode.INSTALL_FAILED,
    ) -> None:
        self._require_directory_mode(path, expected_uid=expected_uid, mode=current_mode)
        self._require_success(
            self._run(("chmod", f"{replacement_mode:o}", "--", str(path))),
            failure_code,
            "A verified loader package directory mode could not be changed.",
        )
        self._require_directory_mode(path, expected_uid=expected_uid, mode=replacement_mode)

    def _require_owned_directory(self, path: PurePosixPath, *, expected_uid: int, require_private: bool) -> None:
        if not self._node_exists(path):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "A required directory is unavailable.")
        result = self._run(("stat", "--printf=%F\\0%u\\0%a\\0", "--", str(path)))
        self._require_success(result, LoaderInstallErrorCode.UNSAFE_LAYOUT, "Directory metadata is unavailable.")
        try:
            kind, uid_text, mode_text, empty = result.stdout.decode("ascii", errors="strict").split("\0")
            uid = int(uid_text)
            mode = int(mode_text, 8)
        except (UnicodeDecodeError, ValueError):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Directory metadata is invalid.") from None
        if empty or kind != "directory" or uid != expected_uid:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Directory ownership or type is unsafe.")
        if (require_private and mode != 0o700) or (not require_private and mode & 0o022):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Directory permissions are unsafe.")

    def _write_new_file(self, path: PurePosixPath, content: bytes, *, expected_uid: int) -> None:
        if self._node_exists(path):
            raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "A managed file already exists.")
        temporary = path.parent / f".{path.name}-{secrets.token_hex(8)}.tmp"
        try:
            self._require_success(
                self._run(("dd", f"of={temporary}", "status=none"), input_bytes=content),
                LoaderInstallErrorCode.INSTALL_FAILED,
                "A managed file could not be uploaded.",
            )
            self._require_success(
                self._run(("chmod", "600", "--", str(temporary))),
                LoaderInstallErrorCode.INSTALL_FAILED,
                "A managed file mode could not be applied.",
            )
            self._verify_file(temporary, content, expected_uid=expected_uid)
            self._require_success(
                self._run(("mv", "-T", "-n", "--", str(temporary), str(path))),
                LoaderInstallErrorCode.INSTALL_FAILED,
                "A managed file could not be published atomically.",
            )
            if self._node_exists(temporary) or not self._node_exists(path):
                raise LoaderInstallError(LoaderInstallErrorCode.INSTALL_FAILED, "A managed file publish collided.")
            self._verify_file(path, content, expected_uid=expected_uid)
        except LoaderInstallError:
            if self._node_exists(temporary):
                with suppress_loader_error():
                    self._remove_exact_file(temporary, content, expected_uid=expected_uid)
            raise

    def _verify_file(self, path: PurePosixPath, content: bytes, *, expected_uid: int) -> None:
        metadata = self._run(("stat", "--printf=%F\\0%u\\0%a\\0%h\\0%s\\0", "--", str(path)))
        self._require_success(metadata, LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed file metadata is unavailable.")
        try:
            kind, uid_text, mode_text, links_text, size_text, empty = metadata.stdout.decode(
                "ascii", errors="strict"
            ).split("\0")
            values = (int(uid_text), int(mode_text, 8), int(links_text), int(size_text))
        except (UnicodeDecodeError, ValueError):
            raise LoaderInstallError(
                LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed file metadata is invalid."
            ) from None
        if empty or not kind.startswith("regular") or values != (expected_uid, 0o600, 1, len(content)):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed file metadata is unsafe.")
        digest = self._run(("sha256sum", "--", str(path)))
        self._require_success(digest, LoaderInstallErrorCode.CONTENT_MISMATCH, "Managed file digest is unavailable.")
        try:
            actual = digest.stdout.decode("ascii", errors="strict").split(maxsplit=1)[0]
        except UnicodeDecodeError:
            actual = ""
        if actual != hashlib.sha256(content).hexdigest():
            raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Managed file digest differs.")

    def _read_file(self, path: PurePosixPath, *, expected_uid: int) -> bytes:
        metadata = self._run(("stat", "--printf=%F\\0%u\\0%a\\0%h\\0%s\\0", "--", str(path)))
        self._require_success(metadata, LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed file metadata is unavailable.")
        try:
            kind, uid_text, mode_text, links_text, size_text, empty = metadata.stdout.decode(
                "ascii", errors="strict"
            ).split("\0")
            size = int(size_text)
            valid = (
                not empty
                and kind.startswith("regular")
                and int(uid_text) == expected_uid
                and int(mode_text, 8) == 0o600
                and int(links_text) == 1
                and 0 <= size <= MAX_REMOTE_JSON_BYTES
            )
        except (UnicodeDecodeError, ValueError):
            valid = False
            size = -1
        if not valid:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed file metadata is unsafe.")
        result = self._run(("cat", "--", str(path)))
        self._require_success(result, LoaderInstallErrorCode.CONTENT_MISMATCH, "Managed file could not be read.")
        if len(result.stdout) != size:
            raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Managed file changed while being read.")
        return result.stdout

    def _read_entry_set(self, root: PurePosixPath) -> dict[str, str]:
        result = self._run(("find", str(root), "-mindepth", "1", "-maxdepth", "1", "-printf", "%P\\0%y\\0"))
        self._require_success(result, LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed entries could not be listed.")
        parts = result.stdout.split(b"\0")
        if parts and parts[-1] == b"":
            parts.pop()
        if len(parts) % 2:
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed entry listing is invalid.")
        try:
            return {
                parts[index].decode("utf-8", errors="strict"): parts[index + 1].decode("ascii", errors="strict")
                for index in range(0, len(parts), 2)
            }
        except UnicodeDecodeError:
            raise LoaderInstallError(
                LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed entry listing is invalid."
            ) from None

    def _verify_entry_set(self, root: PurePosixPath, expected: Mapping[str, str]) -> None:
        actual = self._read_entry_set(root)
        if actual != dict(expected):
            raise LoaderInstallError(LoaderInstallErrorCode.UNSAFE_LAYOUT, "Managed entry set is invalid.")

    def _remove_exact_file(
        self,
        path: PurePosixPath,
        content: bytes,
        *,
        expected_uid: int,
        failure_code: LoaderInstallErrorCode = LoaderInstallErrorCode.UNINSTALL_FAILED,
    ) -> None:
        self._verify_file(path, content, expected_uid=expected_uid)
        self._require_success(
            self._run(("rm", "--", str(path))),
            failure_code,
            "An exact managed file could not be removed.",
        )
        if self._node_exists(path):
            raise LoaderInstallError(failure_code, "A managed file remains after removal.")

    def _replace_exact_file(
        self,
        path: PurePosixPath,
        current: bytes,
        replacement: bytes,
        *,
        expected_uid: int,
    ) -> None:
        """Replace one exact managed file without overwriting a concurrent writer."""

        nonce = secrets.token_hex(8)
        staged = path.parent / f".{path.name}-{nonce}.replacement"
        backup = path.parent / f".{path.name}-{nonce}.backup"
        self._write_new_file(staged, replacement, expected_uid=expected_uid)
        moved_current = False
        try:
            self._verify_file(path, current, expected_uid=expected_uid)
            self._require_success(
                self._run(("mv", "-T", "-n", "--", str(path), str(backup))),
                LoaderInstallErrorCode.INSTALL_FAILED,
                "The exact managed registration could not be isolated for replacement.",
            )
            moved_current = True
            if self._node_exists(path) or not self._node_exists(backup):
                raise LoaderInstallError(
                    LoaderInstallErrorCode.INSTALL_FAILED,
                    "The managed registration changed during replacement.",
                )
            self._verify_file(backup, current, expected_uid=expected_uid)
            self._require_success(
                self._run(("mv", "-T", "-n", "--", str(staged), str(path))),
                LoaderInstallErrorCode.INSTALL_FAILED,
                "The corrected managed registration could not be published.",
            )
            if self._node_exists(staged) or not self._node_exists(path):
                raise LoaderInstallError(
                    LoaderInstallErrorCode.INSTALL_FAILED,
                    "The corrected managed registration publish collided.",
                )
            self._verify_file(path, replacement, expected_uid=expected_uid)
            self._remove_exact_file(
                backup,
                current,
                expected_uid=expected_uid,
                failure_code=LoaderInstallErrorCode.INSTALL_FAILED,
            )
        except LoaderInstallError as original:
            try:
                backup_exists = self._node_exists(backup)
                if moved_current and backup_exists:
                    self._verify_file(backup, current, expected_uid=expected_uid)
                    if self._node_exists(path):
                        self._verify_file(path, replacement, expected_uid=expected_uid)
                        self._move_new_path(
                            path,
                            staged,
                            code=LoaderInstallErrorCode.INSTALL_FAILED,
                            message="The rejected managed replacement could not be isolated.",
                        )
                    self._move_new_path(
                        backup,
                        path,
                        code=LoaderInstallErrorCode.INSTALL_FAILED,
                        message="The previous managed file could not be restored.",
                    )
                    self._verify_file(path, current, expected_uid=expected_uid)
                if self._node_exists(staged):
                    self._remove_exact_file(
                        staged,
                        replacement,
                        expected_uid=expected_uid,
                        failure_code=LoaderInstallErrorCode.INSTALL_FAILED,
                    )
            except LoaderInstallError as recovery_error:
                raise LoaderInstallError(
                    LoaderInstallErrorCode.INSTALL_FAILED,
                    "The previous managed file could not be restored after a failed replacement.",
                ) from recovery_error
            raise original

    def _run(self, argv: tuple[str, ...], *, input_bytes: bytes | None = None) -> SSHCommandResult:
        return self._runner.run(argv, input_bytes=input_bytes, timeout_seconds=self._timeout_seconds)

    @staticmethod
    def _require_success(result: SSHCommandResult, code: LoaderInstallErrorCode, message: str) -> None:
        if not result.succeeded:
            raise LoaderInstallError(code, message)

    def _remote_failed(self) -> None:
        raise LoaderInstallError(LoaderInstallErrorCode.REMOTE_COMMAND_FAILED, "Remote path state is unavailable.")

    @staticmethod
    def _release_invalid() -> NoReturn:
        raise LoaderInstallError(LoaderInstallErrorCode.RELEASE_INVALID, "A selected release failed verification.")

    def _report(
        self,
        command: str,
        state: LoaderInstallState,
        activation: Mapping[str, object] | None,
        startup: Mapping[str, object] | None = None,
    ) -> LoaderInstallReport:
        return LoaderInstallReport(
            command=command,
            state=state,
            profile_scope=self._profile.scope_key,
            client_id=self._client_id,
            loader_version=LOADER_VERSION,
            active_release_sha256=None if activation is None else str(activation["active_release_sha256"]),
            previous_release_sha256=(
                None
                if activation is None or activation["previous_release_sha256"] is None
                else str(activation["previous_release_sha256"])
            ),
            generation=None if activation is None else _activation_generation(activation),
            startup_phase=None if startup is None else str(startup["phase"]),
            startup_process_id=None if startup is None else cast(int, startup["process_id"]),
            startup_gui_thread_id=(
                None if startup is None or startup["gui_thread_id"] is None else cast(int, startup["gui_thread_id"])
            ),
            startup_error_code=(
                None if startup is None or startup["error_code"] is None else str(startup["error_code"])
            ),
        )


class suppress_loader_error:
    """Tiny local context manager used only to clean a just-created temp file."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, exception_type: object, exception: object, traceback: object) -> bool:
        return isinstance(exception, LoaderInstallError)


class _DuplicateKeyError(ValueError):
    pass


def _decode_json(content: bytes) -> dict[str, object]:
    if not isinstance(content, bytes) or len(content) > MAX_REMOTE_JSON_BYTES:
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Managed JSON size is invalid.")

    def pairs_hook(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise _DuplicateKeyError("duplicate key")
            result[key] = value
        return result

    try:
        value = json.loads(
            content.decode("utf-8", errors="strict"),
            object_pairs_hook=pairs_hook,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("non-finite constant")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Managed JSON is invalid.") from None
    if not isinstance(value, dict):
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Managed JSON root is invalid.")
    return value


def _validate_activation(state: Mapping[str, object], layout: LoaderLayout) -> None:
    if set(state) != {
        "schema",
        "loader_version",
        "profile_scope",
        "client_id",
        "generation",
        "active_release_sha256",
        "previous_release_sha256",
        "last_request_id",
    }:
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Activation state fields are invalid.")
    request_id = state["last_request_id"]
    previous = state["previous_release_sha256"]
    if (
        state["schema"] != ACTIVATION_STATE_SCHEMA
        or state["loader_version"] != LOADER_VERSION
        or state["profile_scope"] != layout.profile_scope
        or state["client_id"] != layout.client_id
        or type(state["generation"]) is not int
        or not 1 <= int(state["generation"]) <= 2**63 - 1
        or not _is_digest(state["active_release_sha256"])
        or (previous is not None and not _is_digest(previous))
        or (request_id is not None and not _is_request_id(request_id))
    ):
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Activation state identity is invalid.")


def _validate_startup(state: Mapping[str, object], layout: LoaderLayout) -> None:
    expected_fields = {
        "schema",
        "loader_version",
        "profile_scope",
        "client_id",
        "phase",
        "process_id",
        "setup_thread_id",
        "gui_thread_id",
        "startup_generation",
        "startup_release_sha256",
        "error_code",
    }
    if set(state) != expected_fields:
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Startup state fields are invalid.")
    phase = state["phase"]
    process_id = state["process_id"]
    setup_thread_id = state["setup_thread_id"]
    gui_thread_id = state["gui_thread_id"]
    generation = state["startup_generation"]
    error_code = state["error_code"]
    if (
        state["schema"] != STARTUP_STATE_SCHEMA
        or state["loader_version"] != LOADER_VERSION
        or state["profile_scope"] != layout.profile_scope
        or state["client_id"] != layout.client_id
        or not isinstance(phase, str)
        or phase not in _STARTUP_PHASES
        or type(process_id) is not int
        or process_id < 1
        or type(setup_thread_id) is not int
        or setup_thread_id < 1
        or (gui_thread_id is not None and (type(gui_thread_id) is not int or gui_thread_id < 1))
        or type(generation) is not int
        or generation < 1
        or not _is_digest(state["startup_release_sha256"])
        or (error_code is not None and (not isinstance(error_code, str) or error_code not in _STARTUP_ERROR_CODES))
    ):
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Startup state identity is invalid.")
    if (
        (phase == "starting" and (gui_thread_id is not None or error_code is not None))
        or (phase == "ready" and (gui_thread_id is None or error_code is not None))
        or (phase == "failed" and error_code is None)
    ):
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Startup state phase is inconsistent.")


def _activation_generation(state: Mapping[str, object]) -> int:
    value = state.get("generation")
    if type(value) is not int or value < 1:
        raise LoaderInstallError(LoaderInstallErrorCode.CONTENT_MISMATCH, "Activation generation is invalid.")
    return value


def _loader_upgrade_activation(
    current: Mapping[str, object],
    layout: LoaderLayout,
    *,
    target_release_sha256: str,
    expected_current_release_sha256: str | None,
) -> dict[str, object] | None:
    """Build the only activation transition allowed during a loader API upgrade."""

    _validate_activation(current, layout)
    if not _is_digest(target_release_sha256):
        raise LoaderInstallError(LoaderInstallErrorCode.RELEASE_INVALID, "Upgrade release identity is invalid.")
    active = str(current["active_release_sha256"])
    if active == target_release_sha256:
        return None
    if expected_current_release_sha256 is None:
        raise LoaderInstallError(
            LoaderInstallErrorCode.CONTENT_MISMATCH,
            "A loader API upgrade requires an explicit expected current release.",
        )
    if active != expected_current_release_sha256:
        raise LoaderInstallError(
            LoaderInstallErrorCode.CONTENT_MISMATCH,
            "The expected current release does not match activation state.",
        )
    generation = _activation_generation(current)
    if generation >= 2**63 - 1:
        raise LoaderInstallError(
            LoaderInstallErrorCode.CONTENT_MISMATCH,
            "Activation generation is exhausted.",
        )
    replacement: dict[str, object] = {
        "schema": ACTIVATION_STATE_SCHEMA,
        "loader_version": LOADER_VERSION,
        "profile_scope": layout.profile_scope,
        "client_id": layout.client_id,
        "generation": generation + 1,
        "active_release_sha256": target_release_sha256,
        "previous_release_sha256": None,
        "last_request_id": None,
    }
    _validate_activation(replacement, layout)
    return replacement


def _read_loader_source(path: Path) -> bytes:
    try:
        before = path.lstat()
        if not path.is_absolute() or not path.is_file() or path.is_symlink():
            raise OSError("unsafe loader source")
        content = path.read_bytes()
        after = path.lstat()
    except OSError:
        raise LoaderInstallError(
            LoaderInstallErrorCode.INVALID_CONFIGURATION, "Loader source is unavailable."
        ) from None
    if (
        before.st_dev != after.st_dev
        or before.st_ino != after.st_ino
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
        or len(content) != before.st_size
        or not 1 <= len(content) <= 1024 * 1024
    ):
        raise LoaderInstallError(LoaderInstallErrorCode.INVALID_CONFIGURATION, "Loader source changed or is invalid.")
    return content


def _file_record(path: str, content: bytes) -> dict[str, object]:
    return {"path": path, "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "mode": 0o600}


def _canonical_json(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def _canonical_deployment_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _addon_xml_bytes(startup_file: PurePosixPath, *, enabled: bool) -> bytes:
    """Return the one canonical ADS registration for an explicit startup file."""

    _validate_absolute_path(startup_file, field="Addon startup file")
    escaped_path = html.escape(str(startup_file), quote=True)
    enabled_text = "1" if enabled else "0"
    return (
        '<?xml version="1.0" ?>\n'
        "<EESof_Addons>\n"
        f'    <Addon Name="{ADDON_NAME}" FilePath="{escaped_path}" Enabled="{enabled_text}" />\n'
        "</EESof_Addons>\n"
    ).encode()


def _is_digest(value: object) -> bool:
    return isinstance(value, str) and _DIGEST_PATTERN.fullmatch(value) is not None


def _is_request_id(value: object) -> bool:
    return isinstance(value, str) and _REQUEST_ID_PATTERN.fullmatch(value) is not None


def _validate_client_id(value: str) -> None:
    if not isinstance(value, str) or _CLIENT_PATTERN.fullmatch(value) is None:
        raise ValueError("client_id must use 1..64 lowercase letters, digits, underscores, or hyphens")


def _validate_absolute_path(path: PurePosixPath, *, field: str) -> None:
    if (
        not isinstance(path, PurePosixPath)
        or not path.is_absolute()
        or path == PurePosixPath("/")
        or ".." in path.parts
    ):
        raise ValueError(f"{field} must be a normalized non-root absolute POSIX path")


__all__ = [
    "ADDON_NAME",
    "DEFAULT_LOADER_TIMEOUT_SECONDS",
    "LOADER_INSTALL_SCHEMA",
    "LoaderArtifact",
    "LoaderInstallError",
    "LoaderInstallErrorCode",
    "LoaderInstallReport",
    "LoaderInstallState",
    "LoaderInstaller",
    "LoaderLayout",
    "build_loader_artifact",
    "loader_socket_path",
]
