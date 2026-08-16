"""Pure filesystem discovery for one explicit ADS 2025 installation root."""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Final

SIMULATOR_RUNTIME_SCHEMA: Final = "ads-bridge-simulator-runtime/1"
ADS_2025_LAYOUT_ID: Final = "keysight-ads-2025-linux-x86_64/1"
MAX_LAYOUT_ID_CODEPOINTS: Final = 128
MAX_RELATIVE_CANDIDATES: Final = 8
MAX_VERSION_FILE_BYTES: Final = 256

_LAYOUT_ID_PATTERN: Final = re.compile(r"^[a-z0-9][a-z0-9._/-]*$")
_ADS_VERSION_PATTERN: Final = re.compile(r"^\d{4}\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")


def _validated_relative_path(value: str) -> str:
    if not value or len(value) > 512 or "\\" in value or any(ord(character) < 32 for character in value):
        raise ValueError("runtime candidate must be a bounded POSIX relative path")
    parsed = PurePosixPath(value)
    if parsed.is_absolute() or parsed.as_posix() != value or any(part in {"", ".", ".."} for part in parsed.parts):
        raise ValueError("runtime candidate must be canonical and remain below the install root")
    return value


class RuntimeCapability(StrEnum):
    """Files discoverable without executing ADS or loading its environment."""

    HPEESOFSIM = "hpeesofsim"
    BUNDLED_PYTHON = "bundled_python"
    DATASET_EXPORT = "dataset_export"
    DATASET_DUMP = "dataset_dump"
    SIMULATOR_BOOT_SCRIPT = "simulator_boot_script"
    ADS_BOOT_SCRIPT = "ads_boot_script"
    EESOF_BOOT_SCRIPT = "eesof_boot_script"


