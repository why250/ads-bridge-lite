"""Private atomic write-ahead reconciliation state for parameter writes."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import stat
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any, Final
from uuid import UUID

from ads_bridge.catalog import CatalogReference
from ads_bridge.parameter_validation import ParameterTarget

PARAMETER_RECONCILIATION_SCHEMA: Final = "ads-bridge-parameter-reconciliation/1"
MAX_PARAMETER_RECONCILIATION_BYTES: Final = 64 * 1024
MAX_PARAMETER_RECONCILIATION_ENTRIES: Final = 128

_MAX_GENERATION: Final = (1 << 63) - 1
_SHA256_LENGTH: Final = 64
_HEX_DIGITS: Final = frozenset("0123456789abcdef")
_PROCESS_LOCKS_GUARD: Final = threading.Lock()
_PROCESS_LOCKS: Final[dict[str, threading.RLock]] = {}


class ParameterReconciliationStoreError(RuntimeError):
    """The private reconciliation journal is invalid or unavailable."""


@dataclass(frozen=True)
class _Reservation:
    target: ParameterTarget
    request_id: str
    request_sha256: str


@dataclass(frozen=True)
class _Journal:
    generation: int
    entries: dict[str, _Reservation]


@dataclass(frozen=True)
class _FileIdentity:
    device: int
    inode: int


def _process_lock(path: Path) -> threading.RLock:
    key = os.path.normcase(os.path.abspath(os.fspath(path)))
    with _PROCESS_LOCKS_GUARD:
        return _PROCESS_LOCKS.setdefault(key, threading.RLock())


class AtomicParameterWriteReconciliationStore:
    """Persist exact target reservations before any ADS host state can change.

    Linux uses a separate stable lock-file inode and ``flock`` around the full
    read/modify/replace critical section. Other hosts retain only process-local
    serialization for offline tests and do not claim cross-process safety.
    """

    def __init__(self, state_file: str | os.PathLike[str]) -> None:
        """Bind one absolute non-root journal path without filesystem effects."""

        path = Path(state_file)
        if not path.is_absolute() or path == Path(path.anchor) or path.name in {"", ".", ".."}:
            raise ValueError("parameter reconciliation state_file must be an absolute non-root file")
        if ".." in path.parts or Path(os.path.normpath(path)) != path:
            raise ValueError("parameter reconciliation state_file must be normalized")
        self._state_file = path
        self._lock_file = path.with_name(f".{path.name}.lock")
        self._process_lock = _process_lock(self._lock_file)

    @property
    def state_file(self) -> Path:
        """Return the exact configured journal path."""

        return self._state_file

    @property
    def lock_file(self) -> Path:
        """Return the stable lock path that is never replaced with the journal."""

        return self._lock_file

    @property
    def cross_process_safe(self) -> bool:
        """Report whether this host supplies the production ``flock`` boundary."""

        return os.name == "posix"

    def blocked_by(self, target: ParameterTarget) -> str | None:
        """Return the unresolved request for an exact target, if any."""

        _require_target(target)
        with self._exclusive():
            entry = self._load_locked().entries.get(_target_sha256(target))
        return None if entry is None else entry.request_id

    def reserve(self, target: ParameterTarget, request_id: str, request_sha256: str) -> str | None:
        """Durably bind an exact target to one server-owned request identity."""

        _require_target(target)
        _require_request_id(request_id)
        _require_sha256(request_sha256, field="request_sha256")
        with self._exclusive():
            journal = self._load_locked()
            key = _target_sha256(target)
            existing = journal.entries.get(key)
            if existing is not None:
                return existing.request_id
            for reservation in journal.entries.values():
                if reservation.request_id == request_id:
                    raise ParameterReconciliationStoreError(
                        "the request identity is already bound to another reconciliation intent"
                    )
            if len(journal.entries) >= MAX_PARAMETER_RECONCILIATION_ENTRIES:
                raise ParameterReconciliationStoreError("the reconciliation journal is full")
            replacement = dict(journal.entries)
            replacement[key] = _Reservation(target, request_id, request_sha256)
            self._save_locked(_Journal(_next_generation(journal.generation), replacement))
        return None

    def finalize_no_change(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        """Remove the exact intent after authoritative no-change evidence."""

        self._finalize(target, request_id, request_sha256)

    def finalize_succeeded(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        """Remove the exact intent after save and independent re-read success."""

        self._finalize(target, request_id, request_sha256)

    def _finalize(self, target: ParameterTarget, request_id: str, request_sha256: str) -> None:
        _require_target(target)
        _require_request_id(request_id)
        _require_sha256(request_sha256, field="request_sha256")
        with self._exclusive():
            journal = self._load_locked()
            key = _target_sha256(target)
            existing = journal.entries.get(key)
            if existing is None or existing.request_id != request_id or existing.request_sha256 != request_sha256:
                raise ParameterReconciliationStoreError("the reconciliation reservation does not match")
            replacement = dict(journal.entries)
            del replacement[key]
            self._save_locked(_Journal(_next_generation(journal.generation), replacement))

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        with self._process_lock:
            parent_identity = self._ensure_parent()
            descriptor = self._open_lock_file(parent_identity)
            fcntl_module: Any | None = None
            try:
                if os.name == "posix":
                    try:
                        fcntl_module = import_module("fcntl")
                        fcntl_module.flock(descriptor, fcntl_module.LOCK_EX)
                    except (ImportError, OSError):
                        raise ParameterReconciliationStoreError(
                            "the reconciliation process lock is unavailable"
                        ) from None
                self._assert_parent_identity(parent_identity)
                _assert_open_file_matches_path(descriptor, self._lock_file, maximum=None)
                yield
                self._assert_parent_identity(parent_identity)
                _assert_open_file_matches_path(descriptor, self._lock_file, maximum=None)
            finally:
                if fcntl_module is not None:
                    with suppress(OSError):
                        fcntl_module.flock(descriptor, fcntl_module.LOCK_UN)
                with suppress(OSError):
                    os.close(descriptor)

    def _ensure_parent(self) -> _FileIdentity:
        parent = self._state_file.parent
        if os.path.lexists(parent):
            metadata = _require_private_directory(parent)
            return _identity(metadata)

        ancestor = parent.parent
        ancestor_metadata = _require_private_directory(ancestor)
        ancestor_identity = _identity(ancestor_metadata)
        try:
            os.mkdir(parent, 0o700)
        except FileExistsError:
            metadata = _require_private_directory(parent)
            return _identity(metadata)
        except OSError:
            raise ParameterReconciliationStoreError("the reconciliation parent could not be created") from None

        descriptor: int | None = None
        try:
            if os.name != "posix":
                metadata = _require_private_directory(parent)
                return _identity(metadata)
            descriptor = _open_directory(parent)
            _fchmod_exact(descriptor, 0o700)
            metadata = os.fstat(descriptor)
            _validate_private_directory_metadata(metadata)
            path_metadata = _require_private_directory(parent)
            if _identity(metadata) != _identity(path_metadata):
                raise ParameterReconciliationStoreError("the reconciliation parent identity changed")
            _fsync_open_directory(descriptor)
            _fsync_directory(ancestor, expected=ancestor_identity)
            return _identity(metadata)
        except ParameterReconciliationStoreError:
            raise
        except OSError:
            raise ParameterReconciliationStoreError("the reconciliation parent could not be secured") from None
        finally:
            if descriptor is not None:
                with suppress(OSError):
                    os.close(descriptor)

    def _assert_parent_identity(self, expected: _FileIdentity) -> None:
        metadata = _require_private_directory(self._state_file.parent)
        if _identity(metadata) != expected:
            raise ParameterReconciliationStoreError("the reconciliation parent identity changed")

    def _open_lock_file(self, parent_identity: _FileIdentity) -> int:
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | _binary_flag() | _nofollow_flag()
        created = False
        try:
            descriptor = os.open(self._lock_file, flags, 0o600)
            created = True
        except FileExistsError:
            expected = _require_private_file(self._lock_file, maximum=None)
            try:
                descriptor = os.open(
                    self._lock_file,
                    os.O_RDWR | _binary_flag() | _nofollow_flag(),
                )
            except OSError:
                raise ParameterReconciliationStoreError("the reconciliation process lock could not be opened") from None
            try:
                _validate_open_file(descriptor, expected, maximum=None)
            except BaseException:
                os.close(descriptor)
                raise
        except OSError:
            raise ParameterReconciliationStoreError("the reconciliation process lock could not be created") from None

        try:
            if created:
                _fchmod_exact(descriptor, 0o600)
                os.fsync(descriptor)
                _validate_open_file(descriptor, os.fstat(descriptor), maximum=None)
                _assert_open_file_matches_path(descriptor, self._lock_file, maximum=None)
                _fsync_directory(self._state_file.parent, expected=parent_identity)
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    def _load_locked(self) -> _Journal:
        path = self._state_file
        if not os.path.lexists(path):
            return _Journal(0, {})
        metadata = _require_private_file(path, maximum=MAX_PARAMETER_RECONCILIATION_BYTES)
        descriptor: int | None = None
        try:
            descriptor = os.open(path, os.O_RDONLY | _binary_flag() | _nofollow_flag())
            _validate_open_file(descriptor, metadata, maximum=MAX_PARAMETER_RECONCILIATION_BYTES)
            raw = _read_bounded(descriptor)
            _validate_open_file(descriptor, metadata, maximum=MAX_PARAMETER_RECONCILIATION_BYTES)
            _assert_open_file_matches_path(
                descriptor,
                path,
                maximum=MAX_PARAMETER_RECONCILIATION_BYTES,
            )
        except ParameterReconciliationStoreError:
            raise
        except OSError:
            raise ParameterReconciliationStoreError("the reconciliation journal could not be read") from None
        finally:
            if descriptor is not None:
                with suppress(OSError):
                    os.close(descriptor)
        if len(raw) != metadata.st_size:
            raise ParameterReconciliationStoreError("the reconciliation journal changed while being read")
        try:
            decoded = json.loads(
                raw.decode("utf-8", errors="strict"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_json_constant,
            )
            return _decode_journal(decoded)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
            raise ParameterReconciliationStoreError("the reconciliation journal is invalid") from None

    def _save_locked(self, journal: _Journal) -> None:
        if os.path.lexists(self._state_file):
            _require_private_file(self._state_file, maximum=MAX_PARAMETER_RECONCILIATION_BYTES)
        content = _encode_journal(journal)
        if len(content) > MAX_PARAMETER_RECONCILIATION_BYTES:
            raise ParameterReconciliationStoreError("the reconciliation journal exceeds its byte limit")
        temporary = self._state_file.parent / f".reconciliation-{secrets.token_hex(16)}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _binary_flag() | _nofollow_flag()
        descriptor: int | None = None
        temporary_identity: _FileIdentity | None = None
        try:
            descriptor = os.open(temporary, flags, 0o600)
            _fchmod_exact(descriptor, 0o600)
            opened = os.fstat(descriptor)
            _validate_private_file_metadata(opened, maximum=MAX_PARAMETER_RECONCILIATION_BYTES)
            temporary_identity = _identity(opened)
            _write_all(descriptor, content)
            os.fsync(descriptor)
            opened = os.fstat(descriptor)
            _validate_private_file_metadata(opened, maximum=MAX_PARAMETER_RECONCILIATION_BYTES)
            if opened.st_size != len(content):
                raise ParameterReconciliationStoreError("the reconciliation journal write was incomplete")
            _assert_open_file_matches_path(
                descriptor,
                temporary,
                maximum=MAX_PARAMETER_RECONCILIATION_BYTES,
            )
            os.close(descriptor)
            descriptor = None
            os.replace(temporary, self._state_file)
            temporary_identity = None
            _require_private_file(self._state_file, maximum=MAX_PARAMETER_RECONCILIATION_BYTES)
            _fsync_directory(self._state_file.parent)
        except ParameterReconciliationStoreError:
            raise
        except OSError:
            raise ParameterReconciliationStoreError(
                "the reconciliation journal could not be saved atomically"
            ) from None
        finally:
            if descriptor is not None:
                with suppress(OSError):
                    os.close(descriptor)
            if temporary_identity is not None:
                _unlink_exact(temporary, temporary_identity)


def _encode_journal(journal: _Journal) -> bytes:
    payload = {
        "schema": PARAMETER_RECONCILIATION_SCHEMA,
        "generation": journal.generation,
        "entries": [
            {
                "target_sha256": key,
                "target": reservation.target.to_dict(),
                "request_id": reservation.request_id,
                "request_sha256": reservation.request_sha256,
            }
            for key, reservation in sorted(journal.entries.items())
        ],
    }
    return (json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _decode_journal(value: object) -> _Journal:
    if not isinstance(value, Mapping) or set(value) != {"schema", "generation", "entries"}:
        raise ValueError("journal fields do not match the schema")
    if value["schema"] != PARAMETER_RECONCILIATION_SCHEMA:
        raise ValueError("journal schema is unsupported")
    generation = value["generation"]
    if type(generation) is not int or not 0 <= generation <= _MAX_GENERATION:
        raise ValueError("journal generation is invalid")
    raw_entries = value["entries"]
    if not isinstance(raw_entries, list) or len(raw_entries) > MAX_PARAMETER_RECONCILIATION_ENTRIES:
        raise ValueError("journal entries are invalid")
    entries: dict[str, _Reservation] = {}
    request_identities: set[str] = set()
    for raw in raw_entries:
        if not isinstance(raw, Mapping) or set(raw) != {
            "target_sha256",
            "target",
            "request_id",
            "request_sha256",
        }:
            raise ValueError("journal entry fields do not match the schema")
        key = raw["target_sha256"]
        request_id = raw["request_id"]
        request_sha256 = raw["request_sha256"]
        target_value = raw["target"]
        _require_sha256(key, field="target_sha256")
        _require_request_id(request_id)
        _require_sha256(request_sha256, field="request_sha256")
        if request_id in request_identities:
            raise ValueError("journal request identity is duplicated")
        target = _decode_target(target_value)
        if key != _target_sha256(target) or key in entries:
            raise ValueError("journal target digest does not match or is duplicated")
        entries[key] = _Reservation(target, request_id, request_sha256)
        request_identities.add(request_id)
    return _Journal(generation, entries)


def _decode_target(value: object) -> ParameterTarget:
    if not isinstance(value, Mapping) or set(value) != {
        "view",
        "instance",
        "parameter",
        "instance_definition",
    }:
        raise ValueError("journal target fields do not match the schema")
    instance = value["instance"]
    parameter = value["parameter"]
    view = value["view"]
    definition = value["instance_definition"]
    if not isinstance(instance, str) or not isinstance(parameter, str):
        raise ValueError("journal target names are invalid")
    if not isinstance(view, Mapping) or not isinstance(definition, Mapping):
        raise ValueError("journal target references are invalid")
    return ParameterTarget(
        CatalogReference.from_dict(view),
        instance,
        parameter,
        CatalogReference.from_dict(definition),
    )


def _target_sha256(target: ParameterTarget) -> str:
    raw = json.dumps(target.to_dict(), ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(b"ads-bridge-parameter-target\0" + raw).hexdigest()


def _next_generation(generation: int) -> int:
    if generation >= _MAX_GENERATION:
        raise ParameterReconciliationStoreError("the reconciliation journal generation is exhausted")
    return generation + 1


def _require_private_directory(path: Path) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise ParameterReconciliationStoreError("the reconciliation directory is unavailable") from None
    _validate_private_directory_metadata(metadata)
    return metadata


def _validate_private_directory_metadata(metadata: os.stat_result) -> None:
    if stat.S_ISLNK(metadata.st_mode) or _is_reparse(metadata) or not stat.S_ISDIR(metadata.st_mode):
        raise ParameterReconciliationStoreError("the reconciliation directory is unsafe")
    if os.name == "posix":
        getuid = getattr(os, "getuid", None)
        if getuid is None or metadata.st_uid != getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
            raise ParameterReconciliationStoreError("the reconciliation directory must be owned with mode 0700")


def _require_private_file(path: Path, *, maximum: int | None) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise ParameterReconciliationStoreError("the reconciliation file is unavailable") from None
    _validate_private_file_metadata(metadata, maximum=maximum)
    return metadata


def _validate_private_file_metadata(metadata: os.stat_result, *, maximum: int | None) -> None:
    if stat.S_ISLNK(metadata.st_mode) or _is_reparse(metadata) or not stat.S_ISREG(metadata.st_mode):
        raise ParameterReconciliationStoreError("the reconciliation file is unsafe")
    if metadata.st_nlink != 1:
        raise ParameterReconciliationStoreError("the reconciliation file must have one link")
    if os.name == "posix":
        getuid = getattr(os, "getuid", None)
        if getuid is None or metadata.st_uid != getuid() or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise ParameterReconciliationStoreError("the reconciliation file must be owned with mode 0600")
    if maximum is not None and metadata.st_size > maximum:
        raise ParameterReconciliationStoreError("the reconciliation journal exceeds its byte limit")


def _validate_open_file(descriptor: int, expected: os.stat_result, *, maximum: int | None) -> None:
    opened = os.fstat(descriptor)
    _validate_private_file_metadata(opened, maximum=maximum)
    if (
        opened.st_dev != expected.st_dev
        or opened.st_ino != expected.st_ino
        or opened.st_size != expected.st_size
        or opened.st_mode != expected.st_mode
        or opened.st_nlink != expected.st_nlink
        or (os.name == "posix" and opened.st_uid != expected.st_uid)
    ):
        raise ParameterReconciliationStoreError("the reconciliation file identity changed")


def _assert_open_file_matches_path(descriptor: int, path: Path, *, maximum: int | None) -> None:
    opened = os.fstat(descriptor)
    path_metadata = _require_private_file(path, maximum=maximum)
    _validate_open_file(descriptor, path_metadata, maximum=maximum)
    if _identity(opened) != _identity(path_metadata):
        raise ParameterReconciliationStoreError("the reconciliation file path identity changed")


def _open_directory(path: Path) -> int:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _nofollow_flag()
    try:
        return os.open(path, flags)
    except OSError:
        raise ParameterReconciliationStoreError("the reconciliation directory could not be opened") from None


def _fsync_directory(path: Path, *, expected: _FileIdentity | None = None) -> None:
    if os.name != "posix":
        return
    descriptor = _open_directory(path)
    try:
        metadata = os.fstat(descriptor)
        _validate_private_directory_metadata(metadata)
        if expected is not None and _identity(metadata) != expected:
            raise ParameterReconciliationStoreError("the reconciliation directory identity changed")
        _fsync_open_directory(descriptor)
    finally:
        with suppress(OSError):
            os.close(descriptor)


def _fsync_open_directory(descriptor: int) -> None:
    try:
        os.fsync(descriptor)
    except OSError:
        raise ParameterReconciliationStoreError("the reconciliation directory could not be synchronized") from None


def _fchmod_exact(descriptor: int, mode: int) -> None:
    if os.name != "posix":
        return
    fchmod = getattr(os, "fchmod", None)
    if not callable(fchmod):
        raise ParameterReconciliationStoreError("fchmod is required for reconciliation state")
    try:
        fchmod(descriptor, mode)
    except OSError:
        raise ParameterReconciliationStoreError("the reconciliation file mode could not be secured") from None


def _read_bounded(descriptor: int) -> bytes:
    chunks: list[bytes] = []
    remaining = MAX_PARAMETER_RECONCILIATION_BYTES + 1
    while remaining > 0:
        chunk = os.read(descriptor, min(16_384, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    raw = b"".join(chunks)
    if len(raw) > MAX_PARAMETER_RECONCILIATION_BYTES:
        raise ParameterReconciliationStoreError("the reconciliation journal exceeds its byte limit")
    return raw


def _write_all(descriptor: int, content: bytes) -> None:
    view = memoryview(content)
    written = 0
    while written < len(view):
        count = os.write(descriptor, view[written:])
        if count <= 0:
            raise OSError("journal write accepted no bytes")
        written += count


def _unlink_exact(path: Path, expected: _FileIdentity) -> None:
    try:
        metadata = path.lstat()
        if _identity(metadata) == expected and stat.S_ISREG(metadata.st_mode) and not _is_reparse(metadata):
            path.unlink()
    except OSError:
        pass


def _identity(metadata: os.stat_result) -> _FileIdentity:
    return _FileIdentity(metadata.st_dev, metadata.st_ino)


def _nofollow_flag() -> int:
    value = getattr(os, "O_NOFOLLOW", None)
    if os.name == "posix" and value is None:
        raise ParameterReconciliationStoreError("O_NOFOLLOW is required for reconciliation state")
    return 0 if value is None else value


def _binary_flag() -> int:
    return getattr(os, "O_BINARY", 0)


def _is_reparse(metadata: os.stat_result) -> bool:
    attributes = getattr(metadata, "st_file_attributes", 0)
    reparse_attribute = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(attributes & reparse_attribute)


def _require_target(target: object) -> None:
    if not isinstance(target, ParameterTarget):
        raise TypeError("reconciliation target must be a ParameterTarget")


def _require_request_id(value: object) -> None:
    if not isinstance(value, str):
        raise TypeError("reconciliation request_id must be a string")
    try:
        parsed = UUID(value)
    except ValueError:
        raise ValueError("reconciliation request_id must be a canonical lowercase UUID") from None
    if str(parsed) != value:
        raise ValueError("reconciliation request_id must be a canonical lowercase UUID")


def _require_sha256(value: object, *, field: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != _SHA256_LENGTH
        or any(character not in _HEX_DIGITS for character in value)
    ):
        raise ValueError(f"reconciliation {field} must be a lowercase SHA-256 digest")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> object:
    raise ValueError(f"invalid JSON constant: {value}")


__all__ = [
    "MAX_PARAMETER_RECONCILIATION_BYTES",
    "MAX_PARAMETER_RECONCILIATION_ENTRIES",
    "PARAMETER_RECONCILIATION_SCHEMA",
    "AtomicParameterWriteReconciliationStore",
    "ParameterReconciliationStoreError",
]
