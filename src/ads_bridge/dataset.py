"""Bounded reader and typed frames for explicitly owned recorded datasets."""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from itertools import islice, product
from pathlib import Path
from typing import Final, TypeAlias, cast

RECORDED_DATASET_SCHEMA: Final = "ads-bridge-recorded-dataset/1"
DATASET_READ_SCHEMA: Final = "ads-bridge-dataset-read/1"
DATASET_AXIS_SCHEMA: Final = "ads-bridge-dataset-axis/1"
DATASET_FRAME_SCHEMA: Final = "ads-bridge-dataset-frame/1"
DATASET_SUMMARY_SCHEMA: Final = "ads-bridge-dataset-summary/1"
RECORDED_BACKEND: Final = "recorded_fixture"
RECORDED_BACKEND_VERSION: Final = "1"

MAX_TEXT_CODEPOINTS: Final = 1_024
MAX_SOURCE_BYTES: Final = 4 * 1024 * 1024
MAX_AXES: Final = 32
MAX_SERIES: Final = 128
MAX_SOURCE_CELLS: Final = 250_000
MAX_ROWS_PER_FRAME: Final = 10_000
MAX_OUTPUT_ROWS: Final = 25_000
MAX_INTEGER: Final = 2**63 - 1


class DatasetReadErrorCode(StrEnum):
    """Stable reason an owned recorded dataset could not be read."""

    INVALID_ARGUMENT = "invalid_argument"
    SOURCE_NOT_OWNED = "source_not_owned"
    SOURCE_UNAVAILABLE = "source_unavailable"
    SOURCE_UNSAFE = "source_unsafe"
    SOURCE_TOO_LARGE = "source_too_large"
    SOURCE_CHANGED = "source_changed"
    INVALID_ENCODING = "invalid_encoding"
    INVALID_JSON = "invalid_json"
    UNSUPPORTED_SCHEMA = "unsupported_schema"
    UNSUPPORTED_BACKEND = "unsupported_backend"
    UNSUPPORTED_VALUE_KIND = "unsupported_value_kind"
    INVALID_DATASET = "invalid_dataset"
    LIMIT_EXCEEDED = "limit_exceeded"