class RuntimeAvailability(StrEnum):
    """Conservative discovery result for one capability or version."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class RuntimeCandidateFailureCode(StrEnum):
    """Stable reason one fixed relative candidate was not selected."""

    NOT_FOUND = "not_found"
    SYMLINK_DISALLOWED = "symlink_disallowed"
    OUTSIDE_INSTALL_ROOT = "outside_install_root"
    NOT_REGULAR_FILE = "not_regular_file"
    NOT_EXECUTABLE = "not_executable"
    METADATA_UNAVAILABLE = "metadata_unavailable"


class RuntimeVersionFailureCode(StrEnum):
    """Stable reason ADS version evidence was unavailable or invalid."""

    NOT_FOUND = "not_found"
    FILE_UNAVAILABLE = "file_unavailable"
    CONTENT_TOO_LARGE = "content_too_large"
    INVALID_ENCODING = "invalid_encoding"
    INVALID_CONTENT = "invalid_content"
    READ_FAILED = "read_failed"


class RuntimeRootErrorCode(StrEnum):
    """Stable reason an explicit ADS install root was refused."""

    INVALID_TYPE = "invalid_type"
    NOT_ABSOLUTE = "not_absolute"
    FILESYSTEM_ROOT_DISALLOWED = "filesystem_root_disallowed"
    NOT_FOUND = "not_found"
    NOT_DIRECTORY = "not_directory"
    NOT_CANONICAL = "not_canonical"
    SYMLINK_DISALLOWED = "symlink_disallowed"
    METADATA_UNAVAILABLE = "metadata_unavailable"


class RuntimeRootError(ValueError):
    """The caller-supplied install root failed before capability discovery."""

    def __init__(self, code: RuntimeRootErrorCode, safe_message: str) -> None:
        """Store a stable code and bounded diagnostic without probing another root."""

        if not isinstance(code, RuntimeRootErrorCode):
            raise TypeError("runtime root error code must be a RuntimeRootErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("runtime root error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


@dataclass(frozen=True)
class RuntimeCapabilitySpec:
    """Ordered fixed relative candidates for one ADS runtime capability."""

    capability: RuntimeCapability
    relative_candidates: tuple[str, ...]
    executable_required: bool = True

    def __post_init__(self) -> None:
        """Reject absolute, traversing, duplicated, or unbounded candidates."""

        if not isinstance(self.capability, RuntimeCapability):
            raise TypeError("runtime capability spec requires a RuntimeCapability")
        if (
            not isinstance(self.relative_candidates, tuple)
            or not 1 <= len(self.relative_candidates) <= MAX_RELATIVE_CANDIDATES
            or not all(isinstance(value, str) for value in self.relative_candidates)
        ):
            raise ValueError("runtime relative candidates must be a bounded tuple of strings")
        normalized = tuple(_validated_relative_path(value) for value in self.relative_candidates)
        if len(set(normalized)) != len(normalized):
            raise ValueError("runtime relative candidates must be unique")
        if type(self.executable_required) is not bool:
            raise TypeError("runtime executable_required must be a boolean")
        object.__setattr__(self, "relative_candidates", normalized)


@dataclass(frozen=True)
class AdsRuntimeLayout:
    """Immutable candidate layout for one explicitly named ADS release family."""

    layout_id: str
    expected_version_major: int
    capabilities: tuple[RuntimeCapabilitySpec, ...]
    version_candidates: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate a bounded layout without accessing the filesystem."""

        if (
            not isinstance(self.layout_id, str)
            or not 1 <= len(self.layout_id) <= MAX_LAYOUT_ID_CODEPOINTS
            or _LAYOUT_ID_PATTERN.fullmatch(self.layout_id) is None
        ):
            raise ValueError("runtime layout_id must be a bounded lowercase identifier")
        if type(self.expected_version_major) is not int or not 1 <= self.expected_version_major <= 9999:
            raise ValueError("runtime expected_version_major is invalid")
        if not isinstance(self.capabilities, tuple) or not self.capabilities:
            raise ValueError("runtime layout requires a non-empty capability tuple")
        if not all(isinstance(value, RuntimeCapabilitySpec) for value in self.capabilities):
            raise TypeError("runtime layout capabilities must contain RuntimeCapabilitySpec values")
        identities = tuple(value.capability for value in self.capabilities)
        if len(set(identities)) != len(identities):
            raise ValueError("runtime layout capability identities must be unique")
        if (
            not isinstance(self.version_candidates, tuple)
            or not 1 <= len(self.version_candidates) <= MAX_RELATIVE_CANDIDATES
            or not all(isinstance(value, str) for value in self.version_candidates)
        ):
            raise ValueError("runtime version candidates must be a bounded tuple of strings")
        normalized_versions = tuple(_validated_relative_path(value) for value in self.version_candidates)
        if len(set(normalized_versions)) != len(normalized_versions):
            raise ValueError("runtime version candidates must be unique")
        object.__setattr__(self, "version_candidates", normalized_versions)


ADS_2025_LAYOUT: Final = AdsRuntimeLayout(
    layout_id=ADS_2025_LAYOUT_ID,
    expected_version_major=2025,
    capabilities=(
        RuntimeCapabilitySpec(RuntimeCapability.HPEESOFSIM, ("bin/hpeesofsim",)),
        RuntimeCapabilitySpec(
            RuntimeCapability.BUNDLED_PYTHON,
            ("tools/python/bin/python3.12", "tools/python/bin/python3"),
        ),
        RuntimeCapabilitySpec(RuntimeCapability.DATASET_EXPORT, ("bin/ds_export",)),
        RuntimeCapabilitySpec(RuntimeCapability.DATASET_DUMP, ("bin/dsdump",)),
        RuntimeCapabilitySpec(RuntimeCapability.SIMULATOR_BOOT_SCRIPT, ("bin/sim-bootscript.sh",)),
        RuntimeCapabilitySpec(RuntimeCapability.ADS_BOOT_SCRIPT, ("bin/bootscript.sh",)),
        RuntimeCapabilitySpec(RuntimeCapability.EESOF_BOOT_SCRIPT, ("bin/eesofboot.sh",)),
    ),
    version_candidates=("bin/semver.txt",),
)


@dataclass(frozen=True)
class InstallRootMetadata:
    """Canonical metadata for the caller-selected ADS install directory."""

    canonical_path: str
    owner_uid: int
    owner_gid: int
    mode: int
    device: int
    inode: int
    link_count: int

    def to_dict(self) -> dict[str, object]:
        """Return stable JSON-safe install-root metadata."""

        return {
            "canonical_path": self.canonical_path,
            "owner_uid": self.owner_uid,
            "owner_gid": self.owner_gid,
            "mode": self.mode,
            "device": self.device,
            "inode": self.inode,
            "link_count": self.link_count,
            "is_directory": True,
            "is_symlink": False,
        }


