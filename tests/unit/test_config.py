"""Unit tests for side-effect-free configuration and profile resolution."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.config import (  # noqa: E402
    CONFIG_PATH_ENV,
    MAX_CONFIG_BYTES,
    PROFILE_ENV,
    ConfigurationError,
    ConfigurationSource,
    ConfigurationValueSource,
    ProfileSelectionSource,
    discover_configuration,
    load_profile,
)


class ConfigurationTests(unittest.TestCase):
    """Verify discovery priority, exact profiles, validation, and isolation."""

    @staticmethod
    def _minimal_values(*, suffix: str = "", target: str = "IC_Server") -> dict[str, str]:
        return {
            f"ADS_BRIDGE_SSH_TARGET{suffix}": target,
            f"ADS_BRIDGE_REMOTE_ROOT{suffix}": "/home/userone/.local/share/ads-bridge",
        }

    @staticmethod
    def _write(path: Path, values: dict[str, str]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")

    def test_discovery_priority_is_explicit_environment_worktree_then_user(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home = root / "home"
            project = root / "project"
            nested = project / "nested"
            nested.mkdir(parents=True)
            explicit = root / "explicit.env"
            selected_by_environment = root / "environment.env"
            worktree = project / ".env"
            user = home / ".ads-bridge" / ".env"
            for path in (explicit, selected_by_environment, worktree, user):
                self._write(path, self._minimal_values())

            discovery = discover_configuration(
                explicit,
                environ={CONFIG_PATH_ENV: str(selected_by_environment)},
                cwd=nested,
                home=home,
            )
            self.assertEqual(discovery.path, explicit.resolve())
            self.assertIs(discovery.source, ConfigurationSource.EXPLICIT)

            discovery = discover_configuration(
                environ={CONFIG_PATH_ENV: str(selected_by_environment)},
                cwd=nested,
                home=home,
            )
            self.assertEqual(discovery.path, selected_by_environment.resolve())
            self.assertIs(discovery.source, ConfigurationSource.ENVIRONMENT)

            discovery = discover_configuration(environ={}, cwd=nested, home=home)
            self.assertEqual(discovery.path, worktree.resolve())
            self.assertIs(discovery.source, ConfigurationSource.WORKTREE)

            worktree.unlink()
            discovery = discover_configuration(environ={}, cwd=nested, home=home)
            self.assertEqual(discovery.path, user.resolve())
            self.assertIs(discovery.source, ConfigurationSource.USER)

    def test_worktree_discovery_skips_unrelated_dotenv_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"
            nested = project / "nested"
            nested.mkdir(parents=True)
            (nested / ".env").write_text(
                "# ADS_BRIDGE_SSH_TARGET=commented-out\nOTHER_APPLICATION=value\n",
                encoding="utf-8",
            )
            expected = project / ".env"
            self._write(expected, self._minimal_values())

            discovery = discover_configuration(environ={}, cwd=nested, home=root / "home")

            self.assertEqual(discovery.path, expected.resolve())
            self.assertIs(discovery.source, ConfigurationSource.WORKTREE)

    def test_discovery_without_a_source_is_explicit_none(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            discovery = discover_configuration(environ={}, cwd=root, home=root / "home")

        self.assertIsNone(discovery.path)
        self.assertIs(discovery.source, ConfigurationSource.NONE)

    def test_requested_missing_config_fails_instead_of_falling_back(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fallback = root / ".env"
            self._write(fallback, self._minimal_values())

            for arguments in (
                {"explicit_path": root / "missing.env", "environ": {}},
                {"environ": {CONFIG_PATH_ENV: "missing.env"}},
            ):
                with self.subTest(arguments=arguments), self.assertRaises(ConfigurationError) as caught:
                    discover_configuration(cwd=root, home=root / "home", **arguments)
                self.assertEqual(caught.exception.code, "CONFIG_NOT_FOUND")

    def test_default_profile_parses_typed_values_and_quotes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "bridge.env"
            config.write_text(
                "\n".join(
                    (
                        "export ADS_BRIDGE_SSH_TARGET=IC_Server # SSH alias",
                        "ADS_BRIDGE_REMOTE_USER='userone'",
                        'ADS_BRIDGE_JUMP_HOST="bastion.example.com"',
                        "ADS_BRIDGE_JUMP_USER=jump_user",
                        "ADS_BRIDGE_REMOTE_ROOT=/home/userone/.local/share/ads-bridge",
                        "ADS_BRIDGE_REMOTE_SOCKET=/home/userone/runtime/socket/endpoint.sock",
                        "ADS_BRIDGE_REMOTE_PORT=48765",
                        "ADS_BRIDGE_LOCAL_PORT=48766",
                        "ADS_BRIDGE_REMOTE_TOKEN_FILE=/home/userone/.config/ads-bridge/token",
                        "ADS_INSTALL_ROOT=/opt/eda/agilent/ADS2025",
                        "ADS_TEST_WORKSPACE=/home/userone/Desktop/MyWorkspace_wrk",
                    )
                )
                + "\n",
                encoding="utf-8",
            )

            profile = load_profile(config_path=config, environ={}, cwd=root, home=root / "home")

        self.assertIsNone(profile.name)
        self.assertEqual(profile.ssh_target, "IC_Server")
        self.assertEqual(profile.remote_user, "userone")
        self.assertEqual(profile.jump_host, "bastion.example.com")
        self.assertEqual(profile.jump_user, "jump_user")
        self.assertEqual(profile.remote_root, PurePosixPath("/home/userone/.local/share/ads-bridge"))
        self.assertEqual(profile.remote_socket, PurePosixPath("/home/userone/runtime/socket/endpoint.sock"))
        self.assertEqual(profile.remote_port, 48765)
        self.assertEqual(profile.local_port, 48766)
        self.assertEqual(profile.remote_token_file, PurePosixPath("/home/userone/.config/ads-bridge/token"))
        self.assertEqual(profile.ads_install_root, PurePosixPath("/opt/eda/agilent/ADS2025"))
        self.assertEqual(profile.test_workspace, PurePosixPath("/home/userone/Desktop/MyWorkspace_wrk"))
        self.assertIs(profile.selection_source, ProfileSelectionSource.DEFAULT)
        self.assertEqual(
            set(profile.value_sources),
            {
                "ssh_target",
                "remote_user",
                "jump_host",
                "jump_user",
                "remote_root",
                "remote_socket",
                "remote_port",
                "local_port",
                "remote_token_file",
                "ads_install_root",
                "test_workspace",
            },
        )
        self.assertTrue(
            all(source is ConfigurationValueSource.CONFIG_FILE for source in profile.value_sources.values())
        )

    def test_tracked_migration_example_is_a_valid_default_profile(self) -> None:
        profile = load_profile(
            config_path=PROJECT_ROOT / "config" / "migration-values.example.env",
            environ={},
            cwd=PROJECT_ROOT,
            home=PROJECT_ROOT,
        )

        self.assertEqual(profile.ssh_target, "ads-server-new")
        self.assertEqual(profile.remote_user, "adsuser")
        self.assertEqual(profile.remote_socket, PurePosixPath("/home/adsuser/ads-runtime/socket/endpoint.sock"))
        self.assertIsNone(profile.remote_port)
        self.assertEqual(profile.local_port, 48766)
        self.assertEqual(profile.ads_install_root, PurePosixPath("/opt/Keysight/ADS2025"))

    def test_process_environment_overrides_file_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "bridge.env"
            self._write(
                config,
                {
                    **self._minimal_values(target="from-file"),
                    "ADS_BRIDGE_LOCAL_PORT": "48000",
                },
            )
            environment = {
                "ADS_BRIDGE_SSH_TARGET": "from-environment",
                "ADS_BRIDGE_LOCAL_PORT": "49000",
            }
            original = environment.copy()

            profile = load_profile(config_path=config, environ=environment, cwd=root, home=root / "home")

        self.assertEqual(environment, original)
        self.assertEqual(profile.ssh_target, "from-environment")
        self.assertEqual(profile.local_port, 49000)
        self.assertIs(profile.value_sources["ssh_target"], ConfigurationValueSource.ENVIRONMENT)
        self.assertIs(profile.value_sources["remote_root"], ConfigurationValueSource.CONFIG_FILE)

    def test_loading_profile_has_no_write_network_process_or_thread_side_effect(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "bridge.env"
            self._write(config, self._minimal_values())
            audit_script = r"""
