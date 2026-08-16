"""Unit tests for fixed, redacted ADS simulator environment extraction."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import cast

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge.simulator_environment as environment_module  # noqa: E402
from ads_bridge.simulator_environment import (  # noqa: E402
    MAX_ENVIRONMENT_OUTPUT_BYTES,
    AdsSimulatorEnvironmentExtractor,
    OwnedEnvironmentDirectory,
    SimulatorEnvironmentError,
    SimulatorEnvironmentErrorCode,
    SimulatorEnvironmentSourceRole,
    SimulatorEnvironmentSources,
    VerifiedEnvironmentDirectory,
    VerifiedEnvironmentFile,
)
from ads_bridge.ssh import SSHCommandResult, SSHTransportError, SSHTransportErrorCode  # noqa: E402


class _FakeRunner:
    def __init__(self, stdout: bytes, *, returncode: int = 0, stderr: bytes = b"") -> None:
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = stderr
        self.calls: list[tuple[tuple[str, ...], bytes | None, float]] = []
        self.failure: SSHTransportError | None = None

    def run(
        self,
        remote_argv: Sequence[str],
        *,
        input_bytes: bytes | None = None,
        timeout_seconds: float,
    ) -> SSHCommandResult:
        self.calls.append((tuple(remote_argv), input_bytes, timeout_seconds))
        if self.failure is not None:
            raise self.failure
        return SSHCommandResult(self.returncode, self.stdout, self.stderr, 0.01)


def _file(
    root: PurePosixPath,
    role: SimulatorEnvironmentSourceRole,
    relative: str,
    digest_character: str,
    *,
    size: int = 100,
) -> VerifiedEnvironmentFile:
    return VerifiedEnvironmentFile(
        role=role,
        canonical_path=root.joinpath(*relative.split("/")),
        sha256=digest_character * 64,
        owner_uid=0,
        owner_gid=0,
        mode=0o644 if role is SimulatorEnvironmentSourceRole.INSTALL_CONFIG else 0o755,
        size=size,
    )


def _sources() -> SimulatorEnvironmentSources:
    root = PurePosixPath("/opt/eda/agilent/ADS2025")
    return SimulatorEnvironmentSources(
        install_root=VerifiedEnvironmentDirectory(root, 0, 0, 0o755),
        simulator_boot_script=_file(
            root,
            SimulatorEnvironmentSourceRole.SIMULATOR_BOOT_SCRIPT,
            "bin/sim-bootscript.sh",
            "a",
        ),
        install_config=_file(
            root,
            SimulatorEnvironmentSourceRole.INSTALL_CONFIG,
            "config/hpads.cfg",
            "b",
        ),
        pcell_broker_env_script=_file(
            root,
            SimulatorEnvironmentSourceRole.PCELL_BROKER_ENV_SCRIPT,
            "bin/broker/pcellBrokerEnvSave.sh",
            "c",
        ),
        architecture_script=_file(
            root,
            SimulatorEnvironmentSourceRole.ARCHITECTURE_SCRIPT,
            "bin/hpeesofarch",
            "d",
        ),
    )


def _owned(name: str, *, uid: int = 1000) -> OwnedEnvironmentDirectory:
    return OwnedEnvironmentDirectory(PurePosixPath(f"/srv/ads-bridge/{name}"), uid, uid)


def _environment_bytes(*, license_value: str | None = None) -> bytes:
    values = {
        "COMPL_DIR": "/opt/eda/agilent/ADS2025",
        "EESOF_ARCH": "linux_x86_64",
        "EMDSARCH": "linux_x86_64",
        "HOME": "/srv/ads-bridge/home",
        "HPEESOF_DIR": "/opt/eda/agilent/ADS2025",
        "LD_LIBRARY_PATH": "/opt/eda/agilent/ADS2025/lib/linux_x86_64",
        "PATH": "/opt/eda/agilent/ADS2025/bin:/usr/bin:/bin",
        "SIMARCH": "linux_x86_64",
    }
    if license_value is not None:
        values["ADS_LICENSE_FILE"] = license_value
    records = b"".join(f"{name}={value}".encode() + b"\x00" for name, value in values.items())
    return b"Using 64-bit data display and simulation settings\n" + environment_module._OUTPUT_MARKER + records


class SimulatorEnvironmentExtractionTests(unittest.TestCase):
    """Verify command isolation, redaction, and stable environment capture."""

    def test_extracts_with_fixed_shell_and_keeps_secret_out_of_command_and_public_result(self) -> None:
        license_value = "27000@private-license-host"
        runner = _FakeRunner(_environment_bytes(license_value=license_value))
        extractor = AdsSimulatorEnvironmentExtractor(runner, timeout_seconds=12)

        result = extractor.extract(
            _sources(),
            home=_owned("home"),
            working_directory=_owned("work"),
            secret_environment={"ADS_LICENSE_FILE": license_value},
        )

        self.assertEqual(len(runner.calls), 1)
        argv, input_bytes, timeout = runner.calls[0]
        self.assertEqual(argv[:2], ("/usr/bin/env", "-i"))
        self.assertIn("/bin/bash", argv)
        self.assertIn("--noprofile", argv)
        self.assertIn("--norc", argv)
        self.assertNotIn(license_value, "\x00".join(argv))
        self.assertEqual(input_bytes, b"1\n" + license_value.encode() + b"\n")
        self.assertEqual(timeout, 12.0)
        execution = result.execution_environment()
        self.assertEqual(execution["ADS_LICENSE_FILE"], license_value)
        execution["ADS_LICENSE_FILE"] = "changed"
        self.assertEqual(result.execution_environment()["ADS_LICENSE_FILE"], license_value)
        public = result.to_dict()
        rendered = repr(result) + repr(public)
        self.assertNotIn(license_value, rendered)
        self.assertTrue(public["secret_present"])
        self.assertFalse(public["workload_executed"])
        self.assertFalse(public["license_checked"])
        self.assertEqual(
            [entry["role"] for entry in cast(list[dict[str, str]], public["source_digests"])],
            [role.value for role in SimulatorEnvironmentSourceRole],
        )

    def test_public_digest_does_not_disclose_or_distinguish_secret_value(self) -> None:
        first_runner = _FakeRunner(_environment_bytes(license_value="server-a"))
        second_runner = _FakeRunner(_environment_bytes(license_value="server-b"))
        first = AdsSimulatorEnvironmentExtractor(first_runner).extract(
            _sources(),
            home=_owned("home"),
            working_directory=_owned("work"),
            secret_environment={"ADS_LICENSE_FILE": "server-a"},
        )
        second = AdsSimulatorEnvironmentExtractor(second_runner).extract(
            _sources(),
            home=_owned("home"),
            working_directory=_owned("work"),
            secret_environment={"ADS_LICENSE_FILE": "server-b"},
        )

        self.assertEqual(first.to_dict()["environment_digest"], second.to_dict()["environment_digest"])

    def test_absent_secret_uses_bounded_stdin_and_must_remain_absent(self) -> None:
        runner = _FakeRunner(_environment_bytes())

        result = AdsSimulatorEnvironmentExtractor(runner).extract(
            _sources(),
            home=_owned("home"),
            working_directory=_owned("work"),
        )

        self.assertEqual(runner.calls[0][1], b"0\n")
        self.assertFalse(result.to_dict()["secret_present"])

    def test_secret_input_is_exact_bounded_and_rejected_before_ssh(self) -> None:
        invalid: tuple[object, ...] = (
            {"LM_LICENSE_FILE": "secret"},
            {"ADS_LICENSE_FILE": ""},
            {"ADS_LICENSE_FILE": "line\nbreak"},
            {"ADS_LICENSE_FILE": "x\x00y"},
            {"ADS_LICENSE_FILE": "x" * 4097},
            {"ADS_LICENSE_FILE": 123},
            ["ADS_LICENSE_FILE"],
        )
        for supplied in invalid:
            with self.subTest(supplied=type(supplied).__name__):
                runner = _FakeRunner(_environment_bytes())
                with self.assertRaises((TypeError, ValueError)):
                    AdsSimulatorEnvironmentExtractor(runner).extract(
                        _sources(),
                        home=_owned("home"),
                        working_directory=_owned("work"),
                        secret_environment=cast(Mapping[str, str], supplied),
                    )
                self.assertEqual(runner.calls, [])

    def test_transport_and_remote_failures_do_not_retain_output_or_secret(self) -> None:
        secret = "private-license-value"
        transport_runner = _FakeRunner(b"")
        transport_runner.failure = SSHTransportError(SSHTransportErrorCode.TIMED_OUT, secret)
        remote_runner = _FakeRunner(b"", returncode=41, stderr=secret.encode())
        vendor_runner = _FakeRunner(b"", returncode=50, stderr=secret.encode())
        cases = (
            (transport_runner, SimulatorEnvironmentErrorCode.TRANSPORT_FAILED),
            (remote_runner, SimulatorEnvironmentErrorCode.REMOTE_VALIDATION_FAILED),
            (vendor_runner, SimulatorEnvironmentErrorCode.VENDOR_BOOT_FAILED),
        )
        for runner, expected in cases:
            with self.subTest(expected=expected.value), self.assertRaises(SimulatorEnvironmentError) as caught:
                AdsSimulatorEnvironmentExtractor(runner).extract(
                    _sources(),
                    home=_owned("home"),
                    working_directory=_owned("work"),
                    secret_environment={"ADS_LICENSE_FILE": secret},
                )
            self.assertIs(caught.exception.code, expected)
            self.assertNotIn(secret, repr(caught.exception))


class SimulatorEnvironmentParserTests(unittest.TestCase):
    """Reject malformed, oversized, forbidden, and incomplete output."""

    def _assert_code(self, output: bytes, expected: SimulatorEnvironmentErrorCode) -> None:
        runner = _FakeRunner(output)
        with self.assertRaises(SimulatorEnvironmentError) as caught:
            AdsSimulatorEnvironmentExtractor(runner).extract(
                _sources(),
                home=_owned("home"),
                working_directory=_owned("work"),
            )
        self.assertIs(caught.exception.code, expected)

    def test_rejects_missing_duplicate_or_unterminated_marker_framing(self) -> None:
        valid = _environment_bytes()
        cases = (
            (b"COMPL_DIR=x\x00", SimulatorEnvironmentErrorCode.OUTPUT_INVALID),
            (valid + environment_module._OUTPUT_MARKER, SimulatorEnvironmentErrorCode.OUTPUT_INVALID),
            (valid[:-1], SimulatorEnvironmentErrorCode.OUTPUT_INVALID),
        )
        for output, expected in cases:
            with self.subTest(size=len(output)):
                self._assert_code(output, expected)

    def test_rejects_forbidden_unexpected_duplicate_invalid_encoding_and_missing_names(self) -> None:
        marker = environment_module._OUTPUT_MARKER
        required = _environment_bytes().split(marker, 1)[1]
        cases = (
            (marker + b"BASH_ENV=bad\x00" + required, SimulatorEnvironmentErrorCode.VARIABLE_FORBIDDEN),
            (marker + b"PYTHONPATH=bad\x00" + required, SimulatorEnvironmentErrorCode.VARIABLE_FORBIDDEN),
            (marker + b"ADS_BRIDGE_TOKEN=bad\x00" + required, SimulatorEnvironmentErrorCode.VARIABLE_FORBIDDEN),
            (marker + b"UNEXPECTED=value\x00" + required, SimulatorEnvironmentErrorCode.VARIABLE_UNEXPECTED),
            (marker + b"PATH=duplicate\x00" + required, SimulatorEnvironmentErrorCode.OUTPUT_INVALID),
            (marker + b"PATH=\xff\x00" + required, SimulatorEnvironmentErrorCode.OUTPUT_INVALID),
            (marker + b"PATH=/bin\x00", SimulatorEnvironmentErrorCode.VARIABLE_MISSING),
        )
        for output, expected in cases:
            with self.subTest(expected=expected.value):
                self._assert_code(output, expected)

    def test_rejects_parser_output_size_bound(self) -> None:
        self._assert_code(
            environment_module._OUTPUT_MARKER + b"x" * MAX_ENVIRONMENT_OUTPUT_BYTES,
            SimulatorEnvironmentErrorCode.OUTPUT_LIMIT_EXCEEDED,
        )

    def test_secret_presence_mismatch_is_rejected_without_value_exposure(self) -> None:
        runner = _FakeRunner(_environment_bytes(license_value="unexpected"))
        with self.assertRaises(SimulatorEnvironmentError) as caught:
            AdsSimulatorEnvironmentExtractor(runner).extract(
                _sources(),
                home=_owned("home"),
                working_directory=_owned("work"),
            )
        self.assertIs(caught.exception.code, SimulatorEnvironmentErrorCode.OUTPUT_INVALID)
        self.assertNotIn("unexpected", str(caught.exception))


class SimulatorEnvironmentModelTests(unittest.TestCase):
    """Validate trust records and caller-owned directory invariants."""

    def test_source_paths_roles_digests_metadata_and_install_permissions_are_fixed(self) -> None:
        root = PurePosixPath("/opt/eda/agilent/ADS2025")
        with self.assertRaises(ValueError):
            VerifiedEnvironmentDirectory(root, 0, 0, 0o777)
            sources = _sources()
            SimulatorEnvironmentSources(
                install_root=VerifiedEnvironmentDirectory(root, 0, 0, 0o777),
                simulator_boot_script=sources.simulator_boot_script,
                install_config=sources.install_config,
                pcell_broker_env_script=sources.pcell_broker_env_script,
                architecture_script=sources.architecture_script,
            )
        with self.assertRaises(ValueError):
            VerifiedEnvironmentFile(
                SimulatorEnvironmentSourceRole.SIMULATOR_BOOT_SCRIPT,
                root / "bin" / "sim-bootscript.sh",
                "not-a-digest",
                0,
                0,
                0o755,
                10,
            )
        with self.assertRaises(ValueError):
            VerifiedEnvironmentFile(
                SimulatorEnvironmentSourceRole.SIMULATOR_BOOT_SCRIPT,
                root / "bin" / "sim-bootscript.sh",
                "a" * 64,
                0,
                0,
                0o755,
                10,
                link_count=2,
            )
        with self.assertRaises(ValueError):
            VerifiedEnvironmentFile(
                SimulatorEnvironmentSourceRole.SIMULATOR_BOOT_SCRIPT,
                root / "bin" / "sim-bootscript.sh",
                "a" * 64,
                0,
                0,
                0o777,
                10,
            )
        sources = _sources()
        with self.assertRaises(ValueError):
            SimulatorEnvironmentSources(
                install_root=sources.install_root,
                simulator_boot_script=_file(
                    root,
                    SimulatorEnvironmentSourceRole.SIMULATOR_BOOT_SCRIPT,
                    "bin/not-the-script.sh",
                    "a",
                ),
                install_config=sources.install_config,
                pcell_broker_env_script=sources.pcell_broker_env_script,
                architecture_script=sources.architecture_script,
            )

    def test_owned_directories_require_pure_posix_absolute_nonroot_mode_0700_and_same_uid(self) -> None:
        invalid_paths = (PurePosixPath("relative"), PurePosixPath("/"), PurePosixPath("/tmp/../tmp/work"))
        for path in invalid_paths:
            with self.subTest(path=str(path)), self.assertRaises(ValueError):
                OwnedEnvironmentDirectory(path, 1000, 1000)
        with self.assertRaises(TypeError):
            OwnedEnvironmentDirectory(cast(PurePosixPath, Path("C:/work")), 1000, 1000)
        with self.assertRaises(ValueError):
            OwnedEnvironmentDirectory(PurePosixPath("/srv/work"), 1000, 1000, 0o755)
        runner = _FakeRunner(_environment_bytes())
        with self.assertRaises(ValueError):
            AdsSimulatorEnvironmentExtractor(runner).extract(
                _sources(),
                home=_owned("home", uid=1000),
                working_directory=_owned("work", uid=1001),
            )
        self.assertEqual(runner.calls, [])
        with self.assertRaises(ValueError):
            AdsSimulatorEnvironmentExtractor(runner).extract(
                _sources(),
                home=_owned("same"),
                working_directory=_owned("same"),
            )
        with self.assertRaises(ValueError):
            AdsSimulatorEnvironmentExtractor(runner).extract(
                _sources(),
                home=OwnedEnvironmentDirectory(PurePosixPath("/srv/ads-bridge/home"), 1000, 1001),
                working_directory=_owned("work"),
            )
        self.assertEqual(runner.calls, [])

    def test_fixed_script_blocks_profiles_user_configs_and_arbitrary_workload_execution(self) -> None:
        script = environment_module._FIXED_EXTRACTION_SCRIPT
        self.assertIn("custom/config/hpads.cfg", script)
        self.assertIn('"$home/hpeesof/config/hpads.cfg"', script)
        self.assertIn('"$working/hpads.cfg"', script)
        self.assertIn("sha256sum", script)
        self.assertNotIn("hpeesofsim", script)
        self.assertNotIn("eval ", script)
        argv = environment_module._extraction_argv(
            _sources(),
            home=_owned("home"),
            working_directory=_owned("work"),
        )
        self.assertEqual(argv[0:2], ("/usr/bin/env", "-i"))


if __name__ == "__main__":
    unittest.main()