class DatasetReadError(ValueError):
    """A safe, value-free failure at the recorded dataset boundary."""

    def __init__(self, code: DatasetReadErrorCode, safe_message: str) -> None:
        """Store a typed failure with one bounded diagnostic."""

        if not isinstance(code, DatasetReadErrorCode):
            raise TypeError("dataset read error code must be a DatasetReadErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 512:
            raise ValueError("dataset read error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


class DatasetValueKind(StrEnum):
    """Scalar encodings supported by the foundation dataset schema."""

    INTEGER = "integer"
    REAL = "real"
    COMPLEX = "complex"
    TEXT = "text"


class DatasetColumnRole(StrEnum):
    """Role of one column in a normalized series frame."""

    AXIS = "axis"
    VALUE = "value"


DatasetPrimitive: TypeAlias = int | float | str


@dataclass(frozen=True)
class DatasetComplex:
    """JSON-safe complex scalar without discarding either component."""

    real: float
    imag: float

    def __post_init__(self) -> None:
        """Reject boolean, non-finite, or otherwise ambiguous components."""

        for value in (self.real, self.imag):
            if type(value) is not float or not math.isfinite(value):
                raise ValueError("complex components must be finite floats")

    def to_dict(self) -> dict[str, float]:
        """Return the stable JSON complex representation."""

        return {"real": self.real, "imag": self.imag}


DatasetCell: TypeAlias = DatasetPrimitive | DatasetComplex


@dataclass(frozen=True)
class DatasetAxis:
    """Independent axis metadata and its complete recorded coordinates."""

    name: str
    unit: str | None
    value_kind: DatasetValueKind
    values: tuple[DatasetPrimitive, ...]

    def __post_init__(self) -> None:
        """Validate one immutable axis definition."""

        _bounded_text(self.name, field="axis.name")
        _optional_unit(self.unit, field="axis.unit")
        if self.value_kind not in {DatasetValueKind.INTEGER, DatasetValueKind.REAL, DatasetValueKind.TEXT}:
            raise ValueError("axis value kind must be integer, real, or text")
        if not isinstance(self.values, tuple) or not self.values:
            raise ValueError("axis values must be a non-empty tuple")
        if not all(_cell_matches_kind(value, self.value_kind) for value in self.values):
            raise ValueError("axis values do not match the declared value kind")

    def to_dict(self) -> dict[str, object]:
        """Return the complete typed axis schema independent of row truncation."""

        return {
            "schema": DATASET_AXIS_SCHEMA,
            "name": self.name,
            "unit": self.unit,
            "value_kind": self.value_kind.value,
            "values": list(self.values),
        }


@dataclass(frozen=True)
class DatasetColumn:
    """Typed column metadata for a DataFrame-like series result."""

    name: str
    role: DatasetColumnRole
    unit: str | None
    value_kind: DatasetValueKind

    def __post_init__(self) -> None:
        """Validate bounded metadata and role/kind combinations."""

        _bounded_text(self.name, field="column.name")
        _optional_unit(self.unit, field="column.unit")
        if not isinstance(self.role, DatasetColumnRole):
            raise TypeError("column role must be a DatasetColumnRole")
        if not isinstance(self.value_kind, DatasetValueKind):
            raise TypeError("column value kind must be a DatasetValueKind")
        if self.role is DatasetColumnRole.AXIS and self.value_kind is DatasetValueKind.COMPLEX:
            raise ValueError("complex axes are unsupported")

    def to_dict(self) -> dict[str, object]:
        """Return stable DataFrame column metadata."""

        return {
            "name": self.name,
            "role": self.role.value,
            "unit": self.unit,
            "value_kind": self.value_kind.value,
        }


@dataclass(frozen=True)
class DatasetSummary:
    """Summary computed over every source cell, including omitted rows."""

    value_kind: DatasetValueKind
    count: int
    minimum: int | float | None
    maximum: int | float | None
    magnitude_minimum: float | None
    magnitude_maximum: float | None

    def __post_init__(self) -> None:
        """Keep real and complex summary fields mutually exclusive."""

        if not isinstance(self.value_kind, DatasetValueKind):
            raise TypeError("summary value kind must be a DatasetValueKind")
        if type(self.count) is not int or self.count < 1:
            raise ValueError("summary count must be a positive integer")
        numeric = self.value_kind in {DatasetValueKind.INTEGER, DatasetValueKind.REAL}
        if numeric:
            if self.minimum is None or self.maximum is None:
                raise ValueError("numeric summaries require minimum and maximum")
            if self.value_kind is DatasetValueKind.INTEGER:
                if type(self.minimum) is not int or type(self.maximum) is not int:
                    raise ValueError("integer summary bounds must be integers")
            elif not _finite_number(self.minimum) or not _finite_number(self.maximum):
                raise ValueError("real summary bounds must be finite numbers")
            if self.minimum > self.maximum:
                raise ValueError("numeric summary minimum cannot exceed maximum")
            if self.magnitude_minimum is not None or self.magnitude_maximum is not None:
                raise ValueError("non-complex summaries cannot carry magnitude bounds")
        elif self.value_kind is DatasetValueKind.COMPLEX:
            if self.minimum is not None or self.maximum is not None:
                raise ValueError("complex summaries cannot claim ordered value bounds")
            if self.magnitude_minimum is None or self.magnitude_maximum is None:
                raise ValueError("complex summaries require magnitude bounds")
            if (
                not _finite_number(self.magnitude_minimum)
                or not _finite_number(self.magnitude_maximum)
                or self.magnitude_minimum < 0
                or self.magnitude_minimum > self.magnitude_maximum
            ):
                raise ValueError("complex magnitude bounds must be ordered finite non-negative numbers")
        elif any(
            value is not None for value in (self.minimum, self.maximum, self.magnitude_minimum, self.magnitude_maximum)
        ):
            raise ValueError("text summaries contain counts only")

    def to_dict(self) -> dict[str, object]:
        """Return the stable summary schema."""

        return {
            "schema": DATASET_SUMMARY_SCHEMA,
            "value_kind": self.value_kind.value,
            "count": self.count,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "magnitude_minimum": self.magnitude_minimum,
            "magnitude_maximum": self.magnitude_maximum,
        }


@dataclass(frozen=True)
class DatasetFrame:
    """One dependent series normalized to typed columns and bounded rows."""

    series_name: str
    shape: tuple[int, ...]
    columns: tuple[DatasetColumn, ...]
    rows: tuple[tuple[DatasetCell, ...], ...]
    total_row_count: int
    truncated: bool
    summary: DatasetSummary

    def __post_init__(self) -> None:
        """Validate row widths, counts, and the frame truncation claim."""

        _bounded_text(self.series_name, field="frame.series_name")
        if not isinstance(self.shape, tuple) or any(type(value) is not int or value < 1 for value in self.shape):
            raise ValueError("frame shape must contain positive integers")
        if not isinstance(self.columns, tuple) or not self.columns:
            raise ValueError("frame columns must be a non-empty tuple")
        if not all(isinstance(value, DatasetColumn) for value in self.columns):
            raise TypeError("frame columns must contain DatasetColumn values")
        if not isinstance(self.rows, tuple) or any(
            not isinstance(row, tuple) or len(row) != len(self.columns) for row in self.rows
        ):
            raise ValueError("frame rows must have exactly one cell per column")
        if len(self.columns) != len(self.shape) + 1:
            raise ValueError("frame must have one axis column per shape dimension and one value column")
        if any(column.role is not DatasetColumnRole.AXIS for column in self.columns[:-1]):
            raise ValueError("frame shape columns must all have the axis role")
        if self.columns[-1].role is not DatasetColumnRole.VALUE or self.columns[-1].name != self.series_name:
            raise ValueError("frame final column must be the named dependent value")
        if len({column.name for column in self.columns}) != len(self.columns):
            raise ValueError("frame column names must be unique")
        if any(
            not _cell_matches_kind(cell, column.value_kind)
            for row in self.rows
            for cell, column in zip(row, self.columns, strict=True)
        ):
            raise ValueError("frame cells do not match their column value kinds")
        if type(self.total_row_count) is not int or self.total_row_count < 1:
            raise ValueError("frame total_row_count must be positive")
        expected_count = math.prod(self.shape) if self.shape else 1
        if self.total_row_count != expected_count:
            raise ValueError("frame total_row_count must match shape")
        if type(self.truncated) is not bool or self.truncated != (len(self.rows) < self.total_row_count):
            raise ValueError("frame truncation does not match the returned row count")
        if self.summary.count != self.total_row_count:
            raise ValueError("frame summary count must match total_row_count")

    @property
    def returned_row_count(self) -> int:
        """Number of materialized rows in this bounded frame."""

        return len(self.rows)

    def to_dict(self) -> dict[str, object]:
        """Return the stable DataFrame-like JSON schema."""

        return {
            "schema": DATASET_FRAME_SCHEMA,
            "series_name": self.series_name,
            "shape": list(self.shape),
            "columns": [column.to_dict() for column in self.columns],
            "rows": [[_cell_to_json(cell) for cell in row] for row in self.rows],
            "total_row_count": self.total_row_count,
            "returned_row_count": self.returned_row_count,
            "truncated": self.truncated,
            "summary": self.summary.to_dict(),
        }


@dataclass(frozen=True)
class DatasetSource:
    """Identity of the exact file bytes consumed by the reader."""

    canonical_path: str
    size: int
    sha256: str

    def __post_init__(self) -> None:
        """Validate canonical provenance fields without reopening the source."""

        if not isinstance(self.canonical_path, str) or not Path(self.canonical_path).is_absolute():
            raise ValueError("dataset source path must be absolute")
        if type(self.size) is not int or not 0 <= self.size <= 64 * 1024 * 1024:
            raise ValueError("dataset source size must be a bounded integer")
        if (
            not isinstance(self.sha256, str)
            or len(self.sha256) != 64
            or any(character not in "0123456789abcdef" for character in self.sha256)
        ):
            raise ValueError("dataset source sha256 must be a lowercase digest")

    def to_dict(self) -> dict[str, object]:
        """Return the source provenance schema."""

        return {"canonical_path": self.canonical_path, "size": self.size, "sha256": self.sha256}


@dataclass(frozen=True)
class DatasetReadResult:
    """Normalized result for one recorded dataset fixture."""

    dataset_id: str
    backend: str
    backend_version: str
    source: DatasetSource
    axes: tuple[DatasetAxis, ...]
    frames: tuple[DatasetFrame, ...]
    warnings: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate the fixed foundation backend and unique frame identities."""

        _bounded_text(self.dataset_id, field="result.dataset_id")
        if self.backend != RECORDED_BACKEND or self.backend_version != RECORDED_BACKEND_VERSION:
            raise ValueError("dataset result backend is unsupported")
        if not isinstance(self.source, DatasetSource):
            raise TypeError("dataset result source must be DatasetSource")
        if not isinstance(self.axes, tuple) or not all(isinstance(value, DatasetAxis) for value in self.axes):
            raise TypeError("dataset result axes must contain DatasetAxis values")
        axis_names = tuple(axis.name for axis in self.axes)
        if len(set(axis_names)) != len(axis_names):
            raise ValueError("dataset result axis names must be unique")
        if not isinstance(self.frames, tuple) or not self.frames:
            raise ValueError("dataset result requires at least one frame")
        names = tuple(frame.series_name for frame in self.frames)
        if len(set(names)) != len(names):
            raise ValueError("dataset frame names must be unique")
        if not isinstance(self.warnings, tuple) or not all(isinstance(value, str) for value in self.warnings):
            raise TypeError("dataset warnings must be a tuple of strings")

    @property
    def truncated(self) -> bool:
        """Whether any series frame omitted rows due to output limits."""

        return any(frame.truncated for frame in self.frames)

    def to_dict(self) -> dict[str, object]:
        """Return the complete stable dataset read result."""

        return {
            "schema": DATASET_READ_SCHEMA,
            "dataset_id": self.dataset_id,
            "backend": self.backend,
            "backend_version": self.backend_version,
            "source": self.source.to_dict(),
            "axes": [axis.to_dict() for axis in self.axes],
            "frames": [frame.to_dict() for frame in self.frames],
            "warnings": list(self.warnings),
            "truncated": self.truncated,
        }


@dataclass(frozen=True)
class DatasetReadLimits:
    """Independent hard limits for source parsing and result materialization."""

    max_source_bytes: int = MAX_SOURCE_BYTES
    max_axes: int = MAX_AXES
    max_series: int = MAX_SERIES
    max_source_cells: int = MAX_SOURCE_CELLS
    max_rows_per_frame: int = MAX_ROWS_PER_FRAME
    max_output_rows: int = MAX_OUTPUT_ROWS

    def __post_init__(self) -> None:
        """Reject disabled or implausibly large caller-selected limits."""

        values = (
            self.max_source_bytes,
            self.max_axes,
            self.max_series,
            self.max_source_cells,
            self.max_rows_per_frame,
            self.max_output_rows,
        )
        ceilings = (64 * 1024 * 1024, 256, 1_024, 2_000_000, 250_000, 500_000)
        if any(
            type(value) is not int or not 1 <= value <= ceiling for value, ceiling in zip(values, ceilings, strict=True)
        ):
            raise ValueError("dataset read limits must be positive bounded integers")


@dataclass(frozen=True)
class _Series:
    name: str
    unit: str | None
    value_kind: DatasetValueKind
    axes: tuple[DatasetAxis, ...]
    shape: tuple[int, ...]
    values: tuple[DatasetCell, ...]


@dataclass(frozen=True)
class _SourceSnapshot:
    path: Path
    size: int
    device: int
    inode: int
    modified_ns: int


def read_recorded_dataset(
    source: str | os.PathLike[str],
    *,
    owned_root: str | os.PathLike[str],
    limits: DatasetReadLimits | None = None,
) -> DatasetReadResult:
    """Read one exact JSON fixture below an explicit, canonical owned root.

    This foundation backend does not import ADS, start a simulator, execute a
    dataset tool, or guess a source from directory contents.
    """

    selected_limits = DatasetReadLimits() if limits is None else limits
    if not isinstance(selected_limits, DatasetReadLimits):
        raise TypeError("limits must be DatasetReadLimits or None")
    snapshot = _resolve_owned_source(source, owned_root)
    content = _read_source(snapshot, selected_limits.max_source_bytes)
    parsed = _decode_document(content)
    dataset_id, axes, series = _parse_dataset(parsed, selected_limits)

    remaining_rows = selected_limits.max_output_rows
    frames: list[DatasetFrame] = []
    for value in series:
        frame_limit = min(selected_limits.max_rows_per_frame, remaining_rows)
        frame = _make_frame(value, frame_limit)
        frames.append(frame)
        remaining_rows -= frame.returned_row_count
    warnings = ("row_limit_reached",) if any(frame.truncated for frame in frames) else ()
    source_identity = DatasetSource(
        canonical_path=snapshot.path.as_posix(),
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    return DatasetReadResult(
        dataset_id=dataset_id,
        backend=RECORDED_BACKEND,
        backend_version=RECORDED_BACKEND_VERSION,
        source=source_identity,
        axes=axes,
        frames=tuple(frames),
        warnings=warnings,
    )


def _resolve_owned_source(source: str | os.PathLike[str], owned_root: str | os.PathLike[str]) -> _SourceSnapshot:
    root = _absolute_path(owned_root, field="owned_root")
    candidate = _absolute_path(source, field="source")
    try:
        root_lstat = root.lstat()
        candidate_lstat = candidate.lstat()
    except OSError as error:
        raise DatasetReadError(
            DatasetReadErrorCode.SOURCE_UNAVAILABLE, "dataset source metadata is unavailable"
        ) from error
    if stat.S_ISLNK(root_lstat.st_mode) or not stat.S_ISDIR(root_lstat.st_mode):
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_UNSAFE, "owned root must be a non-symlink directory")
    if stat.S_ISLNK(candidate_lstat.st_mode) or not stat.S_ISREG(candidate_lstat.st_mode):
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_UNSAFE, "dataset source must be a non-symlink regular file")
    if candidate_lstat.st_nlink != 1:
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_UNSAFE, "dataset source must have exactly one hard link")
    getuid = getattr(os, "getuid", None)
    if callable(getuid):
        current_uid = getuid()
        if root_lstat.st_uid != current_uid or candidate_lstat.st_uid != current_uid:
            raise DatasetReadError(
                DatasetReadErrorCode.SOURCE_NOT_OWNED,
                "dataset source and owned root must belong to the current user",
            )
        if stat.S_IMODE(root_lstat.st_mode) & 0o022 or stat.S_IMODE(candidate_lstat.st_mode) & 0o022:
            raise DatasetReadError(
                DatasetReadErrorCode.SOURCE_UNSAFE,
                "dataset source and owned root must not be writable by group or other",
            )
    try:
        resolved_root = root.resolve(strict=True)
        resolved_candidate = candidate.resolve(strict=True)
    except OSError as error:
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_UNAVAILABLE, "dataset source cannot be resolved") from error
    if root != resolved_root or candidate != resolved_candidate:
        raise DatasetReadError(
            DatasetReadErrorCode.SOURCE_UNSAFE, "dataset paths must be canonical and contain no links"
        )
    try:
        relative = resolved_candidate.relative_to(resolved_root)
    except ValueError:
        raise DatasetReadError(
            DatasetReadErrorCode.SOURCE_NOT_OWNED,
            "dataset source must remain below the explicit owned root",
        ) from None
    if not relative.parts or resolved_candidate.suffix != ".json":
        raise DatasetReadError(
            DatasetReadErrorCode.INVALID_ARGUMENT,
            "recorded dataset source must be one explicit .json file",
        )
    current = resolved_root
    for part in relative.parts[:-1]:
        current = current / part
        try:
            metadata = current.lstat()
        except OSError as error:
            raise DatasetReadError(
                DatasetReadErrorCode.SOURCE_UNAVAILABLE,
                "dataset parent metadata is unavailable",
            ) from error
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
            raise DatasetReadError(DatasetReadErrorCode.SOURCE_UNSAFE, "dataset parent must be a real directory")
        if callable(getuid) and (metadata.st_uid != getuid() or stat.S_IMODE(metadata.st_mode) & 0o022):
            raise DatasetReadError(
                DatasetReadErrorCode.SOURCE_UNSAFE,
                "dataset parent must be current-user-owned and not writable by group or other",
            )
    return _SourceSnapshot(
        resolved_candidate,
        candidate_lstat.st_size,
        candidate_lstat.st_dev,
        candidate_lstat.st_ino,
        candidate_lstat.st_mtime_ns,
    )


def _absolute_path(value: str | os.PathLike[str], *, field: str) -> Path:
    try:
        raw = os.fspath(value)
    except TypeError as error:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_ARGUMENT, f"{field} must be a filesystem path") from error
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_ARGUMENT, f"{field} must be a non-empty text path")
    path = Path(raw)
    if not path.is_absolute():
        raise DatasetReadError(DatasetReadErrorCode.INVALID_ARGUMENT, f"{field} must be absolute")
    return path


def _read_source(snapshot: _SourceSnapshot, maximum: int) -> bytes:
    if snapshot.size > maximum:
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_TOO_LARGE, "dataset source exceeds the byte limit")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    try:
        descriptor = os.open(snapshot.path, flags)
        opened = os.fstat(descriptor)
        _verify_snapshot(snapshot, opened)
        getuid = getattr(os, "getuid", None)
        if callable(getuid) and opened.st_uid != getuid():
            raise DatasetReadError(
                DatasetReadErrorCode.SOURCE_NOT_OWNED,
                "dataset source must belong to the current user",
            )
        chunks: list[bytes] = []
        remaining = maximum + 1
        while remaining:
            chunk = os.read(descriptor, min(64 * 1024, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if len(content) > maximum:
            raise DatasetReadError(DatasetReadErrorCode.SOURCE_TOO_LARGE, "dataset source exceeds the byte limit")
        _verify_snapshot(snapshot, os.fstat(descriptor))
        _verify_snapshot(snapshot, snapshot.path.lstat())
    except DatasetReadError:
        raise
    except OSError as error:
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_UNAVAILABLE, "dataset source could not be read") from error
    finally:
        if descriptor is not None:
            os.close(descriptor)
    return content


def _verify_snapshot(snapshot: _SourceSnapshot, metadata: os.stat_result) -> None:
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_UNSAFE, "dataset source identity is unsafe")
    identity = (metadata.st_size, metadata.st_dev, metadata.st_ino, metadata.st_mtime_ns)
    expected = (snapshot.size, snapshot.device, snapshot.inode, snapshot.modified_ns)
    if identity != expected:
        raise DatasetReadError(DatasetReadErrorCode.SOURCE_CHANGED, "dataset source changed while it was being read")


def _decode_document(content: bytes) -> Mapping[str, object]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_ENCODING, "dataset source must be strict UTF-8") from error
    try:
        parsed = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as error:
        raise DatasetReadError(
            DatasetReadErrorCode.INVALID_JSON, "dataset source is not bounded strict JSON"
        ) from error
    if not isinstance(parsed, Mapping):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "dataset document must be an object")
    return cast(Mapping[str, object], parsed)


class _DuplicateFieldError(ValueError):
    pass


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateFieldError
        result[key] = value
    return result


def _reject_json_constant(value: str) -> object:
    raise _DuplicateFieldError from ValueError(value)


def _parse_dataset(
    document: Mapping[str, object], limits: DatasetReadLimits
) -> tuple[str, tuple[DatasetAxis, ...], tuple[_Series, ...]]:
    if document.get("schema") != RECORDED_DATASET_SCHEMA:
        raise DatasetReadError(DatasetReadErrorCode.UNSUPPORTED_SCHEMA, "recorded dataset schema is unsupported")
    _exact_fields(document, {"schema", "dataset_id", "backend", "backend_version", "axes", "series"}, "dataset")
    if document["backend"] != RECORDED_BACKEND or document["backend_version"] != RECORDED_BACKEND_VERSION:
        raise DatasetReadError(DatasetReadErrorCode.UNSUPPORTED_BACKEND, "recorded dataset backend is unsupported")
    dataset_id = _bounded_text(document["dataset_id"], field="dataset.dataset_id")
    axis_items = _bounded_list(document["axes"], field="dataset.axes", maximum=limits.max_axes, allow_empty=True)
    axes = tuple(_parse_axis(value) for value in axis_items)
    axis_names = tuple(axis.name for axis in axes)
    if len(set(axis_names)) != len(axis_names):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "dataset axis names must be unique")
    axis_by_name = {axis.name: axis for axis in axes}
    series_items = _bounded_list(document["series"], field="dataset.series", maximum=limits.max_series)
    parsed_series: list[_Series] = []
    cell_count = sum(len(axis.values) for axis in axes)
    if cell_count > limits.max_source_cells:
        raise DatasetReadError(DatasetReadErrorCode.LIMIT_EXCEEDED, "dataset source exceeds the cell limit")
    for value in series_items:
        parsed = _parse_series(value, axis_by_name)
        cell_count += len(parsed.values)
        if cell_count > limits.max_source_cells:
            raise DatasetReadError(DatasetReadErrorCode.LIMIT_EXCEEDED, "dataset source exceeds the cell limit")
        parsed_series.append(parsed)
    names = tuple(value.name for value in parsed_series)
    if len(set(names)) != len(names):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "dataset series names must be unique")
    return dataset_id, axes, tuple(parsed_series)


def _parse_axis(value: object) -> DatasetAxis:
    item = _mapping(value, field="axis")
    _exact_fields(item, {"name", "unit", "value_kind", "values"}, "axis")
    name = _bounded_text(item["name"], field="axis.name")
    unit = _optional_unit(item["unit"], field="axis.unit")
    kind = _parse_kind(item["value_kind"], axis=True)
    raw_values = _bounded_list(item["values"], field="axis.values", maximum=MAX_SOURCE_CELLS)
    values = tuple(cast(DatasetPrimitive, _parse_cell(raw, kind)) for raw in raw_values)
    return DatasetAxis(name, unit, kind, values)


def _parse_series(value: object, axes: Mapping[str, DatasetAxis]) -> _Series:
    item = _mapping(value, field="series")
    _exact_fields(item, {"name", "unit", "value_kind", "axes", "shape", "values"}, "series")
    name = _bounded_text(item["name"], field="series.name")
    unit = _optional_unit(item["unit"], field="series.unit")
    kind = _parse_kind(item["value_kind"], axis=False)
    raw_axis_names = _bounded_list(item["axes"], field="series.axes", maximum=MAX_AXES, allow_empty=True)
    axis_names = tuple(_bounded_text(value, field="series.axis") for value in raw_axis_names)
    if len(set(axis_names)) != len(axis_names):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "series axes must be unique")
    try:
        selected_axes = tuple(axes[value] for value in axis_names)
    except KeyError:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "series references an unknown axis") from None
    raw_shape = _bounded_list(item["shape"], field="series.shape", maximum=MAX_AXES, allow_empty=True)
    shape = tuple(_positive_integer(value, field="series.shape") for value in raw_shape)
    expected_shape = tuple(len(axis.values) for axis in selected_axes)
    if shape != expected_shape:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "series shape does not match its axes")
    expected_count = math.prod(shape)
    if not shape:
        expected_count = 1
    raw_values = _bounded_list(item["values"], field="series.values", maximum=MAX_SOURCE_CELLS)
    if len(raw_values) != expected_count:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "series value count does not match its shape")
    values = tuple(_parse_cell(raw, kind) for raw in raw_values)
    return _Series(name, unit, kind, selected_axes, shape, values)


def _parse_kind(value: object, *, axis: bool) -> DatasetValueKind:
    if not isinstance(value, str):
        raise DatasetReadError(DatasetReadErrorCode.UNSUPPORTED_VALUE_KIND, "dataset value kind is unsupported")
    try:
        kind = DatasetValueKind(value)
    except ValueError:
        raise DatasetReadError(
            DatasetReadErrorCode.UNSUPPORTED_VALUE_KIND, "dataset value kind is unsupported"
        ) from None
    if axis and kind is DatasetValueKind.COMPLEX:
        raise DatasetReadError(DatasetReadErrorCode.UNSUPPORTED_VALUE_KIND, "complex dataset axes are unsupported")
    return kind


def _parse_cell(value: object, kind: DatasetValueKind) -> DatasetCell:
    if kind is DatasetValueKind.INTEGER:
        if type(value) is not int or not -MAX_INTEGER <= value <= MAX_INTEGER:
            raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "integer dataset cell is invalid")
        return int(value)
    if kind is DatasetValueKind.REAL:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "real dataset cell is invalid")
        try:
            numeric = float(value)
        except (OverflowError, ValueError):
            raise DatasetReadError(
                DatasetReadErrorCode.LIMIT_EXCEEDED, "real dataset cell exceeds numeric limits"
            ) from None
        if not math.isfinite(numeric):
            raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, "real dataset cell must be finite")
        return numeric
    if kind is DatasetValueKind.TEXT:
        return _bounded_text(value, field="dataset cell")
    item = _mapping(value, field="complex cell")
    _exact_fields(item, {"real", "imag"}, "complex cell")
    real = _finite_float(item["real"], field="complex.real")
    imag = _finite_float(item["imag"], field="complex.imag")
    return DatasetComplex(real, imag)


def _make_frame(series: _Series, row_limit: int) -> DatasetFrame:
    columns = tuple(
        DatasetColumn(axis.name, DatasetColumnRole.AXIS, axis.unit, axis.value_kind) for axis in series.axes
    ) + (DatasetColumn(series.name, DatasetColumnRole.VALUE, series.unit, series.value_kind),)
    coordinates = product(*(axis.values for axis in series.axes)) if series.axes else iter(((),))
    rows = tuple(
        (*coordinate, value) for coordinate, value in islice(zip(coordinates, series.values, strict=True), row_limit)
    )
    return DatasetFrame(
        series_name=series.name,
        shape=series.shape,
        columns=columns,
        rows=rows,
        total_row_count=len(series.values),
        truncated=len(rows) < len(series.values),
        summary=_summarize(series.value_kind, series.values),
    )


def _summarize(kind: DatasetValueKind, values: tuple[DatasetCell, ...]) -> DatasetSummary:
    if kind is DatasetValueKind.INTEGER:
        numeric = cast(tuple[int, ...], values)
        return DatasetSummary(kind, len(values), min(numeric), max(numeric), None, None)
    if kind is DatasetValueKind.REAL:
        real_values = cast(tuple[float, ...], values)
        return DatasetSummary(kind, len(values), min(real_values), max(real_values), None, None)
    if kind is DatasetValueKind.COMPLEX:
        complex_values = cast(tuple[DatasetComplex, ...], values)
        magnitudes = tuple(math.hypot(value.real, value.imag) for value in complex_values)
        if not all(math.isfinite(value) for value in magnitudes):
            raise DatasetReadError(DatasetReadErrorCode.LIMIT_EXCEEDED, "complex magnitude exceeds numeric limits")
        return DatasetSummary(kind, len(values), None, None, min(magnitudes), max(magnitudes))
    return DatasetSummary(kind, len(values), None, None, None, None)


def _mapping(value: object, *, field: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or not all(isinstance(key, str) for key in value):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, f"{field} must be an object")
    return cast(Mapping[str, object], value)


def _exact_fields(value: Mapping[str, object], expected: set[str], field: str) -> None:
    if set(value) != expected:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, f"{field} fields do not match the schema")


def _bounded_list(value: object, *, field: str, maximum: int, allow_empty: bool = False) -> list[object]:
    minimum = 0 if allow_empty else 1
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise DatasetReadError(DatasetReadErrorCode.LIMIT_EXCEEDED, f"{field} exceeds its item limit")
    return cast(list[object], value)


def _bounded_text(value: object, *, field: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_TEXT_CODEPOINTS:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, f"{field} must be a bounded string")
    if any(ord(character) < 32 or ord(character) == 127 or 0xD800 <= ord(character) <= 0xDFFF for character in value):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, f"{field} contains control characters")
    return value


def _optional_unit(value: object, *, field: str) -> str | None:
    if value is None:
        return None
    return _bounded_text(value, field=field)


def _positive_integer(value: object, *, field: str) -> int:
    if type(value) is not int or not 1 <= value <= MAX_SOURCE_CELLS:
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, f"{field} must contain bounded positive integers")
    return int(value)


def _finite_float(value: object, *, field: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, f"{field} must be numeric")
    try:
        numeric = float(value)
    except (OverflowError, ValueError):
        raise DatasetReadError(DatasetReadErrorCode.LIMIT_EXCEEDED, f"{field} exceeds numeric limits") from None
    if not math.isfinite(numeric):
        raise DatasetReadError(DatasetReadErrorCode.INVALID_DATASET, f"{field} must be finite")
    return numeric


def _cell_to_json(value: DatasetCell) -> int | float | str | dict[str, float]:
    if isinstance(value, DatasetComplex):
        return value.to_dict()
    return value


def _cell_matches_kind(value: object, kind: DatasetValueKind) -> bool:
    if kind is DatasetValueKind.INTEGER:
        return type(value) is int and -MAX_INTEGER <= value <= MAX_INTEGER
    if kind is DatasetValueKind.REAL:
        return type(value) is float and math.isfinite(value)
    if kind is DatasetValueKind.TEXT:
        return (
            isinstance(value, str)
            and 1 <= len(value) <= MAX_TEXT_CODEPOINTS
            and not any(
                ord(character) < 32 or ord(character) == 127 or 0xD800 <= ord(character) <= 0xDFFF
                for character in value
            )
        )
    return isinstance(value, DatasetComplex)


def _finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


__all__ = [
    "DATASET_AXIS_SCHEMA",
    "DATASET_FRAME_SCHEMA",
    "DATASET_READ_SCHEMA",
    "DATASET_SUMMARY_SCHEMA",
    "MAX_AXES",
    "MAX_OUTPUT_ROWS",
    "MAX_ROWS_PER_FRAME",
    "MAX_SERIES",
    "MAX_SOURCE_BYTES",
    "MAX_SOURCE_CELLS",
    "RECORDED_BACKEND",
    "RECORDED_BACKEND_VERSION",
    "RECORDED_DATASET_SCHEMA",
    "DatasetColumn",
    "DatasetColumnRole",
    "DatasetComplex",
    "DatasetFrame",
    "DatasetReadError",
    "DatasetReadErrorCode",
    "DatasetReadLimits",
    "DatasetReadResult",
    "DatasetSource",
    "DatasetSummary",
    "DatasetValueKind",
    "read_recorded_dataset",
]
