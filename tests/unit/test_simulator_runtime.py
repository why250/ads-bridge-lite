"""Unit tests for pure ADS install-root and runtime-file discovery."""

from __future__ import annotations

import os
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.simulator_runtime import (  # noqa: E402
    ADS_2025_LAYOUT,
    ADS_2025_LAYOUT_ID,
    MAX_VERSION_FILE_BYTES,
    SIMULATOR_RUNTIME_SCHEMA,
    AdsRuntimeLayout,
    AdsRuntimeResolver,
    RuntimeAvailability,
    RuntimeCandidateFailureCode,
    RuntimeCapability,
    RuntimeCapabilitySpec,
    RuntimeRootError,
    RuntimeRootErrorCode,
    RuntimeVersionFailureCode,
    iter_available_files,
)


def _make_file(root: Path, relative_path: str, content: bytes = b"fixture\n", mode: int = 0o755) -> Path:
    path = root.joinpath(*relative_path.split("/"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(mode)
    return path


def _make_ads_2025_fixture(root: Path) -> None:
    _make_file(root, "bin/hpeesofsim")
    _make_file(root, "tools/python/bin/python3.12")
    _make_file(root, "bin/ds_export")
    _make_file(root, "bin/dsdump")
    _make_file(root, "bin/sim-bootscript.sh")
    _make_file(root, "bin/bootscript.sh")
    _make_file(root, "bin/eesofboot.sh")
    _make_file(root, "bin/semver.txt", b"2025.0.0\n", 0o644)


def _tree_snapshot(root: Path) -> tuple[tuple[str, int, int, bytes], ...]:
    snapshot: list[tuple[str, int, int, bytes]] = []
    for path in sorted(root.rglob("*"), key=lambda value: value.as_posix()):
        metadata = path.lstat()
        content = path.read_bytes() if path.is_file() and not path.is_symlink() else b""
        snapshot.append(
            (
                path.relative_to(root).as_posix(),
                metadata.st_mode,
                metadata.st_size,
                content,
            )
        )
    return tuple(snapshot)


class AdsRuntimeResolverTests(unittest.TestCase):
    """Verify deterministic discovery without launching or modifying ADS."""

    def test_resolves_complete_ads_2025_fixture_with_stable_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "ADS2025"
            root.mkdir()
            _make_ads_2025_fixture(root)

            resolution = AdsRuntimeResolver().resolve(root)

            self.assertEqual(resolution.layout_id, ADS_2025_LAYOUT_ID)
            self.assertEqual(resolution.install_root.canonical_path, str(root))
            self.assertEqual(resolution.version.availability, RuntimeAvailability.AVAILABLE)
            self.assertEqual(resolution.version.version, "2025.0.0")
            self.assertEqual(
                tuple(value.capability for value in resolution.capabilities),
                tuple(value.capability for value in ADS_2025_LAYOUT.capabilities),
            )
            self.assertTrue(
                all(value.availability is RuntimeAvailability.AVAILABLE for value in resolution.capabilities)
            )
            python = resolution.capability(RuntimeCapability.BUNDLED_PYTHON)
            self.assertIsNotNone(python.selected)
            self.assertEqual(
                python.selected.relative_path if python.selected is not None else None,
                "tools/python/bin/python3.12",
            )
            self.assertEqual(
                tuple(value.relative_path for value in iter_available_files(resolution)),
                tuple(value.relative_candidates[0] for value in ADS_2025_LAYOUT.capabilities),
            )
            public = resolution.to_dict()
            self.assertEqual(public["schema"], SIMULATOR_RUNTIME_SCHEMA)
            self.assertFalse(public["executed"])
            self.assertFalse(public["environment_loaded"])
            self.assertFalse(public["license_checked"])
            self.assertEqual(public, AdsRuntimeResolver().resolve(root).to_dict())

    def test_resolution_does_not_execute_network_or_modify_the_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "ADS2025"
            root.mkdir()
            _make_ads_2025_fixture(root)
            before = _tree_snapshot(root)

            with (
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("process execution attempted")),
                mock.patch.object(subprocess, "run", side_effect=AssertionError("process execution attempted")),
                mock.patch.object(os, "system", side_effect=AssertionError("shell execution attempted")),
                mock.patch.object(socket, "create_connection", side_effect=AssertionError("network attempted")),
            ):
                resolution = AdsRuntimeResolver().resolve(root)

            self.assertEqual(resolution.version.version, "2025.0.0")
            self.assertEqual(_tree_snapshot(root), before)

    def test_missing_capabilities_are_typed_unavailable_without_guessing(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "ADS2025"
            root.mkdir()

            resolution = AdsRuntimeResolver().resolve(root)

            self.assertTrue(
                all(value.availability is RuntimeAvailability.UNAVAILABLE for value in resolution.capabilities)
            )
            self.assertTrue(all(value.selected is None for value in resolution.capabilities))
            self.assertTrue(
                all(
                    value.failures[0].code is RuntimeCandidateFailureCode.NOT_FOUND for value in resolution.capabilities
                )
            )
            self.assertEqual(resolution.version.availability, RuntimeAvailability.UNAVAILABLE)
            self.assertIs(resolution.version.failure_code, RuntimeVersionFailureCode.NOT_FOUND)

    def test_candidate_fallback_is_ordered_and_retains_prior_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "ADS2025"
            root.mkdir()
            fallback = _make_file(root, "tools/python/bin/python3")
            layout = AdsRuntimeLayout(
                layout_id="test.ads-2025/1",
                expected_version_major=2025,
                capabilities=(
                    RuntimeCapabilitySpec(
                        RuntimeCapability.BUNDLED_PYTHON,
                        ("tools/python/bin/python3.12", "tools/python/bin/python3"),
                    ),
                ),
                version_candidates=("bin/semver.txt",),
            )

            result = AdsRuntimeResolver(layout).resolve(root).capability(RuntimeCapability.BUNDLED_PYTHON)

            self.assertEqual(result.availability, RuntimeAvailability.AVAILABLE)
            self.assertEqual(result.selected.canonical_path if result.selected is not None else None, str(fallback))
            self.assertEqual(len(result.failures), 1)
            self.assertIs(result.failures[0].code, RuntimeCandidateFailureCode.NOT_FOUND)


class AdsRuntimeFailureTests(unittest.TestCase):
    """Verify roots, candidates, and version evidence fail closed."""

    def test_refuses_relative_filesystem_root_missing_file_and_noncanonical_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary).resolve()
            install_root = temporary_root / "ADS2025"
            install_root.mkdir()
            plain_file = temporary_root / "plain-file"
            plain_file.write_bytes(b"not a directory")
            missing = temporary_root / "missing"
            noncanonical = install_root / ".." / "ADS2025"
            cases: tuple[tuple[object, RuntimeRootErrorCode], ...] = (
                ("ADS2025", RuntimeRootErrorCode.NOT_ABSOLUTE),
                (Path(install_root.anchor), RuntimeRootErrorCode.FILESYSTEM_ROOT_DISALLOWED),
                (missing, RuntimeRootErrorCode.NOT_FOUND),
                (plain_file, RuntimeRootErrorCode.NOT_DIRECTORY),
                (noncanonical, RuntimeRootErrorCode.NOT_CANONICAL),
                (object(), RuntimeRootErrorCode.INVALID_TYPE),
            )
            for supplied, expected_code in cases:
                with self.subTest(supplied=str(supplied)):
                    with self.assertRaises(RuntimeRootError) as raised:
                        AdsRuntimeResolver().resolve(supplied)  # type: ignore[arg-type]
                    self.assertIs(raised.exception.code, expected_code)

    def test_refuses_symlink_install_root_when_supported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary).resolve()
            install_root = temporary_root / "ADS2025"
            install_root.mkdir()
            linked_root = temporary_root / "ADS2025-link"
            try:
                linked_root.symlink_to(install_root, target_is_directory=True)
            except OSError:
                self.skipTest("directory symlinks are unavailable on this platform")

            with self.assertRaises(RuntimeRootError) as raised:
                AdsRuntimeResolver().resolve(linked_root)

            self.assertIs(raised.exception.code, RuntimeRootErrorCode.SYMLINK_DISALLOWED)

    def test_refuses_symlink_directory_and_nonexecutable_candidates(self) -> None:
        layout = AdsRuntimeLayout(
            layout_id="test.ads-2025/1",
            expected_version_major=2025,
            capabilities=(
                RuntimeCapabilitySpec(RuntimeCapability.HPEESOFSIM, ("bin/hpeesofsim",)),
                RuntimeCapabilitySpec(RuntimeCapability.DATASET_EXPORT, ("bin/ds_export",)),
                RuntimeCapabilitySpec(RuntimeCapability.DATASET_DUMP, ("bin/dsdump",)),
            ),
            version_candidates=("bin/semver.txt",),
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "ADS2025"
            root.mkdir()
            outside = Path(temporary).resolve() / "outside"
            outside.write_bytes(b"outside")
            symlink = root / "bin" / "hpeesofsim"
            symlink.parent.mkdir()
            symlink_supported = True
            try:
                symlink.symlink_to(outside)
            except OSError:
                symlink_supported = False
            (root / "bin" / "ds_export").mkdir()
            _make_file(root, "bin/dsdump", mode=0o644)

            with mock.patch("ads_bridge.simulator_runtime.os.access", return_value=False):
                resolution = AdsRuntimeResolver(layout).resolve(root)

            if symlink_supported:
                self.assertIs(
                    resolution.capability(RuntimeCapability.HPEESOFSIM).failures[0].code,
                    RuntimeCandidateFailureCode.SYMLINK_DISALLOWED,
                )
            else:
                self.assertIs(
                    resolution.capability(RuntimeCapability.HPEESOFSIM).failures[0].code,
                    RuntimeCandidateFailureCode.NOT_FOUND,
                )
            self.assertIs(
                resolution.capability(RuntimeCapability.DATASET_EXPORT).failures[0].code,
                RuntimeCandidateFailureCode.NOT_REGULAR_FILE,
            )
            self.assertIs(
                resolution.capability(RuntimeCapability.DATASET_DUMP).failures[0].code,
                RuntimeCandidateFailureCode.NOT_EXECUTABLE,
            )

    def test_rejects_absolute_and_traversing_layout_candidates_before_io(self) -> None:
        cases = ("/bin/hpeesofsim", "../bin/hpeesofsim", "bin/../hpeesofsim", "bin\\hpeesofsim", "")
        for candidate in cases:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                RuntimeCapabilitySpec(RuntimeCapability.HPEESOFSIM, (candidate,))

    def test_version_evidence_is_bounded_ascii_and_exact_release_family(self) -> None:
        cases: tuple[tuple[bytes, RuntimeVersionFailureCode], ...] = (
            (b"2024.2.0\n", RuntimeVersionFailureCode.INVALID_CONTENT),
            (b"ADS 2025\n", RuntimeVersionFailureCode.INVALID_CONTENT),
            (b"2025.0.0\xff\n", RuntimeVersionFailureCode.INVALID_ENCODING),
            (b"2" * (MAX_VERSION_FILE_BYTES + 1), RuntimeVersionFailureCode.CONTENT_TOO_LARGE),
        )
        for content, expected_code in cases:
            with self.subTest(code=expected_code.value), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve() / "ADS2025"
                root.mkdir()
                _make_file(root, "bin/semver.txt", content, 0o644)

                version = AdsRuntimeResolver().resolve(root).version

                self.assertIs(version.availability, RuntimeAvailability.UNAVAILABLE)
                self.assertIsNone(version.version)
                self.assertIs(version.failure_code, expected_code)

    def test_version_symlink_is_unavailable_and_not_followed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "ADS2025"
            root.mkdir()
            outside = Path(temporary).resolve() / "version-outside"
            outside.write_bytes(b"2025.0.0\n")
            candidate = root / "bin" / "semver.txt"
            candidate.parent.mkdir()
            try:
                candidate.symlink_to(outside)
            except OSError:
                self.skipTest("file symlinks are unavailable on this platform")

            version = AdsRuntimeResolver().resolve(root).version

            self.assertIs(version.availability, RuntimeAvailability.UNAVAILABLE)
            self.assertIs(version.failure_code, RuntimeVersionFailureCode.FILE_UNAVAILABLE)
            self.assertIsNone(version.source)


class RuntimeModelTests(unittest.TestCase):
    """Reject ambiguous custom layouts before resolver construction."""

    def test_layout_rejects_duplicate_capabilities_candidates_and_versions(self) -> None:
        duplicate_capability = RuntimeCapabilitySpec(RuntimeCapability.HPEESOFSIM, ("bin/hpeesofsim",))
        with self.assertRaises(ValueError):
            AdsRuntimeLayout(
                "test.ads-2025/1",
                2025,
                (duplicate_capability, duplicate_capability),
                ("bin/semver.txt",),
            )
        with self.assertRaises(ValueError):
            RuntimeCapabilitySpec(RuntimeCapability.HPEESOFSIM, ("bin/hpeesofsim", "bin/hpeesofsim"))
        with self.assertRaises(ValueError):
            AdsRuntimeLayout(
                "test.ads-2025/1",
                2025,
                (duplicate_capability,),
                ("bin/semver.txt", "bin/semver.txt"),
            )

    def test_modes_are_permission_bits_not_platform_file_types(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "ADS2025"
            root.mkdir()
            simulator = _make_file(root, "bin/hpeesofsim", mode=0o751)
            layout = AdsRuntimeLayout(
                "test.ads-2025/1",
                2025,
                (RuntimeCapabilitySpec(RuntimeCapability.HPEESOFSIM, ("bin/hpeesofsim",)),),
                ("bin/semver.txt",),
            )

            selected = AdsRuntimeResolver(layout).resolve(root).capability(RuntimeCapability.HPEESOFSIM).selected

            self.assertIsNotNone(selected)
            self.assertEqual(selected.mode if selected is not None else None, stat.S_IMODE(simulator.stat().st_mode))


if __name__ == "__main__":
    unittest.main()