@dataclass(frozen=True)
class RuntimeFileMetadata:
    """Metadata for a verified regular, non-symlink file under the install root."""

    relative_path: str
    canonical_path: str
    owner_uid: int
    owner_gid: int
    mode: int
    size: int
    device: int
    inode: int
    link_count: int
    executable: bool

    def to_dict(self) -> dict[str, object]:
        """Return stable JSON-safe file metadata without reading file contents."""

        return {
            "relative_path": self.relative_path,
            "canonical_path": self.canonical_path,
            "owner_uid": self.owner_uid,
            "owner_gid": self.owner_gid,
            "mode": self.mode,
            "size": self.size,
            "device": self.device,
            "inode": self.inode,
            "link_count": self.link_count,
            "executable": self.executable,
            "is_regular_file": True,
            "is_symlink": False,
        }


@dataclass(frozen=True)
class RuntimeCandidateFailure:
    """Value-free failure for one exact relative candidate."""

    relative_path: str
    code: RuntimeCandidateFailureCode

    def to_dict(self) -> dict[str, str]:
        """Return the bounded candidate failure representation."""

        return {"relative_path": self.relative_path, "code": self.code.value}


@dataclass(frozen=True)
class RuntimeCapabilityResolution:
    """Selected metadata or exhaustive failures for one fixed capability."""

    capability: RuntimeCapability
    availability: RuntimeAvailability
    selected: RuntimeFileMetadata | None
    failures: tuple[RuntimeCandidateFailure, ...]

    def __post_init__(self) -> None:
        """Keep available and unavailable claims mutually exclusive."""

        if not isinstance(self.capability, RuntimeCapability):
            raise TypeError("capability resolution requires a RuntimeCapability")
        if not isinstance(self.availability, RuntimeAvailability):
            raise TypeError("capability availability must be a RuntimeAvailability")
        if not isinstance(self.failures, tuple) or not all(
            isinstance(value, RuntimeCandidateFailure) for value in self.failures
        ):
            raise TypeError("capability failures must contain RuntimeCandidateFailure values")
        if self.availability is RuntimeAvailability.AVAILABLE:
            if not isinstance(self.selected, RuntimeFileMetadata):
                raise ValueError("available runtime capabilities require selected metadata")
        elif self.selected is not None or not self.failures:
            raise ValueError("unavailable runtime capabilities require failures and no selected file")

    def to_dict(self) -> dict[str, object]:
        """Return the stable capability result."""

        return {
            "capability": self.capability.value,
            "availability": self.availability.value,
            "selected": None if self.selected is None else self.selected.to_dict(),
            "failures": [value.to_dict() for value in self.failures],
        }


@dataclass(frozen=True)
class RuntimeVersionResolution:
    """Verified ADS version text and its source metadata, or a typed failure."""

    availability: RuntimeAvailability
    version: str | None
    source: RuntimeFileMetadata | None
    failure_code: RuntimeVersionFailureCode | None

    def __post_init__(self) -> None:
        """Reject version claims without a verified evidence file."""

        if not isinstance(self.availability, RuntimeAvailability):
            raise TypeError("version availability must be a RuntimeAvailability")
        if self.availability is RuntimeAvailability.AVAILABLE:
            if not isinstance(self.version, str) or not isinstance(self.source, RuntimeFileMetadata):
                raise ValueError("available ADS versions require value and source metadata")
            if self.failure_code is not None:
                raise ValueError("available ADS versions cannot carry a failure code")
        elif self.version is not None or not isinstance(self.failure_code, RuntimeVersionFailureCode):
            raise ValueError("unavailable ADS versions require one typed failure and no value")

    def to_dict(self) -> dict[str, object]:
        """Return the stable version evidence result."""

        return {
            "availability": self.availability.value,
            "version": self.version,
            "source": None if self.source is None else self.source.to_dict(),
            "failure_code": None if self.failure_code is None else self.failure_code.value,
        }