import json
import os
import sys
import threading

events = []
write_flags = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC

def audit(event, arguments):
    if event == "open":
        mode = arguments[1]
        flags = arguments[2]
        mode_writes = isinstance(mode, str) and any(marker in mode for marker in "wax+")
        flag_writes = isinstance(flags, int) and bool(flags & write_flags)
        if mode_writes or flag_writes:
            events.append(event)
    elif event in {
        "socket.bind",
        "socket.connect",
        "socket.getaddrinfo",
        "subprocess.Popen",
        "os.system",
        "os.mkdir",
        "os.remove",
        "os.rename",
        "os.rmdir",
    }:
        events.append(event)

before_environment = dict(os.environ)
before_threads = threading.active_count()
sys.addaudithook(audit)
from ads_bridge.config import load_profile
profile = load_profile(config_path=sys.argv[1], environ={})
print(json.dumps({
    "events": events,
    "environment_unchanged": before_environment == dict(os.environ),
    "before_threads": before_threads,
    "after_threads": threading.active_count(),
    "target": profile.ssh_target,
}, sort_keys=True))
"""
            environment = os.environ.copy()
            environment["PYTHONPATH"] = str(SOURCE_ROOT)
            environment["PYTHONDONTWRITEBYTECODE"] = "1"

            completed = subprocess.run(
                [sys.executable, "-W", "error", "-c", audit_script, str(config)],
                cwd=root,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                timeout=15,
                check=False,
            )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["events"], [])
        self.assertTrue(result["environment_unchanged"])
        self.assertEqual(result["before_threads"], result["after_threads"])
        self.assertEqual(result["target"], "IC_Server")

    def test_profile_selection_priority_is_explicit_environment_file_default(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "bridge.env"
            values = {PROFILE_ENV: "FromFile"}
            for name in ("Explicit", "FromEnvironment", "FromFile"):
                values.update(self._minimal_values(suffix=f"_{name}", target=name))
            self._write(config, values)

            explicit = load_profile(
                "Explicit",
                config_path=config,
                environ={PROFILE_ENV: "FromEnvironment"},
                cwd=root,
                home=root / "home",
            )
            from_environment = load_profile(
                config_path=config,
                environ={PROFILE_ENV: "FromEnvironment"},
                cwd=root,
                home=root / "home",
            )
            from_file = load_profile(config_path=config, environ={}, cwd=root, home=root / "home")

        self.assertEqual(explicit.ssh_target, "Explicit")
        self.assertIs(explicit.selection_source, ProfileSelectionSource.EXPLICIT)
        self.assertEqual(from_environment.ssh_target, "FromEnvironment")
        self.assertIs(from_environment.selection_source, ProfileSelectionSource.ENVIRONMENT)
        self.assertEqual(from_file.ssh_target, "FromFile")
        self.assertIs(from_file.selection_source, ProfileSelectionSource.CONFIG_FILE)

    def test_profiles_are_exact_case_sensitive_and_have_distinct_scope_keys(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "bridge.env"
            self._write(
                config,
                {
                    **self._minimal_values(suffix="_Lab", target="upper-profile"),
                    **self._minimal_values(suffix="_lab", target="lower-profile"),
                },
            )

            upper = load_profile("Lab", config_path=config, environ={}, cwd=root, home=root / "home")
            lower = load_profile("lab", config_path=config, environ={}, cwd=root, home=root / "home")

        self.assertEqual(upper.ssh_target, "upper-profile")
        self.assertEqual(lower.ssh_target, "lower-profile")
        self.assertNotEqual(upper.scope_key, lower.scope_key)
        self.assertNotEqual(upper.scope_key.casefold(), lower.scope_key.casefold())

    def test_named_profile_never_inherits_default_or_other_case(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "bridge.env"
            self._write(
                config,
                {
                    **self._minimal_values(),
                    "ADS_BRIDGE_SSH_TARGET_Lab": "profile-host",
                    **self._minimal_values(suffix="_LAB", target="wrong-case"),
                },
            )

            with self.assertRaises(ConfigurationError) as caught:
                load_profile("Lab", config_path=config, environ={}, cwd=root, home=root / "home")

        self.assertEqual(caught.exception.code, "MISSING_REQUIRED_VALUE")
        self.assertEqual(caught.exception.field, "ADS_BRIDGE_REMOTE_ROOT_Lab")

    def test_environment_only_named_profile_is_supported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            environment = {
                PROFILE_ENV: "IC_Server",
                **self._minimal_values(suffix="_IC_Server"),
            }

            profile = load_profile(environ=environment, cwd=root, home=root / "home")

        self.assertEqual(profile.name, "IC_Server")
        self.assertIs(profile.config.source, ConfigurationSource.NONE)
        self.assertTrue(
            all(source is ConfigurationValueSource.ENVIRONMENT for source in profile.value_sources.values())
        )

    def test_invalid_or_missing_profile_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "bridge.env"
            self._write(config, self._minimal_values())

            for profile_name, expected_code in (("lab-one", "INVALID_PROFILE"), ("Lab", "PROFILE_NOT_FOUND")):
                with self.subTest(profile=profile_name), self.assertRaises(ConfigurationError) as caught:
                    load_profile(profile_name, config_path=config, environ={}, cwd=root, home=root / "home")
                self.assertEqual(caught.exception.code, expected_code)

    def test_invalid_ports_paths_users_and_targets_are_rejected(self) -> None:
        invalid_values = (
            ("ADS_BRIDGE_SSH_TARGET", "-oProxyCommand=bad"),
            ("ADS_BRIDGE_REMOTE_USER", "bad user"),
            ("ADS_BRIDGE_REMOTE_ROOT", "/"),
            ("ADS_BRIDGE_REMOTE_ROOT", "/home/user/../other"),
            ("ADS_BRIDGE_REMOTE_ROOT", "/home//user/runtime"),
            ("ADS_BRIDGE_LOCAL_PORT", "0"),
            ("ADS_BRIDGE_REMOTE_PORT", "65536"),
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for key, value in invalid_values:
                environment = self._minimal_values()
                environment[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ConfigurationError) as caught:
                    load_profile(environ=environment, cwd=root, home=root / "home")
                self.assertEqual(caught.exception.code, "INVALID_VALUE")

    def test_runtime_root_and_test_workspace_must_not_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            environment = {
                **self._minimal_values(),
                "ADS_TEST_WORKSPACE": "/home/userone/.local/share/ads-bridge/test_wrk",
            }

            with self.assertRaises(ConfigurationError) as caught:
                load_profile(environ=environment, cwd=root, home=root / "home")

        self.assertEqual(caught.exception.code, "INVALID_PROFILE_CONFIGURATION")

    def test_unknown_ads_bridge_environment_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            environment = {**self._minimal_values(), "ADS_BRIDGE_SSH_TARET": "typo"}

            with self.assertRaises(ConfigurationError) as caught:
                load_profile(environ=environment, cwd=root, home=root / "home")

        self.assertEqual(caught.exception.code, "UNKNOWN_ENVIRONMENT_KEY")
        self.assertEqual(caught.exception.field, "ADS_BRIDGE_SSH_TARET")

    def test_duplicate_unknown_malformed_oversized_and_non_utf8_config_fail(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cases = (
                ("duplicate", b"ADS_BRIDGE_SSH_TARGET=a\nADS_BRIDGE_SSH_TARGET=b\n", "DUPLICATE_CONFIG_KEY"),
                (
                    "unknown",
                    b"ADS_BRIDGE_SSH_TARGET=a\nADS_BRIDGE_REMOTE_ROOT=/runtime\nADS_BRIDGE_TYPO=x\n",
                    "UNKNOWN_CONFIG_KEY",
                ),
                ("malformed", b"ADS_BRIDGE_SSH_TARGET\n", "CONFIG_SYNTAX_ERROR"),
                ("non_utf8", b"ADS_BRIDGE_SSH_TARGET=\xff\n", "CONFIG_ENCODING_ERROR"),
                ("oversized", b"#" * (MAX_CONFIG_BYTES + 1), "CONFIG_TOO_LARGE"),
            )
            for name, content, expected_code in cases:
                config = root / f"{name}.env"
                config.write_bytes(content)
                with self.subTest(name=name), self.assertRaises(ConfigurationError) as caught:
                    load_profile(config_path=config, environ={}, cwd=root, home=root / "home")
                self.assertEqual(caught.exception.code, expected_code)


if __name__ == "__main__":
    unittest.main()
