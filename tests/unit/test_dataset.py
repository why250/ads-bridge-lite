"""Unit tests for the bounded recorded-dataset foundation reader."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.dataset import (  # noqa: E402
    DATASET_AXIS_SCHEMA,
    DATASET_FRAME_SCHEMA,
    DATASET_READ_SCHEMA,
    DatasetComplex,
    DatasetReadError,
    DatasetReadErrorCode,
    DatasetReadLimits,
    DatasetValueKind,
    read_recorded_dataset,
)

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "dataset"
FIXTURE = FIXTURE_ROOT / "complex_sweep.recorded.json"


def _document() -> dict[str, object]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _write_document(root: Path, document: object, *, name: str = "dataset.json") -> Path:
    path = root / name
    path.write_text(json.dumps(document, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path


class RecordedDatasetReaderTests(unittest.TestCase):
    """Verify typed frame, provenance, preservation, and hard-limit semantics."""

    def test_reads_complex_multiaxis_and_scalar_series_with_exact_metadata(self) -> None:
        result = read_recorded_dataset(FIXTURE.resolve(), owned_root=FIXTURE_ROOT.resolve())

        self.assertEqual(result.to_dict()["schema"], DATASET_READ_SCHEMA)
        self.assertEqual(result.dataset_id, "recorded-complex-sweep")
        self.assertEqual(result.backend, "recorded_fixture")
        self.assertEqual(result.backend_version, "1")
        self.assertEqual(len(result.source.sha256), 64)
        self.assertEqual(result.source.size, FIXTURE.stat().st_size)
        self.assertFalse(result.truncated)
        self.assertEqual(result.warnings, ())
        self.assertEqual([axis.name for axis in result.axes], ["frequency", "temperature"])
        self.assertEqual(result.axes[0].to_dict()["schema"], DATASET_AXIS_SCHEMA)
        self.assertEqual(result.axes[0].values, (1_000_000_000.0, 2_000_000_000.0, 3_000_000_000.0))

        complex_frame, real_frame, scalar_frame = result.frames
        self.assertEqual(complex_frame.to_dict()["schema"], DATASET_FRAME_SCHEMA)
        self.assertEqual(complex_frame.shape, (3, 2))
        self.assertEqual(
            [
                (column.name, column.role.value, column.unit, column.value_kind.value)
                for column in complex_frame.columns
            ],
            [
                ("frequency", "axis", "Hz", "real"),
                ("temperature", "axis", "degC", "integer"),
                ("S21", "value", None, "complex"),
            ],
        )
        self.assertEqual(complex_frame.rows[0], (1_000_000_000.0, -40, DatasetComplex(1.0, 0.0)))
        self.assertEqual(complex_frame.rows[1], (1_000_000_000.0, 25, DatasetComplex(0.0, 1.0)))
        self.assertEqual(complex_frame.rows[2], (2_000_000_000.0, -40, DatasetComplex(3.0, 4.0)))
        self.assertEqual(complex_frame.summary.value_kind, DatasetValueKind.COMPLEX)
        self.assertEqual(complex_frame.summary.magnitude_minimum, 2**-0.5)
        self.assertEqual(complex_frame.summary.magnitude_maximum, 5.0)
        self.assertIsNone(complex_frame.summary.minimum)
        self.assertIsNone(complex_frame.summary.maximum)

        self.assertEqual(real_frame.shape, (3,))
        self.assertEqual(real_frame.summary.minimum, 9.25)
        self.assertEqual(real_frame.summary.maximum, 11.5)
        self.assertEqual(scalar_frame.shape, ())
        self.assertEqual(scalar_frame.rows, (("nominal",),))
        self.assertEqual(scalar_frame.summary.to_dict()["minimum"], None)
        encoded_complex = complex_frame.to_dict()["rows"]
        self.assertIsInstance(encoded_complex, list)
        assert isinstance(encoded_complex, list)
        third_row = encoded_complex[2]
        assert isinstance(third_row, list)
        self.assertEqual(third_row[2], {"real": 3.0, "imag": 4.0})

    def test_truncation_is_explicit_but_summary_covers_all_source_values(self) -> None:
        result = read_recorded_dataset(
            FIXTURE.resolve(),
            owned_root=FIXTURE_ROOT.resolve(),
            limits=DatasetReadLimits(max_rows_per_frame=2, max_output_rows=3),
        )

        complex_frame, real_frame, scalar_frame = result.frames
        self.assertTrue(result.truncated)
        self.assertEqual(result.warnings, ("row_limit_reached",))
        self.assertEqual((complex_frame.returned_row_count, complex_frame.total_row_count), (2, 6))
        self.assertEqual(complex_frame.summary.count, 6)
        self.assertEqual((real_frame.returned_row_count, real_frame.total_row_count), (1, 3))
        self.assertEqual(real_frame.summary.minimum, 9.25)
        self.assertEqual(scalar_frame.returned_row_count, 0)
        self.assertEqual(scalar_frame.total_row_count, 1)
        self.assertTrue(scalar_frame.truncated)
        self.assertEqual(result.axes[0].values, (1_000_000_000.0, 2_000_000_000.0, 3_000_000_000.0))

    def test_source_must_be_absolute_canonical_owned_regular_json(self) -> None:
        with self.assertRaises(DatasetReadError) as relative:
            read_recorded_dataset("complex_sweep.recorded.json", owned_root=FIXTURE_ROOT.resolve())
        self.assertIs(relative.exception.code, DatasetReadErrorCode.INVALID_ARGUMENT)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            outside_root = root / "outside"
            outside_root.mkdir()
            outside = _write_document(outside_root, _document())
            owned = root / "owned"
            owned.mkdir()
            with self.assertRaises(DatasetReadError) as escaped:
                read_recorded_dataset(outside, owned_root=owned)
            self.assertIs(escaped.exception.code, DatasetReadErrorCode.SOURCE_NOT_OWNED)

            linked = owned / "linked.json"
            try:
                linked.symlink_to(outside)
            except OSError:
                pass
            else:
                with self.assertRaises(DatasetReadError) as symlink:
                    read_recorded_dataset(linked, owned_root=owned)
                self.assertIs(symlink.exception.code, DatasetReadErrorCode.SOURCE_UNSAFE)

            directory = owned / "directory.json"
            directory.mkdir()
            with self.assertRaises(DatasetReadError) as nonregular:
                read_recorded_dataset(directory, owned_root=owned)
            self.assertIs(nonregular.exception.code, DatasetReadErrorCode.SOURCE_UNSAFE)

    def test_source_byte_and_cell_limits_fail_before_returning_partial_data(self) -> None:
        with self.assertRaises(DatasetReadError) as too_large:
            read_recorded_dataset(
                FIXTURE.resolve(),
                owned_root=FIXTURE_ROOT.resolve(),
                limits=DatasetReadLimits(max_source_bytes=16),
            )
        self.assertIs(too_large.exception.code, DatasetReadErrorCode.SOURCE_TOO_LARGE)

        with self.assertRaises(DatasetReadError) as too_many_cells:
            read_recorded_dataset(
                FIXTURE.resolve(),
                owned_root=FIXTURE_ROOT.resolve(),
                limits=DatasetReadLimits(max_source_cells=9),
            )
        self.assertIs(too_many_cells.exception.code, DatasetReadErrorCode.LIMIT_EXCEEDED)

    def test_source_identity_change_during_read_is_detected(self) -> None:
        real_fstat = os.fstat
        call_count = 0

        def changing_fstat(descriptor: int) -> os.stat_result:
            nonlocal call_count
            call_count += 1
            result = real_fstat(descriptor)
            if call_count == 2:
                values = list(result)
                values[6] = result.st_size + 1
                return os.stat_result(values)
            return result

        with (
            mock.patch("ads_bridge.dataset.os.fstat", side_effect=changing_fstat),
            self.assertRaises(DatasetReadError) as changed,
        ):
            read_recorded_dataset(FIXTURE.resolve(), owned_root=FIXTURE_ROOT.resolve())
        self.assertIs(changed.exception.code, DatasetReadErrorCode.SOURCE_CHANGED)

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX ownership semantics are unavailable")
    def test_posix_owned_root_and_source_must_not_be_group_or_other_writable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = _write_document(root, _document())
            os.chmod(root, 0o700)
            os.chmod(source, 0o622)
            with self.assertRaises(DatasetReadError) as unsafe_source:
                read_recorded_dataset(source, owned_root=root)
            self.assertIs(unsafe_source.exception.code, DatasetReadErrorCode.SOURCE_UNSAFE)

            os.chmod(source, 0o600)
            os.chmod(root, 0o722)
            with self.assertRaises(DatasetReadError) as unsafe_root:
                read_recorded_dataset(source, owned_root=root)
            self.assertIs(unsafe_root.exception.code, DatasetReadErrorCode.SOURCE_UNSAFE)


class RecordedDatasetValidationTests(unittest.TestCase):
    """Verify malformed and unsupported recorded semantics fail closed."""

    def _assert_document_error(self, document: object, expected: DatasetReadErrorCode) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = _write_document(root, document)
            with self.assertRaises(DatasetReadError) as raised:
                read_recorded_dataset(source, owned_root=root)
            self.assertIs(raised.exception.code, expected)

    def test_unknown_schema_backend_kind_and_fields_are_explicit(self) -> None:
        cases: tuple[tuple[dict[str, object], DatasetReadErrorCode], ...] = (
            ({**_document(), "schema": "ads-bridge-recorded-dataset/2"}, DatasetReadErrorCode.UNSUPPORTED_SCHEMA),
            ({**_document(), "backend": "keysight.ads.dataset"}, DatasetReadErrorCode.UNSUPPORTED_BACKEND),
        )
        for document, expected in cases:
            with self.subTest(expected=expected.value):
                self._assert_document_error(document, expected)

        unsupported_kind = _document()
        series = unsupported_kind["series"]
        assert isinstance(series, list)
        assert isinstance(series[0], dict)
        series[0]["value_kind"] = "boolean"
        self._assert_document_error(unsupported_kind, DatasetReadErrorCode.UNSUPPORTED_VALUE_KIND)

        extra = _document()
        extra["unexpected"] = True
        self._assert_document_error(extra, DatasetReadErrorCode.INVALID_DATASET)

    def test_shape_axis_value_and_complex_component_mismatches_are_rejected(self) -> None:
        shape = _document()
        shape_series = shape["series"]
        assert isinstance(shape_series, list) and isinstance(shape_series[0], dict)
        shape_series[0]["shape"] = [6]
        self._assert_document_error(shape, DatasetReadErrorCode.INVALID_DATASET)

        missing_axis = _document()
        missing_series = missing_axis["series"]
        assert isinstance(missing_series, list) and isinstance(missing_series[0], dict)
        missing_series[0]["axes"] = ["missing"]
        missing_series[0]["shape"] = [6]
        self._assert_document_error(missing_axis, DatasetReadErrorCode.INVALID_DATASET)

        short = _document()
        short_series = short["series"]
        assert isinstance(short_series, list) and isinstance(short_series[0], dict)
        short_series[0]["values"] = short_series[0]["values"][:-1]
        self._assert_document_error(short, DatasetReadErrorCode.INVALID_DATASET)

        complex_value = _document()
        complex_series = complex_value["series"]
        assert isinstance(complex_series, list) and isinstance(complex_series[0], dict)
        values = complex_series[0]["values"]
        assert isinstance(values, list)
        values[0] = {"real": 1.0, "imag": 0.0, "phase": 0.0}
        self._assert_document_error(complex_value, DatasetReadErrorCode.INVALID_DATASET)

    def test_duplicate_json_fields_non_utf8_and_nonfinite_constants_are_rejected(self) -> None:
        cases = (
            b'{"schema":"ads-bridge-recorded-dataset/1","schema":"duplicate"}',
            b'{"schema":"ads-bridge-recorded-dataset/1","value":NaN}',
        )
        for content in cases:
            with self.subTest(content=content), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                source = root / "dataset.json"
                source.write_bytes(content)
                with self.assertRaises(DatasetReadError) as raised:
                    read_recorded_dataset(source, owned_root=root)
                self.assertIs(raised.exception.code, DatasetReadErrorCode.INVALID_JSON)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / "dataset.json"
            source.write_bytes(b"\xff")
            with self.assertRaises(DatasetReadError) as invalid_encoding:
                read_recorded_dataset(source, owned_root=root)
            self.assertIs(invalid_encoding.exception.code, DatasetReadErrorCode.INVALID_ENCODING)

    def test_extreme_numeric_and_unicode_values_fail_with_typed_errors(self) -> None:
        extreme = _document()
        series = extreme["series"]
        assert isinstance(series, list) and isinstance(series[1], dict)
        values = series[1]["values"]
        assert isinstance(values, list)
        values[0] = 10**400
        self._assert_document_error(extreme, DatasetReadErrorCode.LIMIT_EXCEEDED)

        surrogate = _document()
        surrogate_series = surrogate["series"]
        assert isinstance(surrogate_series, list) and isinstance(surrogate_series[2], dict)
        surrogate_series[2]["values"] = ["\ud800"]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / "dataset.json"
            source.write_text(json.dumps(surrogate, ensure_ascii=True, separators=(",", ":")), encoding="utf-8")
            with self.assertRaises(DatasetReadError) as invalid_surrogate:
                read_recorded_dataset(source, owned_root=root)
            self.assertIs(invalid_surrogate.exception.code, DatasetReadErrorCode.INVALID_DATASET)

    def test_invalid_limits_are_rejected(self) -> None:
        for value in (0, True, 500_001):
            with self.subTest(value=value), self.assertRaises(ValueError):
                DatasetReadLimits(max_output_rows=value)


if __name__ == "__main__":
    unittest.main()