@dataclass(frozen=True)
class AdsRuntimeResolution:
    """Offline discovery result that makes no execution or license claim."""

    layout_id: str
    install_root: InstallRootMetadata
    version: RuntimeVersionResolution
    capabilities: tuple[RuntimeCapabilityResolution, ...]

    def __post_init__(self) -> None:
        """Require one ordered result per unique configured capability."""

        if not isinstance(self.layout_id, str):
            raise TypeError("runtime result layout_id must be a string")
        if not isinstance(self.install_root, InstallRootMetadata):
            raise TypeError("runtime result install_root must be InstallRootMetadata")
        if not isinstance(self.version, RuntimeVersionResolution):
            raise TypeError("runtime result version must be RuntimeVersionResolution")
        if (
            not isinstance(self.capabilities, tuple)
            or not self.capabilities
            or not all(isinstance(value, RuntimeCapabilityResolution) for value in self.capabilities)
        ):
            raise TypeError("runtime result capabilities must be a non-empty resolution tuple")
        identities = tuple(value.capability for value in self.capabilities)
        if len(set(identities)) != len(identities):
            raise ValueError("runtime result capabilities must be unique")

    def capability(self, capability: RuntimeCapability) -> RuntimeCapabilityResolution:
        """Return one exact configured capability result."""

        if not isinstance(capability, RuntimeCapability):
            raise TypeError("runtime capability lookup requires a RuntimeCapability")
        for resolution in self.capabilities:
            if resolution.capability is capability:
                return resolution
        raise KeyError(capability)

    def to_dict(self) -> dict[str, object]:
        """Return the stable resolver schema without claiming runtime readiness."""

        return {
            "schema": SIMULATOR_RUNTIME_SCHEMA,
            "layout_id": self.layout_id,
            "install_root": self.install_root.to_dict(),
            "version": self.version.to_dict(),
            "capabilities": [value.to_dict() for value in self.capabilities],
            "executed": False,
            "environment_loaded": False,
            "license_checked": False,
        }


class AdsRuntimeResolver:
    """Resolve only fixed files below one explicit canonical install root."""

    def __init__(self, layout: AdsRuntimeLayout = ADS_2025_LAYOUT) -> None:
        """Bind discovery to an immutable, prevalidated layout."""

        if not isinstance(layout, AdsRuntimeLayout):
            raise TypeError("ADS runtime resolver requires an AdsRuntimeLayout")
        self._layout = layout

    def resolve(self, install_root: str | os.PathLike[str]) -> AdsRuntimeResolution:
        """Inspect an explicit install root without executing or modifying anything."""

        root, root_metadata = _resolve_install_root(install_root)
        capabilities = tuple(self._resolve_capability(root, spec) for spec in self._layout.capabilities)
        version = self._resolve_version(root)
        return AdsRuntimeResolution(
            layout_id=self._layout.layout_id,
            install_root=root_metadata,
            version=version,
            capabilities=capabilities,
        )

    @staticmethod
    def _resolve_capability(root: Path, spec: RuntimeCapabilitySpec) -> RuntimeCapabilityResolution:
        failures: list[RuntimeCandidateFailure] = []
        for relative_path in spec.relative_candidates:
            metadata, failure = _inspect_candidate(
                root,
                relative_path,
                executable_required=spec.executable_required,
            )
            if metadata is not None:
                return RuntimeCapabilityResolution(
                    capability=spec.capability,
                    availability=RuntimeAvailability.AVAILABLE,
                    selected=metadata,
                    failures=tuple(failures),
                )
            if failure is None:
                raise AssertionError("candidate inspection returned neither metadata nor failure")
            failures.append(failure)
        return RuntimeCapabilityResolution(
            capability=spec.capability,
            availability=RuntimeAvailability.UNAVAILABLE,
            selected=None,
            failures=tuple(failures),
        )

    def _resolve_version(self, root: Path) -> RuntimeVersionResolution:
        existing_source: RuntimeFileMetadata | None = None
        saw_unavailable = False
        for relative_path in self._layout.version_candidates:
            metadata, failure = _inspect_candidate(root, relative_path, executable_required=False)
            if metadata is None:
                if failure is not None and failure.code is not RuntimeCandidateFailureCode.NOT_FOUND:
                    saw_unavailable = True
                continue
            existing_source = metadata
            try:
                content = _read_bounded_file(
                    Path(metadata.canonical_path),
                    MAX_VERSION_FILE_BYTES,
                    expected=metadata,
                )
            except _FileTooLargeError:
                return RuntimeVersionResolution(
                    RuntimeAvailability.UNAVAILABLE,
                    None,
                    metadata,
                    RuntimeVersionFailureCode.CONTENT_TOO_LARGE,
                )
            except OSError:
                return RuntimeVersionResolution(
                    RuntimeAvailability.UNAVAILABLE,
                    None,
                    metadata,
                    RuntimeVersionFailureCode.READ_FAILED,
                )
            try:
                version = content.decode("ascii").strip()
            except UnicodeDecodeError:
                return RuntimeVersionResolution(
                    RuntimeAvailability.UNAVAILABLE,
                    None,
                    metadata,
                    RuntimeVersionFailureCode.INVALID_ENCODING,
                )
            expected_prefix = f"{self._layout.expected_version_major}."
            if not version.startswith(expected_prefix) or _ADS_VERSION_PATTERN.fullmatch(version) is None:
                return RuntimeVersionResolution(
                    RuntimeAvailability.UNAVAILABLE,
                    None,
                    metadata,
                    RuntimeVersionFailureCode.INVALID_CONTENT,
                )
            return RuntimeVersionResolution(RuntimeAvailability.AVAILABLE, version, metadata, None)
        failure_code = (
            RuntimeVersionFailureCode.FILE_UNAVAILABLE if saw_unavailable else RuntimeVersionFailureCode.NOT_FOUND
        )
        return RuntimeVersionResolution(
            RuntimeAvailability.UNAVAILABLE,
            None,
            existing_source,
            failure_code,
        )


