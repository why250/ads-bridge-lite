"""Unit tests for deterministic, isolated, verified remote deployment."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
import tempfile
import unittest
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.config import (  # noqa: E402
    BridgeProfile,
    ConfigurationDiscovery,
    ConfigurationSource,
    ProfileSelectionSource,
)
from ads_bridge.deployment import (  # noqa: E402
    DEPLOYMENT_SCHEMA,
    DeploymentError,
    DeploymentErrorCode,
    DeploymentManager,
    DeploymentState,
    build_deployment_bundle,
)
from ads_bridge.ssh import SSHCommandResult, SSHRunner  # noqa: E402


@dataclass
class _RemoteNode:
    kind: str
    mode: int
    content: bytes = b""


class _FakeDeploymentRunner(SSHRunner):
    def __init__(
        self,
        profile: BridgeProfile,
        *,
        corrupt_hashes: bool = False,
        transient_hash_failures: int = 0,
    ) -> None:
        self._fake_profile = profile
        self.nodes: dict[PurePosixPath, _RemoteNode] = {}
        self.calls: list[tuple[tuple[str, ...], bytes | None]] = []
        self.corrupt_hashes = corrupt_hashes
        self.transient_hash_failures = transient_hash_failures

    @property
    def profile(self) -> BridgeProfile:
        return self._fake_profile

    def run(
        self,
        remote_argv: Sequence[str],
        *,
        input_bytes: bytes | None = None,
        timeout_seconds: float = 30.0,
    ) -> SSHCommandResult:
        argv = tuple(remote_argv)
        self.calls.append((argv, input_bytes))
        if argv[:2] == ("id", "-u"):
            return self._result(stdout=b"1000\n")
        if argv and argv[0] == "mkdir":
            return self._mkdir(argv)
        if argv and argv[0] == "stat":
            return self._stat(argv)
        if argv and argv[0] == "test":
            return self._test(argv)
        if argv and argv[0] == "tar":
            return self._tar(argv, input_bytes)
        if argv and argv[0] == "chmod":
            return self._chmod(argv)
        if argv and argv[0] == "find":
            return self._find(argv)
        if argv and argv[0] == "sha256sum":
            return self._sha256sum(argv)
        if argv and argv[0] == "mv":
            return self._mv(argv)
        return self._result(returncode=127)

    @staticmethod
    def _result(*, returncode: int = 0, stdout: bytes = b"", stderr: bytes = b"") -> SSHCommandResult:
        return SSHCommandResult(returncode=returncode, stdout=stdout, stderr=stderr, duration_seconds=0)

    def _mkdir(self, argv: tuple[str, ...]) -> SSHCommandResult:
        paths = self._paths_after_double_dash(argv)
        mode = int(argv[argv.index("-m") + 1], 8)
        for path in paths:
            if path in self.nodes:
                if "-p" not in argv:
                    return self._result(returncode=1)
                continue
            self.nodes[path] = _RemoteNode("d", mode)
        return self._result()

    def _stat(self, argv: tuple[str, ...]) -> SSHCommandResult:
        output = bytearray()
        for path in self._paths_after_double_dash(argv):
            node = self.nodes.get(path)
            if node is None:
                return self._result(returncode=1)
            kind = "directory" if node.kind == "d" else "regular file"
            output.extend(f"{kind}\0{1000}\0{node.mode:o}\0".encode("ascii"))
        return self._result(stdout=bytes(output))

    def _test(self, argv: tuple[str, ...]) -> SSHCommandResult:
        path = PurePosixPath(argv[-1])
        if argv[1] == "-e":
            return self._result(returncode=0 if path in self.nodes else 1)
        if argv[1] == "-L":
            return self._result(returncode=1)
        return self._result(returncode=2)

    def _tar(self, argv: tuple[str, ...], input_bytes: bytes | None) -> SSHCommandResult:
        if input_bytes is None:
            return self._result(returncode=2)
        directory_option = next(argument for argument in argv if argument.startswith("--directory="))
        root = PurePosixPath(directory_option.split("=", 1)[1])
        try:
            with tarfile.open(fileobj=io.BytesIO(input_bytes), mode="r:") as archive:
                for member in archive.getmembers():
                    path = root / PurePosixPath(member.name)
                    if member.isdir():
                        self.nodes[path] = _RemoteNode("d", member.mode)
                    elif member.isfile():
                        extracted = archive.extractfile(member)
                        if extracted is None:
                            return self._result(returncode=2)
                        self.nodes[path] = _RemoteNode("f", member.mode, extracted.read())
                    else:
                        return self._result(returncode=2)
        except tarfile.TarError:
            return self._result(returncode=2)
        return self._result()

    def _chmod(self, argv: tuple[str, ...]) -> SSHCommandResult:
        mode = int(argv[1], 8)
        for path in self._paths_after_double_dash(argv):
            node = self.nodes.get(path)
            if node is None:
                return self._result(returncode=1)
            node.mode = mode
        return self._result()

    def _find(self, argv: tuple[str, ...]) -> SSHCommandResult:
        root = PurePosixPath(argv[1])
        output = bytearray()
        for path, node in sorted(self.nodes.items(), key=lambda item: item[0].as_posix()):
            if path == root or not path.is_relative_to(root):
                continue
            relative = path.relative_to(root).as_posix()
            output.extend(relative.encode("ascii") + b"\0" + node.kind.encode("ascii") + b"\0")
        return self._result(stdout=bytes(output))

    def _sha256sum(self, argv: tuple[str, ...]) -> SSHCommandResult:
        output = bytearray()
        for index, path in enumerate(self._paths_after_double_dash(argv)):
            node = self.nodes.get(path)
            if node is None or node.kind != "f":
                return self._result(returncode=1)
            digest = hashlib.sha256(node.content).hexdigest()
            if (self.corrupt_hashes or self.transient_hash_failures > 0) and index == 0:
                digest = "0" * 64
            output.extend(f"{digest}  {path}\n".encode("ascii"))
        if self.transient_hash_failures > 0:
            self.transient_hash_failures -= 1
        return self._result(stdout=bytes(output))

    def _mv(self, argv: tuple[str, ...]) -> SSHCommandResult:
        source = PurePosixPath(argv[-2])
        destination = PurePosixPath(argv[-1])
        if destination in self.nodes:
            return self._result(returncode=1)
        owned = [(path, node) for path, node in self.nodes.items() if path == source or path.is_relative_to(source)]
        if not owned:
            return self._result(returncode=1)
        for path, _node in owned:
            del self.nodes[path]
        for path, node in owned:
            relative = path.relative_to(source)
            self.nodes[destination / relative] = node
        return self._result()

    @staticmethod
    def _paths_after_double_dash(argv: tuple[str, ...]) -> tuple[PurePosixPath, ...]:
        start = argv.index("--") + 1
        return tuple(PurePosixPath(value) for value in argv[start:])


class DeploymentTests(unittest.TestCase):
    """Verify bundle determinism, isolation, publication, and fail-closed checks."""

    @staticmethod
    def _profile(*, name: str = "Lab", remote_root: str = "/home/userone/.local/share/ads-bridge") -> BridgeProfile:
        return BridgeProfile(
            name=name,
            ssh_target="IC_Server",
            remote_root=PurePosixPath(remote_root),
            config=ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE),
            selection_source=ProfileSelectionSource.EXPLICIT,
            value_sources={},
            remote_user="userone",
        )

    @staticmethod
    def _write_source(path: Path, *, marker: str = "one") -> None:
        path.mkdir(parents=True)
        (path / "__init__.py").write_text(f'MARKER = "{marker}"\n', encoding="utf-8")
        (path / "_version.py").write_text('__version__ = "0.1"\n', encoding="utf-8")
        (path / "addon.py").write_text("def start_addon():\n    return None\n", encoding="utf-8")
        (path / "py.typed").write_text("\n", encoding="utf-8")

    def test_bundle_is_deterministic_bounded_and_has_an_exact_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "ads_bridge"
            self._write_source(source)
            cache = source / "__pycache__"
            cache.mkdir()
            (cache / "addon.cpython-314.pyc").write_bytes(b"generated")
            (source / "addon.pyc").write_bytes(b"generated")
            profile = self._profile()
            first = build_deployment_bundle(profile, client_id="client-a", source_directory=source)
            second = build_deployment_bundle(profile, client_id="client-a", source_directory=source)

        self.assertEqual(first, second)
        self.assertEqual(first.archive_sha256, hashlib.sha256(first.archive_bytes).hexdigest())
        manifest = json.loads(first.manifest_bytes)
        self.assertEqual(manifest["schema"], DEPLOYMENT_SCHEMA)
        self.assertEqual(manifest["bundle_sha256"], first.bundle_sha256)
        self.assertEqual(manifest["client_id"], "client-a")
        self.assertEqual(manifest["profile_scope"], profile.scope_key)
        self.assertEqual(
            [record["path"] for record in manifest["files"]], [file.path.as_posix() for file in first.files]
        )
        with tarfile.open(fileobj=io.BytesIO(first.archive_bytes), mode="r:") as archive:
            self.assertEqual(
                [member.name for member in archive.getmembers()],
                ["ads_bridge", "manifest.json", *(file.path.as_posix() for file in first.files)],
            )

    def test_layout_isolates_profile_case_client_and_content(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "ads_bridge"
            self._write_source(source)
            upper = build_deployment_bundle(self._profile(name="Lab"), client_id="client-a", source_directory=source)
            lower = build_deployment_bundle(self._profile(name="lab"), client_id="client-a", source_directory=source)
            other_client = build_deployment_bundle(
                self._profile(name="Lab"), client_id="client-b", source_directory=source
            )
            self._write_source(root / "changed", marker="two")
            changed = build_deployment_bundle(
                self._profile(name="Lab"), client_id="client-a", source_directory=root / "changed"
            )

        self.assertNotEqual(upper.layout.profile_root, lower.layout.profile_root)
        self.assertNotEqual(upper.layout.client_root, other_client.layout.client_root)
        self.assertNotEqual(upper.layout.release_root, changed.layout.release_root)
        self.assertTrue(upper.layout.release_root.is_relative_to(upper.layout.client_root))

    def test_invalid_sources_and_client_ids_fail_before_remote_access(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "ads_bridge"
            self._write_source(source)
            profile = self._profile()

            with self.assertRaises(ValueError):
                build_deployment_bundle(profile, client_id="Client", source_directory=source)
            with self.assertRaises(DeploymentError):
                build_deployment_bundle(profile, client_id="client", source_directory=Path("relative"))

            (source / "unexpected.txt").write_text("unexpected", encoding="utf-8")
            with self.assertRaises(DeploymentError) as caught:
                build_deployment_bundle(profile, client_id="client", source_directory=source)
            self.assertIs(caught.exception.code, DeploymentErrorCode.INVALID_SOURCE)

            (source / "unexpected.txt").unlink()
            (source / "addon.py").unlink()
            with self.assertRaises(DeploymentError):
                build_deployment_bundle(profile, client_id="client", source_directory=source)

    def test_deploy_creates_verified_release_then_reuses_it_without_upload(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "ads_bridge"
            self._write_source(source)
            profile = self._profile()
            bundle = build_deployment_bundle(profile, client_id="client-a", source_directory=source)
            runner = _FakeDeploymentRunner(profile)
            manager = DeploymentManager(runner)

            created = manager.deploy(bundle)
            uploads_after_create = sum(input_bytes is not None for _argv, input_bytes in runner.calls)
            reused = manager.deploy(bundle)
            uploads_after_reuse = sum(input_bytes is not None for _argv, input_bytes in runner.calls)

        self.assertIs(created.state, DeploymentState.CREATED)
        self.assertIs(reused.state, DeploymentState.REUSED)
        self.assertEqual(created.release_root, bundle.layout.release_root)
        self.assertEqual(uploads_after_create, 1)
        self.assertEqual(uploads_after_reuse, 1)
        self.assertFalse(
            any(
                path != bundle.layout.staging_root and path.is_relative_to(bundle.layout.staging_root)
                for path in runner.nodes
            )
        )
        self.assertEqual(runner.nodes[bundle.layout.release_root].mode, 0o700)
        self.assertEqual(runner.nodes[bundle.layout.manifest_path].mode, 0o600)

    def test_new_owned_release_retries_only_transient_content_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "ads_bridge"
            self._write_source(source)
            profile = self._profile()
            bundle = build_deployment_bundle(profile, client_id="client-a", source_directory=source)
            runner = _FakeDeploymentRunner(profile, transient_hash_failures=1)
            with patch("ads_bridge.deployment.time.sleep") as sleep:
                created = DeploymentManager(runner).deploy(bundle)

        self.assertIs(created.state, DeploymentState.CREATED)
        self.assertEqual(runner.transient_hash_failures, 0)
        sleep.assert_called_once_with(0.05)

    def test_tampered_bundle_unsafe_layout_and_digest_mismatch_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "ads_bridge"
            self._write_source(source)
            profile = self._profile()
            bundle = build_deployment_bundle(profile, client_id="client-a", source_directory=source)

            tampered_bytes = b"not a tar archive"
            tampered = replace(
                bundle,
                archive_bytes=tampered_bytes,
                archive_sha256=hashlib.sha256(tampered_bytes).hexdigest(),
            )
            untouched_runner = _FakeDeploymentRunner(profile)
            with self.assertRaises(DeploymentError) as caught:
                DeploymentManager(untouched_runner).deploy(tampered)
            self.assertIs(caught.exception.code, DeploymentErrorCode.INVALID_BUNDLE)
            self.assertEqual(untouched_runner.calls, [])

            unsafe_runner = _FakeDeploymentRunner(profile)
            unsafe_runner.nodes[profile.remote_root] = _RemoteNode("d", 0o755)
            with self.assertRaises(DeploymentError) as caught:
                DeploymentManager(unsafe_runner).deploy(bundle)
            self.assertIs(caught.exception.code, DeploymentErrorCode.REMOTE_LAYOUT_UNSAFE)
            self.assertFalse(any(input_bytes is not None for _argv, input_bytes in unsafe_runner.calls))

            corrupt_runner = _FakeDeploymentRunner(profile, corrupt_hashes=True)
            with self.assertRaises(DeploymentError) as caught:
                DeploymentManager(corrupt_runner).deploy(bundle)
            self.assertIs(caught.exception.code, DeploymentErrorCode.REMOTE_CONTENT_MISMATCH)
            self.assertFalse(bundle.layout.release_root in corrupt_runner.nodes)
            self.assertEqual(sum(argv[0] == "sha256sum" for argv, _input in corrupt_runner.calls), 3)


if __name__ == "__main__":
    unittest.main()
