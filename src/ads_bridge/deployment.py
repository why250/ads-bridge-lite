"""Content-addressed, profile/client-isolated remote package deployment."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import secrets
import stat
import tarfile
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Final

from ads_bridge.config import BridgeProfile
from ads_bridge.ssh import SSHCommandResult, SSHRunner

DEPLOYMENT_SCHEMA: Final = "ads-bridge-deployment/1"
DEFAULT_DEPLOYMENT_TIMEOUT_SECONDS: Final = 60.0
MAX_DEPLOYMENT_TIMEOUT_SECONDS: Final = 600.0
MAX_DEPLOYMENT_FILES: Final = 128
MAX_DEPLOYMENT_FILE_BYTES: Final = 1024 * 1024
MAX_DEPLOYMENT_TOTAL_BYTES: Final = 8 * 1024 * 1024
_NEW_RELEASE_VERIFY_ATTEMPTS: Final = 3
_NEW_RELEASE_VERIFY_INTERVAL_SECONDS: Final = 0.05

_FILE_SET_SCHEMA: Final = "ads-bridge-file-set/1"
_PACKAGE_DIRECTORY: Final = PurePosixPath("ads_bridge")
_MANIFEST_NAME: Final = PurePosixPath("manifest.json")
_CLIENT_ID_PATTERN: Final = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_SOURCE_FILE_PATTERN: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\.py")
_DIGEST_PATTERN: Final = re.compile(r"[0-9a-f]{64}")
_REQUIRED_SOURCE_FILES: Final = frozenset({"__init__.py", "_version.py", "addon.py", "py.typed"})


class DeploymentErrorCode(StrEnum):
    """Stable categories for rejected sources and remote deployment failures."""

    INVALID_SOURCE = "invalid_source"
    INVALID_BUNDLE = "invalid_bundle"
    REMOTE_COMMAND_FAILED = "remote_command_failed"
    REMOTE_LAYOUT_UNSAFE = "remote_layout_unsafe"
    REMOTE_CONTENT_MISMATCH = "remote_content_mismatch"
    PUBLISH_FAILED = "publish_failed"


class DeploymentError(RuntimeError):
    """A deployment failed without retaining command output or machine paths."""

    def __init__(self, code: DeploymentErrorCode, message: str) -> None:
        """Initialize a bounded deployment error with a stable code."""

        if not isinstance(code, DeploymentErrorCode):
            raise TypeError("code must be a DeploymentErrorCode")
        safe_message = message[:256]
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class DeploymentState(StrEnum):
    """Outcome of publishing one immutable release."""

    CREATED = "created"
    REUSED = "reused"


@dataclass(frozen=True)
class DeploymentFile:
    """One validated regular source file in a deployment bundle."""

    path: PurePosixPath
    size_bytes: int
    sha256: str
    mode: int = 0o600

    def __post_init__(self) -> None:
        """Validate the package-relative path, size, digest, and fixed mode."""

        if not isinstance(self.path, PurePosixPath) or self.path.parent != _PACKAGE_DIRECTORY:
            raise ValueError("deployment file must be directly below ads_bridge")
        if not _valid_source_filename(self.path.name):
            raise ValueError("deployment file name is not allowlisted")
        if type(self.size_bytes) is not int or not 0 <= self.size_bytes <= MAX_DEPLOYMENT_FILE_BYTES:
            raise ValueError("deployment file size is out of range")
        if not isinstance(self.sha256, str) or not _DIGEST_PATTERN.fullmatch(self.sha256):
            raise ValueError("deployment file sha256 is invalid")
        if self.mode != 0o600:
            raise ValueError("deployment files must use mode 0600")


@dataclass(frozen=True)
class DeploymentLayout:
    """Deterministic remote directories for one profile, client, and release."""

    remote_root: PurePosixPath
    profiles_root: PurePosixPath
    profile_root: PurePosixPath
    clients_root: PurePosixPath
    client_root: PurePosixPath
    staging_root: PurePosixPath
    releases_root: PurePosixPath
    release_root: PurePosixPath
    package_root: PurePosixPath
    manifest_path: PurePosixPath
    profile_scope: str
    client_id: str
    release_id: str

    def __post_init__(self) -> None:
        """Enforce the exact shallow hierarchy used by the deployer."""

        _validate_client_id(self.client_id)
        if not re.fullmatch(r"[a-z0-9_]{1,32}-[0-9a-f]{12}", self.profile_scope):
            raise ValueError("profile_scope must be a case-isolated profile key")
        if not self.release_id.startswith("sha256-") or not re.fullmatch(r"sha256-[0-9a-f]{24}", self.release_id):
            raise ValueError("release_id must be a truncated SHA-256 identifier")
        path_values = (
            self.remote_root,
            self.profiles_root,
            self.profile_root,
            self.clients_root,
            self.client_root,
            self.staging_root,
            self.releases_root,
            self.release_root,
            self.package_root,
            self.manifest_path,
        )
        if any(not isinstance(path, PurePosixPath) or not path.is_absolute() for path in path_values):
            raise ValueError("deployment layout paths must be absolute POSIX paths")
        if self.remote_root == PurePosixPath("/") or ".." in self.remote_root.parts:
            raise ValueError("deployment remote_root must be normalized and non-root")
        expected = (
            self.remote_root / "profiles",
            self.remote_root / "profiles" / self.profile_scope,
            self.remote_root / "profiles" / self.profile_scope / "clients",
            self.remote_root / "profiles" / self.profile_scope / "clients" / self.client_id,
        )
        if (self.profiles_root, self.profile_root, self.clients_root, self.client_root) != expected:
            raise ValueError("deployment profile/client hierarchy is inconsistent")
        if self.staging_root != self.client_root / "staging" or self.releases_root != self.client_root / "releases":
            raise ValueError("deployment staging/release hierarchy is inconsistent")
        if self.release_root != self.releases_root / self.release_id:
            raise ValueError("deployment release root is inconsistent")
        if self.package_root != self.release_root / _PACKAGE_DIRECTORY:
            raise ValueError("deployment package root is inconsistent")
        if self.manifest_path != self.release_root / _MANIFEST_NAME:
            raise ValueError("deployment manifest path is inconsistent")

    @classmethod
    def from_profile(cls, profile: BridgeProfile, *, client_id: str, bundle_sha256: str) -> DeploymentLayout:
        """Build the isolated hierarchy from a validated profile and digest."""

        if not isinstance(profile, BridgeProfile):
            raise TypeError("profile must be a BridgeProfile")
        _validate_client_id(client_id)
        if not _DIGEST_PATTERN.fullmatch(bundle_sha256):
            raise ValueError("bundle_sha256 must be a lowercase SHA-256 digest")
        remote_root = profile.remote_root
        profiles_root = remote_root / "profiles"
        profile_root = profiles_root / profile.scope_key
        clients_root = profile_root / "clients"
        client_root = clients_root / client_id
        staging_root = client_root / "staging"
        releases_root = client_root / "releases"
        release_id = f"sha256-{bundle_sha256[:24]}"
        release_root = releases_root / release_id
        return cls(
            remote_root=remote_root,
            profiles_root=profiles_root,
            profile_root=profile_root,
            clients_root=clients_root,
            client_root=client_root,
            staging_root=staging_root,
            releases_root=releases_root,
            release_root=release_root,
            package_root=release_root / _PACKAGE_DIRECTORY,
            manifest_path=release_root / _MANIFEST_NAME,
            profile_scope=profile.scope_key,
            client_id=client_id,
            release_id=release_id,
        )


@dataclass(frozen=True)
class DeploymentBundle:
    """A deterministic manifest and tar stream ready for remote verification."""

    layout: DeploymentLayout
    files: tuple[DeploymentFile, ...]
    bundle_sha256: str
    archive_sha256: str
    manifest_bytes: bytes
    archive_bytes: bytes

    def __post_init__(self) -> None:
        """Validate cheap invariants; deployment revalidates the full archive."""

        if not isinstance(self.layout, DeploymentLayout):
            raise TypeError("layout must be a DeploymentLayout")
        if not self.files or len(self.files) > MAX_DEPLOYMENT_FILES:
            raise ValueError("deployment files must be a non-empty bounded tuple")
        if any(not isinstance(file, DeploymentFile) for file in self.files):
            raise TypeError("files must contain DeploymentFile values")
        if tuple(sorted(self.files, key=lambda file: file.path.as_posix())) != self.files:
            raise ValueError("deployment files must be sorted by path")
        if len({file.path for file in self.files}) != len(self.files):
            raise ValueError("deployment file paths must be unique")
        if not _DIGEST_PATTERN.fullmatch(self.bundle_sha256):
            raise ValueError("bundle_sha256 must be a lowercase SHA-256 digest")
        if not _DIGEST_PATTERN.fullmatch(self.archive_sha256):
            raise ValueError("archive_sha256 must be a lowercase SHA-256 digest")
        if self.layout.release_id != f"sha256-{self.bundle_sha256[:24]}":
            raise ValueError("layout release does not match bundle digest")
        if not isinstance(self.manifest_bytes, bytes) or not isinstance(self.archive_bytes, bytes):
            raise TypeError("manifest and archive must be bytes")
        if sum(file.size_bytes for file in self.files) > MAX_DEPLOYMENT_TOTAL_BYTES:
            raise ValueError("deployment files exceed the total byte limit")
        file_records = [_manifest_file_record(file) for file in self.files]
        expected_bundle_sha256 = hashlib.sha256(
            _canonical_json({"schema": _FILE_SET_SCHEMA, "files": file_records})
        ).hexdigest()
        if self.bundle_sha256 != expected_bundle_sha256:
            raise ValueError("bundle_sha256 does not match deployment files")
        expected_manifest = _canonical_json(
            {
                "schema": DEPLOYMENT_SCHEMA,
                "bundle_sha256": self.bundle_sha256,
                "client_id": self.layout.client_id,
                "profile_scope": self.layout.profile_scope,
                "release_id": self.layout.release_id,
                "files": file_records,
            }
        )
        if self.manifest_bytes != expected_manifest:
            raise ValueError("manifest does not match deployment metadata")
        if len(self.archive_bytes) > MAX_DEPLOYMENT_TOTAL_BYTES + 2 * 1024 * 1024:
            raise ValueError("deployment archive exceeds its byte limit")
        if hashlib.sha256(self.archive_bytes).hexdigest() != self.archive_sha256:
            raise ValueError("archive_sha256 does not match archive bytes")


@dataclass(frozen=True)
class DeploymentResult:
    """Verified immutable release returned by a deployment operation."""

    state: DeploymentState
    release_root: PurePosixPath
    bundle_sha256: str
    file_count: int
    duration_seconds: float

    def __post_init__(self) -> None:
        """Validate the stable result boundary."""

        if not isinstance(self.state, DeploymentState):
            raise TypeError("state must be a DeploymentState")
        if not isinstance(self.release_root, PurePosixPath) or not self.release_root.is_absolute():
            raise ValueError("release_root must be an absolute POSIX path")
        if not _DIGEST_PATTERN.fullmatch(self.bundle_sha256):
            raise ValueError("bundle_sha256 must be a lowercase SHA-256 digest")
        if type(self.file_count) is not int or not 1 <= self.file_count <= MAX_DEPLOYMENT_FILES:
            raise ValueError("file_count is out of range")
        if not math.isfinite(self.duration_seconds) or self.duration_seconds < 0:
            raise ValueError("duration_seconds must be finite and non-negative")


def build_deployment_bundle(
    profile: BridgeProfile,
    *,
    client_id: str,
    source_directory: str | os.PathLike[str],
) -> DeploymentBundle:
    """Read one flat ``ads_bridge`` source directory into a deterministic bundle."""

    if not isinstance(profile, BridgeProfile):
        raise TypeError("profile must be a BridgeProfile")
    _validate_client_id(client_id)
    source = _validate_source_directory(source_directory)
    members: list[tuple[DeploymentFile, bytes]] = []
    total_bytes = 0
    try:
        entries = sorted(source.iterdir(), key=lambda path: path.name)
    except OSError:
        raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source could not be listed.") from None
    for entry in entries:
        if entry.name == "__pycache__" or entry.suffix in {".pyc", ".pyo"}:
            continue
        if not _valid_source_filename(entry.name):
            raise DeploymentError(
                DeploymentErrorCode.INVALID_SOURCE,
                "Deployment source contains a non-allowlisted entry.",
            )
        before = _require_regular_source_file(entry)
        if before.st_size > MAX_DEPLOYMENT_FILE_BYTES:
            raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source file exceeds its byte limit.")
        try:
            content = entry.read_bytes()
            after = entry.lstat()
        except OSError:
            raise DeploymentError(
                DeploymentErrorCode.INVALID_SOURCE, "Deployment source file could not be read."
            ) from None
        if (
            before.st_dev != after.st_dev
            or before.st_ino != after.st_ino
            or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or len(content) != before.st_size
        ):
            raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source changed while being read.")
        total_bytes += len(content)
        if total_bytes > MAX_DEPLOYMENT_TOTAL_BYTES:
            raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source exceeds its total byte limit.")
        members.append(
            (
                DeploymentFile(
                    path=_PACKAGE_DIRECTORY / entry.name,
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                ),
                content,
            )
        )
    if not 1 <= len(members) <= MAX_DEPLOYMENT_FILES:
        raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source file count is out of range.")
    names = {file.path.name for file, _content in members}
    if not _REQUIRED_SOURCE_FILES.issubset(names):
        raise DeploymentError(
            DeploymentErrorCode.INVALID_SOURCE, "Deployment source is missing required package files."
        )

    files = tuple(file for file, _content in members)
    file_records = [_manifest_file_record(file) for file in files]
    file_set_bytes = _canonical_json({"schema": _FILE_SET_SCHEMA, "files": file_records})
    bundle_sha256 = hashlib.sha256(file_set_bytes).hexdigest()
    layout = DeploymentLayout.from_profile(profile, client_id=client_id, bundle_sha256=bundle_sha256)
    manifest_bytes = _canonical_json(
        {
            "schema": DEPLOYMENT_SCHEMA,
            "bundle_sha256": bundle_sha256,
            "client_id": client_id,
            "profile_scope": profile.scope_key,
            "release_id": layout.release_id,
            "files": file_records,
        }
    )
    archive_bytes = _build_archive(members, manifest_bytes)
    return DeploymentBundle(
        layout=layout,
        files=files,
        bundle_sha256=bundle_sha256,
        archive_sha256=hashlib.sha256(archive_bytes).hexdigest(),
        manifest_bytes=manifest_bytes,
        archive_bytes=archive_bytes,
    )


class DeploymentManager:
    """Publish and verify immutable releases through one SSH runner."""

    def __init__(
        self,
        runner: SSHRunner,
        *,
        timeout_seconds: float = DEFAULT_DEPLOYMENT_TIMEOUT_SECONDS,
    ) -> None:
        """Initialize without accessing local or remote filesystems."""

        if not isinstance(runner, SSHRunner):
            raise TypeError("runner must be an SSHRunner")
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not math.isfinite(float(timeout_seconds))
            or not 0 < float(timeout_seconds) <= MAX_DEPLOYMENT_TIMEOUT_SECONDS
        ):
            raise ValueError(f"timeout_seconds must be in 0..{MAX_DEPLOYMENT_TIMEOUT_SECONDS}")
        self._runner = runner
        self._timeout_seconds = float(timeout_seconds)

    def deploy(self, bundle: DeploymentBundle) -> DeploymentResult:
        """Create or reuse one fully verified content-addressed release."""

        started = time.monotonic()
        self._validate_bundle_for_runner(bundle)
        _validate_bundle_archive(bundle)
        layout = bundle.layout
        remote_uid = self._read_remote_uid()
        base_directories = (
            layout.remote_root,
            layout.profiles_root,
            layout.profile_root,
            layout.clients_root,
            layout.client_root,
            layout.staging_root,
            layout.releases_root,
        )
        self._ensure_directories(base_directories, expected_uid=remote_uid)
        if self._node_exists(layout.release_root):
            self._verify_release(layout.release_root, bundle, expected_uid=remote_uid)
            return self._result(DeploymentState.REUSED, bundle, started=started)

        staging_path = layout.staging_root / f"{layout.release_id}-{secrets.token_hex(8)}"
        self._require_success(
            self._run(("mkdir", "-m", "700", "--", str(staging_path))),
            code=DeploymentErrorCode.REMOTE_COMMAND_FAILED,
            message="Remote deployment staging directory could not be created.",
        )
        self._require_success(
            self._run(
                (
                    "tar",
                    "--extract",
                    "--file=-",
                    f"--directory={staging_path}",
                    "--no-same-owner",
                    "--no-same-permissions",
                ),
                input_bytes=bundle.archive_bytes,
            ),
            code=DeploymentErrorCode.REMOTE_COMMAND_FAILED,
            message="Remote deployment archive could not be extracted.",
        )
        package_root = staging_path / _PACKAGE_DIRECTORY
        staged_manifest = staging_path / _MANIFEST_NAME
        staged_files = tuple(staging_path / file.path for file in bundle.files)
        self._require_success(
            self._run(("chmod", "700", "--", str(staging_path), str(package_root))),
            code=DeploymentErrorCode.REMOTE_COMMAND_FAILED,
            message="Remote deployment directory modes could not be applied.",
        )
        self._require_success(
            self._run(("chmod", "600", "--", str(staged_manifest), *(str(path) for path in staged_files))),
            code=DeploymentErrorCode.REMOTE_COMMAND_FAILED,
            message="Remote deployment file modes could not be applied.",
        )
        self._verify_new_release(staging_path, bundle, expected_uid=remote_uid)
        self._require_success(
            self._run(("mv", "-T", "-n", "--", str(staging_path), str(layout.release_root))),
            code=DeploymentErrorCode.PUBLISH_FAILED,
            message="Remote deployment release could not be published atomically.",
        )
        if self._node_exists(staging_path):
            raise DeploymentError(
                DeploymentErrorCode.PUBLISH_FAILED,
                "Remote deployment release collided with an existing path.",
            )
        self._verify_new_release(layout.release_root, bundle, expected_uid=remote_uid)
        return self._result(DeploymentState.CREATED, bundle, started=started)

    def _run(self, argv: tuple[str, ...], *, input_bytes: bytes | None = None) -> SSHCommandResult:
        return self._runner.run(argv, input_bytes=input_bytes, timeout_seconds=self._timeout_seconds)

    def _read_remote_uid(self) -> int:
        result = self._run(("id", "-u"))
        if not result.succeeded:
            raise DeploymentError(DeploymentErrorCode.REMOTE_COMMAND_FAILED, "Remote user identity is unavailable.")
        try:
            raw_uid = result.stdout.decode("ascii", errors="strict").strip()
            uid = int(raw_uid)
        except (UnicodeDecodeError, ValueError):
            raise DeploymentError(
                DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE, "Remote user identity is invalid."
            ) from None
        if not raw_uid.isdecimal() or uid < 0:
            raise DeploymentError(DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE, "Remote user identity is invalid.")
        return uid

    def _node_exists(self, path: PurePosixPath) -> bool:
        exists = self._run(("test", "-e", str(path)))
        if exists.returncode not in {0, 1}:
            raise DeploymentError(DeploymentErrorCode.REMOTE_COMMAND_FAILED, "Remote release state is unavailable.")
        if exists.succeeded:
            return True
        symlink = self._run(("test", "-L", str(path)))
        if symlink.returncode not in {0, 1}:
            raise DeploymentError(DeploymentErrorCode.REMOTE_COMMAND_FAILED, "Remote release state is unavailable.")
        if symlink.succeeded:
            raise DeploymentError(DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE, "Remote release path is a symlink.")
        return False

    def _ensure_directories(self, paths: tuple[PurePosixPath, ...], *, expected_uid: int) -> None:
        for path in paths:
            if not self._node_exists(path):
                created = self._run(("mkdir", "-m", "700", "--", str(path)))
                if not created.succeeded and not self._node_exists(path):
                    raise DeploymentError(
                        DeploymentErrorCode.REMOTE_COMMAND_FAILED,
                        "Remote deployment directory could not be created safely.",
                    )
            self._verify_metadata((path,), expected_uid=expected_uid, expected_mode=0o700, directory=True)

    def _verify_release(
        self,
        root: PurePosixPath,
        bundle: DeploymentBundle,
        *,
        expected_uid: int,
    ) -> None:
        expected_entries = {_PACKAGE_DIRECTORY.as_posix(): "d", _MANIFEST_NAME.as_posix(): "f"}
        expected_entries.update({file.path.as_posix(): "f" for file in bundle.files})
        result = self._run(("find", str(root), "-mindepth", "1", "-printf", "%P\\0%y\\0"))
        self._require_success(
            result,
            code=DeploymentErrorCode.REMOTE_CONTENT_MISMATCH,
            message="Remote deployment contents could not be enumerated.",
        )
        if _decode_find_entries(result.stdout) != expected_entries:
            raise DeploymentError(
                DeploymentErrorCode.REMOTE_CONTENT_MISMATCH,
                "Remote deployment contains missing or unexpected entries.",
            )
        directories = (root, root / _PACKAGE_DIRECTORY)
        file_paths = (root / _MANIFEST_NAME, *(root / file.path for file in bundle.files))
        self._verify_metadata(directories, expected_uid=expected_uid, expected_mode=0o700, directory=True)
        self._verify_metadata(file_paths, expected_uid=expected_uid, expected_mode=0o600, directory=False)
        expected_hashes = (hashlib.sha256(bundle.manifest_bytes).hexdigest(), *(file.sha256 for file in bundle.files))
        hash_result = self._run(("sha256sum", "--", *(str(path) for path in file_paths)))
        self._require_success(
            hash_result,
            code=DeploymentErrorCode.REMOTE_CONTENT_MISMATCH,
            message="Remote deployment digests could not be read.",
        )
        if _decode_sha256_lines(hash_result.stdout, expected_count=len(file_paths)) != expected_hashes:
            raise DeploymentError(
                DeploymentErrorCode.REMOTE_CONTENT_MISMATCH,
                "Remote deployment digest verification failed.",
            )

    def _verify_new_release(
        self,
        root: PurePosixPath,
        bundle: DeploymentBundle,
        *,
        expected_uid: int,
    ) -> None:
        """Boundedly re-read content just written by this deployment."""

        for attempt in range(_NEW_RELEASE_VERIFY_ATTEMPTS):
            try:
                self._verify_release(root, bundle, expected_uid=expected_uid)
            except DeploymentError as error:
                if (
                    error.code is not DeploymentErrorCode.REMOTE_CONTENT_MISMATCH
                    or attempt + 1 == _NEW_RELEASE_VERIFY_ATTEMPTS
                ):
                    raise
                time.sleep(_NEW_RELEASE_VERIFY_INTERVAL_SECONDS)
            else:
                return
        raise RuntimeError("new release verification attempt bound was not enforced")  # pragma: no cover

    def _verify_metadata(
        self,
        paths: tuple[PurePosixPath, ...],
        *,
        expected_uid: int,
        expected_mode: int,
        directory: bool,
    ) -> None:
        result = self._run(("stat", "--printf=%F\\0%u\\0%a\\0", "--", *(str(path) for path in paths)))
        self._require_success(
            result,
            code=DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE,
            message="Remote deployment metadata could not be verified.",
        )
        records = _decode_stat_records(result.stdout, expected_count=len(paths))
        for kind, uid, mode in records:
            valid_kind = kind == "directory" if directory else kind.startswith("regular")
            if not valid_kind or uid != expected_uid or mode != expected_mode:
                raise DeploymentError(
                    DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE,
                    "Remote deployment ownership, type, or mode is unsafe.",
                )

    def _validate_bundle_for_runner(self, bundle: DeploymentBundle) -> None:
        if not isinstance(bundle, DeploymentBundle):
            raise TypeError("bundle must be a DeploymentBundle")
        profile = self._runner.profile
        if bundle.layout.remote_root != profile.remote_root or bundle.layout.profile_scope != profile.scope_key:
            raise DeploymentError(
                DeploymentErrorCode.INVALID_BUNDLE,
                "Deployment bundle does not belong to the runner profile.",
            )

    @staticmethod
    def _require_success(
        result: SSHCommandResult,
        *,
        code: DeploymentErrorCode,
        message: str,
    ) -> None:
        if not result.succeeded:
            raise DeploymentError(code, message)

    @staticmethod
    def _result(state: DeploymentState, bundle: DeploymentBundle, *, started: float) -> DeploymentResult:
        return DeploymentResult(
            state=state,
            release_root=bundle.layout.release_root,
            bundle_sha256=bundle.bundle_sha256,
            file_count=len(bundle.files),
            duration_seconds=max(0.0, time.monotonic() - started),
        )


def _validate_client_id(value: str) -> str:
    if not isinstance(value, str) or not _CLIENT_ID_PATTERN.fullmatch(value):
        raise ValueError("client_id must contain 1..64 lowercase letters, digits, underscores, or hyphens")
    return value


def _valid_source_filename(name: str) -> bool:
    return name == "py.typed" or _SOURCE_FILE_PATTERN.fullmatch(name) is not None


def _validate_source_directory(value: str | os.PathLike[str]) -> Path:
    try:
        path = Path(value)
    except TypeError:
        raise TypeError("source_directory must be path-like") from None
    if not path.is_absolute():
        raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source must be an absolute directory.")
    try:
        metadata = path.lstat()
    except OSError:
        raise DeploymentError(
            DeploymentErrorCode.INVALID_SOURCE, "Deployment source directory is unavailable."
        ) from None
    if not stat.S_ISDIR(metadata.st_mode) or _metadata_is_reparse(metadata):
        raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source must be a real directory.")
    return path


def _require_regular_source_file(path: Path) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source entry is unavailable.") from None
    if not stat.S_ISREG(metadata.st_mode) or _metadata_is_reparse(metadata):
        raise DeploymentError(DeploymentErrorCode.INVALID_SOURCE, "Deployment source entry must be a regular file.")
    return metadata


def _metadata_is_reparse(metadata: os.stat_result) -> bool:
    file_attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_attribute = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(file_attributes & reparse_attribute) or stat.S_ISLNK(metadata.st_mode)


def _manifest_file_record(file: DeploymentFile) -> dict[str, object]:
    return {
        "mode": "0600",
        "path": file.path.as_posix(),
        "sha256": file.sha256,
        "size_bytes": file.size_bytes,
    }


def _canonical_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n").encode("ascii")


def _build_archive(members: list[tuple[DeploymentFile, bytes]], manifest_bytes: bytes) -> bytes:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        directory = _tar_info(_PACKAGE_DIRECTORY.as_posix(), mode=0o700, size=0)
        directory.type = tarfile.DIRTYPE
        archive.addfile(directory)
        manifest = _tar_info(_MANIFEST_NAME.as_posix(), mode=0o600, size=len(manifest_bytes))
        archive.addfile(manifest, io.BytesIO(manifest_bytes))
        for file, content in members:
            info = _tar_info(file.path.as_posix(), mode=file.mode, size=len(content))
            archive.addfile(info, io.BytesIO(content))
    return stream.getvalue()


def _tar_info(name: str, *, mode: int, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name=name)
    info.mode = mode
    info.size = size
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    return info


def _validate_bundle_archive(bundle: DeploymentBundle) -> None:
    expected: dict[str, tuple[str, int, bytes | DeploymentFile | None]] = {
        _PACKAGE_DIRECTORY.as_posix(): ("d", 0o700, None),
        _MANIFEST_NAME.as_posix(): ("f", 0o600, bundle.manifest_bytes),
    }
    expected.update({file.path.as_posix(): ("f", file.mode, file) for file in bundle.files})
    try:
        with tarfile.open(fileobj=io.BytesIO(bundle.archive_bytes), mode="r:") as archive:
            members = archive.getmembers()
            if len(members) != len(expected) or len({member.name for member in members}) != len(members):
                raise ValueError("archive member set mismatch")
            for member in members:
                wanted = expected.get(member.name)
                if wanted is None:
                    raise ValueError("archive contains an unexpected path")
                kind, mode, expected_content = wanted
                if member.mode != mode or (kind == "d") is not member.isdir() or (kind == "f") is not member.isfile():
                    raise ValueError("archive member metadata mismatch")
                if kind == "d":
                    continue
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise ValueError("archive file content unavailable")
                content = extracted.read(MAX_DEPLOYMENT_FILE_BYTES + len(bundle.manifest_bytes) + 1)
                if isinstance(expected_content, bytes):
                    if content != expected_content:
                        raise ValueError("archive manifest mismatch")
                elif isinstance(expected_content, DeploymentFile):
                    if (
                        len(content) != expected_content.size_bytes
                        or hashlib.sha256(content).hexdigest() != expected_content.sha256
                    ):
                        raise ValueError("archive file digest mismatch")
                else:  # pragma: no cover - fixed expected registry
                    raise RuntimeError("unexpected archive validation record")
    except (OSError, tarfile.TarError, ValueError):
        raise DeploymentError(DeploymentErrorCode.INVALID_BUNDLE, "Deployment archive validation failed.") from None


def _decode_find_entries(raw: bytes) -> dict[str, str]:
    parts = raw.split(b"\0")
    if not parts or parts[-1] != b"" or len(parts[:-1]) % 2:
        raise DeploymentError(DeploymentErrorCode.REMOTE_CONTENT_MISMATCH, "Remote entry listing is malformed.")
    result: dict[str, str] = {}
    try:
        for index in range(0, len(parts) - 1, 2):
            path = parts[index].decode("ascii", errors="strict")
            kind = parts[index + 1].decode("ascii", errors="strict")
            if path in result or not path:
                raise ValueError("duplicate or empty remote path")
            result[path] = kind
    except (UnicodeDecodeError, ValueError):
        raise DeploymentError(
            DeploymentErrorCode.REMOTE_CONTENT_MISMATCH, "Remote entry listing is malformed."
        ) from None
    return result


def _decode_stat_records(raw: bytes, *, expected_count: int) -> tuple[tuple[str, int, int], ...]:
    parts = raw.split(b"\0")
    if not parts or parts[-1] != b"" or len(parts[:-1]) != expected_count * 3:
        raise DeploymentError(DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE, "Remote metadata response is malformed.")
    records: list[tuple[str, int, int]] = []
    try:
        for index in range(0, len(parts) - 1, 3):
            kind = parts[index].decode("ascii", errors="strict")
            uid = int(parts[index + 1].decode("ascii", errors="strict"))
            mode = int(parts[index + 2].decode("ascii", errors="strict"), 8)
            records.append((kind, uid, mode))
    except (UnicodeDecodeError, ValueError):
        raise DeploymentError(
            DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE, "Remote metadata response is malformed."
        ) from None
    return tuple(records)


def _decode_sha256_lines(raw: bytes, *, expected_count: int) -> tuple[str, ...]:
    lines = raw.splitlines()
    if len(lines) != expected_count:
        raise DeploymentError(DeploymentErrorCode.REMOTE_CONTENT_MISMATCH, "Remote digest response is malformed.")
    digests: list[str] = []
    for line in lines:
        try:
            digest = line[:64].decode("ascii", errors="strict")
        except UnicodeDecodeError:
            raise DeploymentError(
                DeploymentErrorCode.REMOTE_CONTENT_MISMATCH,
                "Remote digest response is malformed.",
            ) from None
        if len(line) < 66 or line[64:66] not in {b"  ", b" *"} or not _DIGEST_PATTERN.fullmatch(digest):
            raise DeploymentError(DeploymentErrorCode.REMOTE_CONTENT_MISMATCH, "Remote digest response is malformed.")
        digests.append(digest)
    return tuple(digests)


__all__ = [
    "DEFAULT_DEPLOYMENT_TIMEOUT_SECONDS",
    "DEPLOYMENT_SCHEMA",
    "MAX_DEPLOYMENT_FILES",
    "MAX_DEPLOYMENT_FILE_BYTES",
    "MAX_DEPLOYMENT_TIMEOUT_SECONDS",
    "MAX_DEPLOYMENT_TOTAL_BYTES",
    "DeploymentBundle",
    "DeploymentError",
    "DeploymentErrorCode",
    "DeploymentFile",
    "DeploymentLayout",
    "DeploymentManager",
    "DeploymentResult",
    "DeploymentState",
    "build_deployment_bundle",
]