class _FileTooLargeError(ValueError):
    pass


def _resolve_install_root(
    value: str | os.PathLike[str],
) -> tuple[Path, InstallRootMetadata]:
    if not isinstance(value, (str, os.PathLike)):
        raise RuntimeRootError(RuntimeRootErrorCode.INVALID_TYPE, "The ADS install root must be a path string.")
    try:
        supplied = Path(value)
    except (TypeError, ValueError):
        raise RuntimeRootError(RuntimeRootErrorCode.INVALID_TYPE, "The ADS install root is not a valid path.") from None
    if not supplied.is_absolute():
        raise RuntimeRootError(RuntimeRootErrorCode.NOT_ABSOLUTE, "The ADS install root must be absolute.")
    if supplied.parent == supplied:
        raise RuntimeRootError(
            RuntimeRootErrorCode.FILESYSTEM_ROOT_DISALLOWED,
            "A filesystem root cannot be used as an ADS install root.",
        )
    try:
        supplied_stat = supplied.lstat()
    except FileNotFoundError:
        raise RuntimeRootError(RuntimeRootErrorCode.NOT_FOUND, "The ADS install root does not exist.") from None
    except OSError:
        raise RuntimeRootError(
            RuntimeRootErrorCode.METADATA_UNAVAILABLE,
            "The ADS install root metadata could not be read.",
        ) from None
    if stat.S_ISLNK(supplied_stat.st_mode):
        raise RuntimeRootError(
            RuntimeRootErrorCode.SYMLINK_DISALLOWED,
            "The ADS install root must not be a symbolic link.",
        )
    if not stat.S_ISDIR(supplied_stat.st_mode):
        raise RuntimeRootError(RuntimeRootErrorCode.NOT_DIRECTORY, "The ADS install root must be a directory.")
    try:
        canonical = supplied.resolve(strict=True)
    except OSError:
        raise RuntimeRootError(
            RuntimeRootErrorCode.METADATA_UNAVAILABLE,
            "The ADS install root could not be resolved.",
        ) from None
    if supplied != canonical:
        raise RuntimeRootError(
            RuntimeRootErrorCode.NOT_CANONICAL,
            "The ADS install root must be supplied in canonical form without linked parents.",
        )
    return canonical, InstallRootMetadata(
        canonical_path=str(canonical),
        owner_uid=supplied_stat.st_uid,
        owner_gid=supplied_stat.st_gid,
        mode=stat.S_IMODE(supplied_stat.st_mode),
        device=supplied_stat.st_dev,
        inode=supplied_stat.st_ino,
        link_count=supplied_stat.st_nlink,
    )


