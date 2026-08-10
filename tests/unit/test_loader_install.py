"""Unit tests for canonical fixed loader artifacts and path isolation."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path, PurePosixPath
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.loader_install as loader_install  # noqa: E402
import ads_bridge.loader_template as loader_template  # noqa: E402
from ads_bridge.config import (  # noqa: E402
    BridgeProfile,
    ConfigurationDiscovery,
    ConfigurationSource,
    ProfileSelectionSource,
)
from ads_bridge.loader_install import (  # noqa: E402
    ADDON_NAME,
    LoaderInstaller,
    LoaderInstallError,
    build_loader_artifact,
)
from ads_bridge.loader_template import (  # noqa: E402
    ACTIVATION_STATE_SCHEMA,
    LOADER_CONFIG_SCHEMA,
    LOADER_MANIFEST_SCHEMA,
    LOADER_VERSION,
)
from ads_bridge.ssh import SSHRunner  # noqa: E402


class LoaderArtifactTests(unittest.TestCase):
    """Verify deterministic trust-root input before any SSH mutation."""

    @staticmethod
    def _profile(*, name: str = "Lab") -> BridgeProfile:
        return BridgeProfile(
            name=name,
            ssh_target="IC_Server",
            remote_user="userone",
            remote_root=PurePosixPath("/home/userone/.local/share/ads-bridge"),
            remote_socket=PurePosixPath("/home/userone/.local/share/ads-bridge/socket/endpoint.sock"),
            local_port=48766,
            config=ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE),
            selection_source=ProfileSelectionSource.EXPLICIT,
            value_sources={},
        )

    def test_artifact_is_canonical_deterministic_and_contains_no_raw_execution(self) -> None:
        profile = self._profile()
        first = build_loader_artifact(
            profile,
            client_id="client-a",
            user_home=PurePosixPath("/home/userone"),
            initial_release_sha256="a" * 64,
        )
        second = build_loader_artifact(
            profile,
            client_id="client-a",
            user_home=PurePosixPath("/home/userone"),
            initial_release_sha256="a" * 64,
        )

        self.assertEqual(first, second)
        self.assertEqual(first.layout.package_root, first.layout.client_root / "loader" / "ads_bridge_loader")
        self.assertEqual(first.layout.socket_path.parent.parent, profile.remote_root / "sockets")
        self.assertLessEqual(len(str(first.layout.socket_path).encode()), 100)
        self.assertEqual(first.layout.addon_xml_path, PurePosixPath("/home/userone/hpeesof/config/eesof_addons.xml"))
        config = json.loads(first.config_bytes)
        manifest = json.loads(first.manifest_bytes)
        state = json.loads(first.activation_bytes)
        self.assertEqual(config["schema"], LOADER_CONFIG_SCHEMA)
        self.assertEqual(manifest["schema"], LOADER_MANIFEST_SCHEMA)
        self.assertEqual(state["schema"], ACTIVATION_STATE_SCHEMA)
        self.assertEqual(state["loader_version"], LOADER_VERSION)
        self.assertEqual(state["active_release_sha256"], "a" * 64)
        self.assertIsNone(state["previous_release_sha256"])
        self.assertEqual(
            [record["path"] for record in manifest["files"]],
            ["ads_bridge_loader/__init__.py", "ads_bridge_loader/config.json"],
        )
        self.assertEqual(manifest["files"][0]["sha256"], hashlib.sha256(first.loader_source).hexdigest())
        self.assertIn(f'Name="{ADDON_NAME}"'.encode(), first.addon_xml_bytes)
        self.assertIn(f'FilePath="{first.layout.package_init}"'.encode(), first.addon_xml_bytes)
        self.assertNotIn(f'FilePath="{first.layout.package_root}"'.encode(), first.addon_xml_bytes)
        self.assertIn(b'Enabled="1"', first.addon_xml_bytes)
        self.assertNotIn(b"raw.python", first.loader_source)
        self.assertNotIn(b"raw.ael", first.loader_source)
        self.assertTrue(first.config_bytes.endswith(b"\n"))
        self.assertEqual(
            first.config_bytes,
            (
                json.dumps(config, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode(),
        )

    def test_profile_client_home_and_digest_are_validated_without_writes(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            before = set(Path(temporary).iterdir())
            with self.assertRaisesRegex(ValueError, "client_id"):
                build_loader_artifact(
                    profile,
                    client_id="Bad Client",
                    user_home=PurePosixPath("/home/userone"),
                    initial_release_sha256="a" * 64,
                )
            with self.assertRaisesRegex(ValueError, "user_home"):
                build_loader_artifact(
                    profile,
                    client_id="client-a",
                    user_home=PurePosixPath("relative"),
                    initial_release_sha256="a" * 64,
                )
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                build_loader_artifact(
                    profile,
                    client_id="client-a",
                    user_home=PurePosixPath("/home/userone"),
                    initial_release_sha256="A" * 64,
                )
            self.assertEqual(set(Path(temporary).iterdir()), before)

    def test_loader_upgrade_activation_requires_explicit_matching_cas(self) -> None:
        artifact = build_loader_artifact(
            self._profile(),
            client_id="client-a",
            user_home=PurePosixPath("/home/userone"),
            initial_release_sha256="a" * 64,
        )
        current = json.loads(artifact.activation_bytes)

        self.assertIsNone(
            loader_install._loader_upgrade_activation(
                current,
                artifact.layout,
                target_release_sha256="a" * 64,
                expected_current_release_sha256=None,
            )
        )
        with self.assertRaisesRegex(LoaderInstallError, "explicit expected current release"):
            loader_install._loader_upgrade_activation(
                current,
                artifact.layout,
                target_release_sha256="b" * 64,
                expected_current_release_sha256=None,
            )
        with self.assertRaisesRegex(LoaderInstallError, "does not match"):
            loader_install._loader_upgrade_activation(
                current,
                artifact.layout,
                target_release_sha256="b" * 64,
                expected_current_release_sha256="c" * 64,
            )

        replacement = loader_install._loader_upgrade_activation(
            current,
            artifact.layout,
            target_release_sha256="b" * 64,
            expected_current_release_sha256="a" * 64,
        )
        self.assertIsNotNone(replacement)
        if replacement is None:  # pragma: no cover - unittest narrowing
            raise AssertionError("loader release migration did not produce activation state")
        self.assertEqual(replacement["generation"], 2)
        self.assertEqual(replacement["active_release_sha256"], "b" * 64)
        self.assertIsNone(replacement["previous_release_sha256"])
        self.assertIsNone(replacement["last_request_id"])

    def test_installer_construction_has_no_ssh_or_filesystem_side_effect(self) -> None:
        profile = self._profile()
        with tempfile.TemporaryDirectory() as temporary:
            control = Path(temporary).resolve()
            runner = SSHRunner.from_profile(profile, control_directory=control)
            before = set(control.iterdir())
            installer = LoaderInstaller(runner, client_id="client-a")

            self.assertIsInstance(installer, LoaderInstaller)
            self.assertEqual(set(control.iterdir()), before)


class LoaderStartupDiagnosticTests(unittest.TestCase):
    """Keep live startup failures bounded while preserving the failing stage."""

    def tearDown(self) -> None:
        loader_template._RUNTIME = None
        loader_template._PENDING_RUNTIME = None
        loader_template._PENDING_HANDLE = None
        loader_template._PENDING_CONTEXT = None
        loader_template._SHUTDOWN_HANDLE = None

    @staticmethod
    def _config() -> dict[str, object]:
        return {
            "schema": loader_template.LOADER_CONFIG_SCHEMA,
            "loader_version": loader_template.LOADER_VERSION,
            "profile_scope": "default-8cfaacbbf96a",
            "client_id": "diagnostic-test",
            "socket_path": "/tmp/ads-bridge-test/endpoint.sock",
        }

    @staticmethod
    def _state() -> dict[str, object]:
        return {
            "schema": loader_template.ACTIVATION_STATE_SCHEMA,
            "loader_version": loader_template.LOADER_VERSION,
            "profile_scope": "default-8cfaacbbf96a",
            "client_id": "diagnostic-test",
            "generation": 1,
            "active_release_sha256": "a" * 64,
            "previous_release_sha256": None,
            "last_request_id": None,
        }

    def test_internal_error_codes_are_an_exact_allowlist(self) -> None:
        expected_stages = (
            "VERIFY_LOADER",
            "READ_ACTIVATION",
            "READ_PREVIOUS_STARTUP",
            "LOAD_RELEASE",
            "CREATE_RUNTIME",
            "BUILD_STARTING_STATE",
            "WRITE_STARTING_STATE",
            "QUEUE_GUI_START",
        )

        self.assertEqual(loader_template._STARTUP_INTERNAL_STAGES, expected_stages)
        self.assertEqual(
            {loader_template._startup_internal_error_code(stage) for stage in expected_stages},
            {f"INTERNAL_ERROR_{stage}" for stage in expected_stages},
        )
        self.assertEqual(loader_template._startup_internal_error_code("UNLISTED"), "INTERNAL_ERROR")

    def test_each_prequeue_internal_failure_reports_only_its_stage(self) -> None:
        config = self._config()
        state = self._state()
        state_path = Path("/private/runtime/activation.json")
        package = ModuleType("diagnostic_release")
        release_runtime = object()
        handle = SimpleNamespace(cancel=lambda: True)
        runtime = SimpleNamespace(queue_gui=lambda _callback: handle)
        failures = {
            "VERIFY_LOADER": "_load_config_and_verify_loader",
            "READ_ACTIVATION": "_load_activation_state",
            "READ_PREVIOUS_STARTUP": "_load_startup_state",
            "LOAD_RELEASE": "_load_release",
            "CREATE_RUNTIME": "_LoaderRuntime",
            "BUILD_STARTING_STATE": "_startup_state",
            "WRITE_STARTING_STATE": "_save_startup_state",
        }

        for expected_stage, failing_name in failures.items():
            with self.subTest(stage=expected_stage), ExitStack() as stack:
                self.tearDown()
                defaults: dict[str, object] = {
                    "_load_config_and_verify_loader": (config, state_path),
                    "_load_activation_state": state,
                    "_load_startup_state": None,
                    "_client_root": Path("/private/client"),
                    "_load_release": (package, release_runtime),
                    "_LoaderRuntime": runtime,
                    "_save_startup_state": None,
                }
                for name, return_value in defaults.items():
                    if name == failing_name:
                        stack.enter_context(patch.object(loader_template, name, side_effect=ValueError("secret-value")))
                    else:
                        stack.enter_context(patch.object(loader_template, name, return_value=return_value))
                if failing_name == "_startup_state":
                    stack.enter_context(
                        patch.object(loader_template, "_startup_state", side_effect=ValueError("secret-value"))
                    )

                with self.assertRaises(RuntimeError) as captured:
                    loader_template.setup_addon(None)

                self.assertEqual(
                    str(captured.exception),
                    f"ADS Bridge loader failed closed: INTERNAL_ERROR_{expected_stage}.",
                )
                self.assertNotIn("secret-value", str(captured.exception))

    def test_load_release_internal_failure_persists_only_bounded_code(self) -> None:
        config = self._config()
        state = self._state()
        state_path = Path("/private/runtime/activation.json")
        with (
            patch.object(loader_template, "_load_config_and_verify_loader", return_value=(config, state_path)),
            patch.object(loader_template, "_load_activation_state", return_value=state),
            patch.object(loader_template, "_load_startup_state", return_value=None),
            patch.object(loader_template, "_client_root", return_value=Path("/private/client")),
            patch.object(loader_template, "_load_release", side_effect=ValueError("secret-value")),
            patch.object(loader_template, "_save_startup_state") as save_startup,
            self.assertRaisesRegex(RuntimeError, r"INTERNAL_ERROR_LOAD_RELEASE\.$"),
        ):
            loader_template.setup_addon(None)

        self.assertEqual(save_startup.call_count, 1)
        replacement = save_startup.call_args.kwargs["replacement"]
        self.assertEqual(replacement["phase"], "failed")
        self.assertEqual(replacement["error_code"], "INTERNAL_ERROR_LOAD_RELEASE")
        self.assertNotIn("secret-value", json.dumps(replacement, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