def _inspect_candidate(
    root: Path,
    relative_path: str,
    *,
    executable_required: bool,
) -> tuple[RuntimeFileMetadata | None, RuntimeCandidateFailure | None]:
    candidate = root.joinpath(*PurePosixPath(relative_path).parts)
    try:
        candidate_stat = candidate.lstat()
    except FileNotFoundError:
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.NOT_FOUND)
    except OSError:
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.METADATA_UNAVAILABLE)
    if stat.S_ISLNK(candidate_stat.st_mode):
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.SYMLINK_DISALLOWED)
    if not stat.S_ISREG(candidate_stat.st_mode):
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.NOT_REGULAR_FILE)
    try:
        canonical = candidate.resolve(strict=True)
    except OSError:
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.METADATA_UNAVAILABLE)
    if candidate != canonical or not _is_below(canonical, root):
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.OUTSIDE_INSTALL_ROOT)
    try:
        resolved_stat = canonical.stat()
    except OSError:
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.METADATA_UNAVAILABLE)
    if (
        not stat.S_ISREG(resolved_stat.st_mode)
        or resolved_stat.st_dev != candidate_stat.st_dev
        or resolved_stat.st_ino != candidate_stat.st_ino
    ):
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.METADATA_UNAVAILABLE)
    mode = stat.S_IMODE(candidate_stat.st_mode)
    executable = os.access(candidate, os.X_OK) if os.name == "nt" else bool(mode & 0o111)
    if executable_required and not executable:
        return None, RuntimeCandidateFailure(relative_path, RuntimeCandidateFailureCode.NOT_EXECUTABLE)
    return (
        RuntimeFileMetadata(
            relative_path=relative_path,
            canonical_path=str(canonical),
            owner_uid=candidate_stat.st_uid,
            owner_gid=candidate_stat.st_gid,
            mode=mode,
            size=candidate_stat.st_size,
            device=candidate_stat.st_dev,
            inode=candidate_stat.st_ino,
            link_count=candidate_stat.st_nlink,
            executable=executable,
        ),
        None,
    )


def _is_below(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return path != root


def _read_bounded_file(path: Path, maximum: int, *, expected: RuntimeFileMetadata) -> bytes:
    with path.open("rb") as stream:
        opened_stat = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(opened_stat.st_mode)
            or opened_stat.st_dev != expected.device
            or opened_stat.st_ino != expected.inode
        ):
            raise OSError("version evidence changed during inspection")
        content = stream.read(maximum + 1)
    if len(content) > maximum:
        raise _FileTooLargeError
    return content


def iter_available_files(resolution: AdsRuntimeResolution) -> Iterable[RuntimeFileMetadata]:
    """Yield verified capability files in deterministic layout order."""

    if not isinstance(resolution, AdsRuntimeResolution):
        raise TypeError("available-file iteration requires an AdsRuntimeResolution")
    for capability in resolution.capabilities:
        if capability.selected is not None:
            yield capability.selected


__all__ = [
    "ADS_2025_LAYOUT",
    "ADS_2025_LAYOUT_ID",
    "MAX_LAYOUT_ID_CODEPOINTS",
    "MAX_RELATIVE_CANDIDATES",
    "MAX_VERSION_FILE_BYTES",
    "SIMULATOR_RUNTIME_SCHEMA",
    "AdsRuntimeLayout",
    "AdsRuntimeResolution",
    "AdsRuntimeResolver",
    "InstallRootMetadata",
    "RuntimeAvailability",
    "RuntimeCandidateFailure",
    "RuntimeCandidateFailureCode",
    "RuntimeCapability",
    "RuntimeCapabilityResolution",
    "RuntimeCapabilitySpec",
    "RuntimeFileMetadata",
    "RuntimeRootError",
    "RuntimeRootErrorCode",
    "RuntimeVersionFailureCode",
    "RuntimeVersionResolution",
    "iter_available_files",
]
