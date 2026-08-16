"""Extract a bounded ADS simulator environment without launching a workload."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Final, Protocol

from ads_bridge.ssh import SSHCommandResult, SSHTransportError

SIMULATOR_ENVIRONMENT_SCHEMA: Final = "ads-bridge-simulator-environment/1"
DEFAULT_ENVIRONMENT_TIMEOUT_SECONDS: Final = 30.0
MAX_ENVIRONMENT_TIMEOUT_SECONDS: Final = 300.0
MAX_ENVIRONMENT_OUTPUT_BYTES: Final = 128 * 1024
MAX_ENVIRONMENT_VARIABLES: Final = 64
MAX_ENVIRONMENT_VALUE_BYTES: Final = 32 * 1024
MAX_LICENSE_VALUE_BYTES: Final = 4096
MAX_VENDOR_FILE_BYTES: Final = 4 * 1024 * 1024

_OUTPUT_MARKER: Final = b"\x00ADS_BRIDGE_SIM_ENV_V1\x00"
_SHA256_PATTERN: Final = re.compile(r"^[0-9a-f]{64}$")
_ENVIRONMENT_NAME_PATTERN: Final = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_SECRET_NAME: Final = "ADS_LICENSE_FILE"
_FORBIDDEN_EXACT_NAMES: Final = frozenset({"BASH_ENV", "ENV"})
_FORBIDDEN_PREFIXES: Final = ("PYTHON", "ADS_BRIDGE_")

# Only these values cross the extraction boundary.  The vendor script may
# export additional implementation details, but the fixed shell never emits
# them and the parser rejects any name outside this tuple.
_CAPTURED_ENVIRONMENT_NAMES: Final = (
    "ADS_LICENSE_FILE",
    "ARCH",
    "CEDA_64BIT_ON",
    "COMPL_DIR",
    "EESOF_ARCH",
    "EESOF_EMDS_DIR",
    "EESOF_REMOTE_DISPLAY",
    "EMDSARCH",
    "EMDS_64BIT_ON",
    "HOME",
    "HPEESOF_DIR",
    "HPEESOF_SICL_LIB_DIR",
    "ICU_DATA",
    "LD_LIBRARY_PATH",
    "MACH_UNAME",
    "MOM_SIMFWHOST",
    "PATH",
    "PCELLBROKER_ENV",
    "PCELLBROKER_ENV_LD_LIBRARY_PATH",
    "PCELLBROKER_ENV_OA_PLUGIN_PATH",
    "PCELLBROKER_ENV_PATH",
    "PCELLBROKER_ENV_PYTHONHOME",
    "PCELLBROKER_ENV_PYTHONPATH",
    "PCELLBROKER_ENV_TCLLIBPATH",
    "PCELLBROKER_ENV_TCL_LIBRARY",
    "PCELLBROKER_HOME",
    "SIMARCH",
    "TIBURON_HOME",
    "XPPATH",
)
_CAPTURED_ENVIRONMENT_NAME_SET: Final = frozenset(_CAPTURED_ENVIRONMENT_NAMES)
_REQUIRED_ENVIRONMENT_NAMES: Final = frozenset(
    {
        "COMPL_DIR",
        "EESOF_ARCH",
        "EMDSARCH",
        "HOME",
        "HPEESOF_DIR",
        "LD_LIBRARY_PATH",
        "PATH",
        "SIMARCH",
    }
)


class SimulatorEnvironmentSourceRole(StrEnum):
    """Fixed ADS 2025 files trusted by the environment extraction boundary."""

    SIMULATOR_BOOT_SCRIPT = "simulator_boot_script"
    INSTALL_CONFIG = "install_config"
    PCELL_BROKER_ENV_SCRIPT = "pcell_broker_env_script"
    ARCHITECTURE_SCRIPT = "architecture_script"


_EXPECTED_SOURCE_PATHS: Final = {
    SimulatorEnvironmentSourceRole.SIMULATOR_BOOT_SCRIPT: "bin/sim-bootscript.sh",
    SimulatorEnvironmentSourceRole.INSTALL_CONFIG: "config/hpads.cfg",
    SimulatorEnvironmentSourceRole.PCELL_BROKER_ENV_SCRIPT: "bin/broker/pcellBrokerEnvSave.sh",
    SimulatorEnvironmentSourceRole.ARCHITECTURE_SCRIPT: "bin/hpeesofarch",
}


class SimulatorEnvironmentErrorCode(StrEnum):
    """Stable failure codes that never contain captured environment values."""

    INVALID_INPUT = "invalid_input"
    TRANSPORT_FAILED = "transport_failed"
    REMOTE_VALIDATION_FAILED = "remote_validation_failed"
    VENDOR_BOOT_FAILED = "vendor_boot_failed"
    OUTPUT_INVALID = "output_invalid"
    OUTPUT_LIMIT_EXCEEDED = "output_limit_exceeded"
    VARIABLE_FORBIDDEN = "variable_forbidden"
    VARIABLE_UNEXPECTED = "variable_unexpected"
    VARIABLE_MISSING = "variable_missing"


class SimulatorEnvironmentError(RuntimeError):
    """A value-free environment extraction failure with a stable code."""

    def __init__(self, code: SimulatorEnvironmentErrorCode, safe_message: str) -> None:
        """Store one bounded diagnostic without retaining raw process output."""

        if not isinstance(code, SimulatorEnvironmentErrorCode):
            raise TypeError("environment error code must be a SimulatorEnvironmentErrorCode")
        if not isinstance(safe_message, str) or not 1 <= len(safe_message) <= 256:
            raise ValueError("environment error message must be a bounded string")
        super().__init__(safe_message)
        self.code = code
        self.safe_message = safe_message


@dataclass(frozen=True)
class VerifiedEnvironmentDirectory:
    """Expected identity for a canonical remote directory."""

    canonical_path: PurePosixPath
    owner_uid: int
    owner_gid: int
    mode: int

    def __post_init__(self) -> None:
        """Reject ambiguous paths and invalid POSIX metadata before SSH."""

        object.__setattr__(self, "canonical_path", _validate_remote_path(self.canonical_path))
        _validate_uid_gid(self.owner_uid, field="owner_uid")
        _validate_uid_gid(self.owner_gid, field="owner_gid")
        _validate_mode(self.mode)


@dataclass(frozen=True)
class OwnedEnvironmentDirectory:
    """An empty, owner-only remote directory dedicated to one extraction."""

    canonical_path: PurePosixPath
    owner_uid: int
    owner_gid: int
    mode: int = 0o700

    def __post_init__(self) -> None:
        """Require a canonical non-root path and exact mode 0700."""

        object.__setattr__(self, "canonical_path", _validate_remote_path(self.canonical_path))
        _validate_uid_gid(self.owner_uid, field="owner_uid")
        _validate_uid_gid(self.owner_gid, field="owner_gid")
        if self.mode != 0o700:
            raise ValueError("environment directories must have mode 0700")


@dataclass(frozen=True)
class VerifiedEnvironmentFile:
    """Expected identity and digest for one fixed ADS vendor file."""

    role: SimulatorEnvironmentSourceRole
    canonical_path: PurePosixPath
    sha256: str
    owner_uid: int
    owner_gid: int
    mode: int
    size: int
    link_count: int = 1

    def __post_init__(self) -> None:
        """Validate a bounded trust record without reading the remote file."""

        if not isinstance(self.role, SimulatorEnvironmentSourceRole):
            raise TypeError("environment source role must be a SimulatorEnvironmentSourceRole")
        object.__setattr__(self, "canonical_path", _validate_remote_path(self.canonical_path))
        if not isinstance(self.sha256, str) or _SHA256_PATTERN.fullmatch(self.sha256) is None:
            raise ValueError("environment source sha256 must be lowercase hexadecimal")
        _validate_uid_gid(self.owner_uid, field="owner_uid")
        _validate_uid_gid(self.owner_gid, field="owner_gid")
        _validate_mode(self.mode)
        if type(self.size) is not int or not 0 <= self.size <= MAX_VENDOR_FILE_BYTES:
            raise ValueError("environment source size is outside the supported bound")
        if self.link_count != 1:
            raise ValueError("environment source must have exactly one hard link")
        if self.mode & 0o022:
            raise ValueError("environment source must not be group- or other-writable")


@dataclass(frozen=True)
class SimulatorEnvironmentSources:
    """Complete fixed source set for the supported ADS 2025 boot script."""

    install_root: VerifiedEnvironmentDirectory
    simulator_boot_script: VerifiedEnvironmentFile
    install_config: VerifiedEnvironmentFile
    pcell_broker_env_script: VerifiedEnvironmentFile
    architecture_script: VerifiedEnvironmentFile

    def __post_init__(self) -> None:
        """Bind every role to its exact path below one non-writable root."""

        if not isinstance(self.install_root, VerifiedEnvironmentDirectory):
            raise TypeError("install_root must be a VerifiedEnvironmentDirectory")
        if self.install_root.mode & 0o022:
            raise ValueError("ADS install root must not be group- or other-writable")
        files = self.files
        if tuple(source.role for source in files) != tuple(SimulatorEnvironmentSourceRole):
            raise ValueError("environment source roles are incomplete or out of order")
        for source in files:
            expected_path = self.install_root.canonical_path.joinpath(*_EXPECTED_SOURCE_PATHS[source.role].split("/"))
            if source.canonical_path != expected_path:
                raise ValueError("environment source path does not match its fixed ADS 2025 role")

    @property
    def files(self) -> tuple[VerifiedEnvironmentFile, ...]:
        """Return sources in stable verification order."""

        return (
            self.simulator_boot_script,
            self.install_config,
            self.pcell_broker_env_script,
            self.architecture_script,
        )


@dataclass(frozen=True)
class SimulatorEnvironmentSourceDigest:
    """Public value-free provenance for one verified vendor source."""

    role: SimulatorEnvironmentSourceRole
    sha256: str

    def to_dict(self) -> dict[str, str]:
        """Return one stable JSON-safe source digest."""

        return {"role": self.role.value, "sha256": self.sha256}


class AdsSimulatorEnvironment:
    """Captured values plus a redacted, stable public representation."""

    __slots__ = ("_environment", "_environment_digest", "_secret_present", "_source_digests")

    def __init__(
        self,
        environment: Mapping[str, str],
        *,
        source_digests: Sequence[SimulatorEnvironmentSourceDigest],
    ) -> None:
        """Freeze validated values while keeping their representation private."""

        copied = _validated_environment_mapping(environment)
        digests = tuple(source_digests)
        if not digests or not all(isinstance(source, SimulatorEnvironmentSourceDigest) for source in digests):
            raise TypeError("source_digests must contain SimulatorEnvironmentSourceDigest values")
        if tuple(source.role for source in digests) != tuple(SimulatorEnvironmentSourceRole):
            raise ValueError("source_digests must contain every source role in stable order")
        self._environment = MappingProxyType(copied)
        self._source_digests = digests
        self._secret_present = _SECRET_NAME in copied
        self._environment_digest = _environment_digest(copied)

    @property
    def names(self) -> tuple[str, ...]:
        """Return captured variable names without their values."""

        return tuple(sorted(self._environment))

    def execution_environment(self) -> dict[str, str]:
        """Return a copy for a later fixed ``env -i`` workload boundary."""

        return dict(self._environment)

    def to_dict(self) -> dict[str, object]:
        """Return provenance without paths, environment values, or secret digests."""

        return {
            "schema": SIMULATOR_ENVIRONMENT_SCHEMA,
            "names": list(self.names),
            "source_digests": [source.to_dict() for source in self._source_digests],
            "environment_digest": self._environment_digest,
            "secret_present": self._secret_present,
            "environment_loaded": True,
            "workload_executed": False,
            "license_checked": False,
        }

    def __repr__(self) -> str:
        """Render only the same redacted summary exposed by ``to_dict``."""

        return (
            f"AdsSimulatorEnvironment(names={self.names!r}, "
            f"environment_digest={self._environment_digest!r}, "
            f"secret_present={self._secret_present!r})"
        )


class EnvironmentCommandRunner(Protocol):
    """Structural subset of ``SSHRunner`` used by the extractor."""

    def run(
        self,
        remote_argv: Sequence[str],
        *,
        input_bytes: bytes | None = None,
        timeout_seconds: float,
    ) -> SSHCommandResult:
        """Run one bounded remote argv without a TTY."""


_CAPTURE_NAMES_SHELL: Final = " ".join(_CAPTURED_ENVIRONMENT_NAMES)
_FIXED_EXTRACTION_SCRIPT: Final = f"""\
set -efu
set -o pipefail
umask 077

fail() {{ exit "$1"; }}
verify_directory() {{
    path=$1 expected_uid=$2 expected_gid=$3 expected_mode=$4 require_empty=$5
    [ "${{path#/}}" != "$path" ] || fail 40
    [ "$path" != / ] || fail 40
    [ ! -L "$path" ] && [ -d "$path" ] || fail 40
    [ "$(/usr/bin/readlink -f -- "$path")" = "$path" ] || fail 40
    identity=$(/usr/bin/stat -c '%u:%g:%a' -- "$path") || fail 40
    [ "$identity" = "$expected_uid:$expected_gid:$expected_mode" ] || fail 40
    if [ "$require_empty" = 1 ]; then
        [ -z "$(/usr/bin/find "$path" -mindepth 1 -maxdepth 1 -print -quit)" ] || fail 40
    fi
}}
verify_file() {{
    path=$1 expected_uid=$2 expected_gid=$3 expected_mode=$4 expected_size=$5 expected_links=$6 expected_sha=$7
    [ ! -L "$path" ] && [ -f "$path" ] || fail 41
    [ "$(/usr/bin/readlink -f -- "$path")" = "$path" ] || fail 41
    identity=$(/usr/bin/stat -c '%u:%g:%a:%s:%h' -- "$path") || fail 41
    [ "$identity" = "$expected_uid:$expected_gid:$expected_mode:$expected_size:$expected_links" ] || fail 41
    digest=$(/usr/bin/sha256sum -- "$path") || fail 41
    digest=${{digest%% *}}
    [ "$digest" = "$expected_sha" ] || fail 41
}}

expected_uid=$1
home=$2
working=$3
root=$4
root_uid=$5
root_gid=$6
root_mode=$7
shift 7

verify_directory "$home" "$expected_uid" "$expected_uid" 700 1
verify_directory "$working" "$expected_uid" "$expected_uid" 700 1
verify_directory "$root" "$root_uid" "$root_gid" "$root_mode" 0

index=0
while [ "$index" -lt 4 ]; do
    verify_file "$1" "$2" "$3" "$4" "$5" "$6" "$7"
    shift 7
    index=$((index + 1))
done

[ ! -e "$root/custom/config/hpads.cfg" ] || fail 42
[ ! -e "$home/hpeesof/config/hpads.cfg" ] || fail 42
[ ! -e "$working/hpads.cfg" ] || fail 42

IFS= read -r secret_flag || fail 43
case "$secret_flag" in
    0) unset ADS_LICENSE_FILE ;;
    1)
        IFS= read -r ADS_LICENSE_FILE || fail 43
        [ -n "$ADS_LICENSE_FILE" ] || fail 43
        export ADS_LICENSE_FILE
        ;;
    *) fail 43 ;;
esac
if IFS= read -r unexpected_input; then fail 43; fi

export HOME="$home"
export HPEESOF_DIR="$root"
export PATH="/usr/bin:/bin:$root/bin"
export LC_ALL=C
export LANG=C
cd -- "$working" || fail 44

if (
    . "$root/bin/sim-bootscript.sh"
    printf '\\000ADS_BRIDGE_SIM_ENV_V1\\000'
    capture_names=( {_CAPTURE_NAMES_SHELL} )
    for name in "${{capture_names[@]}}"; do
        if [[ -v $name ]]; then printf '%s=%s\\000' "$name" "${{!name}}"; fi
    done
); then
    exit 0
fi
exit 50
"""


class AdsSimulatorEnvironmentExtractor:
    """Load only a fixed, verified ADS boot environment over bounded SSH."""

    def __init__(
        self,
        runner: EnvironmentCommandRunner,
        *,
        timeout_seconds: float = DEFAULT_ENVIRONMENT_TIMEOUT_SECONDS,
    ) -> None:
        """Bind a structural SSH runner and a bounded extraction timeout."""

        if not hasattr(runner, "run"):
            raise TypeError("environment runner must provide run()")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or not 0 < timeout_seconds <= MAX_ENVIRONMENT_TIMEOUT_SECONDS
        ):
            raise ValueError("environment timeout is outside the supported bound")
        self._runner = runner
        self._timeout_seconds = float(timeout_seconds)

    def extract(
        self,
        sources: SimulatorEnvironmentSources,
        *,
        home: OwnedEnvironmentDirectory,
        working_directory: OwnedEnvironmentDirectory,
        secret_environment: Mapping[str, str] | None = None,
    ) -> AdsSimulatorEnvironment:
        """Extract allowlisted values without launching ADS or a simulator."""

        if not isinstance(sources, SimulatorEnvironmentSources):
            raise TypeError("sources must be SimulatorEnvironmentSources")
        if not isinstance(home, OwnedEnvironmentDirectory) or not isinstance(
            working_directory, OwnedEnvironmentDirectory
        ):
            raise TypeError("home and working_directory must be OwnedEnvironmentDirectory values")
        if home.owner_uid != working_directory.owner_uid:
            raise ValueError("environment home and working directory must have the same owner")
        if home.owner_gid != home.owner_uid or working_directory.owner_gid != working_directory.owner_uid:
            raise ValueError("environment directories must use the owner identity for uid and gid")
        if home.canonical_path == working_directory.canonical_path:
            raise ValueError("environment home and working directory must be distinct")
        secret_input = _secret_input(secret_environment)
        remote_argv = _extraction_argv(sources, home=home, working_directory=working_directory)
        try:
            result = self._runner.run(
                remote_argv,
                input_bytes=secret_input,
                timeout_seconds=self._timeout_seconds,
            )
        except SSHTransportError:
            raise SimulatorEnvironmentError(
                SimulatorEnvironmentErrorCode.TRANSPORT_FAILED,
                "The bounded SSH environment extraction did not return a result.",
            ) from None
        if not result.succeeded:
            if result.returncode == 50:
                code = SimulatorEnvironmentErrorCode.VENDOR_BOOT_FAILED
                message = "The verified ADS vendor boot script did not complete."
            else:
                code = SimulatorEnvironmentErrorCode.REMOTE_VALIDATION_FAILED
                message = "The remote environment boundary rejected its fixed inputs."
            raise SimulatorEnvironmentError(code, message)
        environment = _parse_environment_output(result.stdout)
        expected_secret = secret_environment is not None and _SECRET_NAME in secret_environment
        if (_SECRET_NAME in environment) != expected_secret:
            raise SimulatorEnvironmentError(
                SimulatorEnvironmentErrorCode.OUTPUT_INVALID,
                "The captured secret-presence marker did not match the request.",
            )
        source_digests = tuple(SimulatorEnvironmentSourceDigest(source.role, source.sha256) for source in sources.files)
        return AdsSimulatorEnvironment(environment, source_digests=source_digests)


def _extraction_argv(
    sources: SimulatorEnvironmentSources,
    *,
    home: OwnedEnvironmentDirectory,
    working_directory: OwnedEnvironmentDirectory,
) -> tuple[str, ...]:
    root = sources.install_root
    argv = [
        "/usr/bin/env",
        "-i",
        f"HOME={home.canonical_path}",
        f"PATH=/usr/bin:/bin:{root.canonical_path}/bin",
        f"HPEESOF_DIR={root.canonical_path}",
        "LC_ALL=C",
        "LANG=C",
        "/bin/bash",
        "--noprofile",
        "--norc",
        "-c",
        _FIXED_EXTRACTION_SCRIPT,
        "ads-bridge-simulator-environment",
        str(home.owner_uid),
        str(home.canonical_path),
        str(working_directory.canonical_path),
        str(root.canonical_path),
        str(root.owner_uid),
        str(root.owner_gid),
        format(root.mode, "o"),
    ]
    for source in sources.files:
        argv.extend(
            (
                str(source.canonical_path),
                str(source.owner_uid),
                str(source.owner_gid),
                format(source.mode, "o"),
                str(source.size),
                str(source.link_count),
                source.sha256,
            )
        )
    return tuple(argv)


def _secret_input(secret_environment: Mapping[str, str] | None) -> bytes:
    if secret_environment is None:
        return b"0\n"
    if not isinstance(secret_environment, Mapping):
        raise TypeError("secret_environment must be a mapping or None")
    copied = dict(secret_environment)
    if set(copied) - {_SECRET_NAME}:
        raise ValueError("only ADS_LICENSE_FILE is accepted as a secret environment input")
    if _SECRET_NAME not in copied:
        return b"0\n"
    value = copied[_SECRET_NAME]
    if not isinstance(value, str):
        raise TypeError("ADS_LICENSE_FILE must be a string")
    if not value or "\x00" in value or "\r" in value or "\n" in value:
        raise ValueError("ADS_LICENSE_FILE must be a non-empty single-line value")
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("ADS_LICENSE_FILE must be valid UTF-8") from None
    if len(encoded) > MAX_LICENSE_VALUE_BYTES:
        raise ValueError("ADS_LICENSE_FILE exceeds the supported byte bound")
    return b"1\n" + encoded + b"\n"


def _parse_environment_output(stdout: bytes) -> dict[str, str]:
    if not isinstance(stdout, bytes):
        raise TypeError("environment stdout must be bytes")
    if len(stdout) > MAX_ENVIRONMENT_OUTPUT_BYTES:
        raise SimulatorEnvironmentError(
            SimulatorEnvironmentErrorCode.OUTPUT_LIMIT_EXCEEDED,
            "The captured environment exceeded its parser bound.",
        )
    if stdout.count(_OUTPUT_MARKER) != 1:
        raise SimulatorEnvironmentError(
            SimulatorEnvironmentErrorCode.OUTPUT_INVALID,
            "The captured environment marker was missing or duplicated.",
        )
    _prefix, encoded_environment = stdout.split(_OUTPUT_MARKER, 1)
    if not encoded_environment or not encoded_environment.endswith(b"\x00"):
        raise SimulatorEnvironmentError(
            SimulatorEnvironmentErrorCode.OUTPUT_INVALID,
            "The captured environment framing was invalid.",
        )
    records = encoded_environment[:-1].split(b"\x00")
    if not 1 <= len(records) <= MAX_ENVIRONMENT_VARIABLES:
        raise SimulatorEnvironmentError(
            SimulatorEnvironmentErrorCode.OUTPUT_LIMIT_EXCEEDED,
            "The captured environment variable count exceeded its bound.",
        )
    environment: dict[str, str] = {}
    for record in records:
        if not record or b"=" not in record or len(record) > MAX_ENVIRONMENT_VALUE_BYTES:
            raise SimulatorEnvironmentError(
                SimulatorEnvironmentErrorCode.OUTPUT_INVALID,
                "A captured environment record was malformed.",
            )
        name_bytes, value_bytes = record.split(b"=", 1)
        try:
            name = name_bytes.decode("ascii")
            value = value_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise SimulatorEnvironmentError(
                SimulatorEnvironmentErrorCode.OUTPUT_INVALID,
                "A captured environment record had invalid encoding.",
            ) from None
        if _is_forbidden_environment_name(name):
            raise SimulatorEnvironmentError(
                SimulatorEnvironmentErrorCode.VARIABLE_FORBIDDEN,
                "The captured environment contained a forbidden variable name.",
            )
        if _ENVIRONMENT_NAME_PATTERN.fullmatch(name) is None or name not in _CAPTURED_ENVIRONMENT_NAME_SET:
            raise SimulatorEnvironmentError(
                SimulatorEnvironmentErrorCode.VARIABLE_UNEXPECTED,
                "The captured environment contained an unexpected variable name.",
            )
        if name in environment:
            raise SimulatorEnvironmentError(
                SimulatorEnvironmentErrorCode.OUTPUT_INVALID,
                "The captured environment contained a duplicate variable name.",
            )
        environment[name] = value
    missing = _REQUIRED_ENVIRONMENT_NAMES - environment.keys()
    if missing:
        raise SimulatorEnvironmentError(
            SimulatorEnvironmentErrorCode.VARIABLE_MISSING,
            "The captured environment omitted a required variable.",
        )
    return environment


def _environment_digest(environment: Mapping[str, str]) -> str:
    public_values = {
        name: "<secret-present>" if name == _SECRET_NAME else value for name, value in sorted(environment.items())
    }
    canonical = json.dumps(public_values, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _validated_environment_mapping(environment: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(environment, Mapping):
        raise TypeError("environment must be a mapping")
    copied = dict(environment)
    if not 1 <= len(copied) <= MAX_ENVIRONMENT_VARIABLES:
        raise ValueError("environment variable count is outside the supported bound")
    if not _REQUIRED_ENVIRONMENT_NAMES.issubset(copied):
        raise ValueError("environment omits a required variable")
    for name, value in copied.items():
        if not isinstance(name, str) or not isinstance(value, str):
            raise TypeError("environment names and values must be strings")
        if _is_forbidden_environment_name(name):
            raise ValueError("environment contains a forbidden variable name")
        if _ENVIRONMENT_NAME_PATTERN.fullmatch(name) is None or name not in _CAPTURED_ENVIRONMENT_NAME_SET:
            raise ValueError("environment contains an unexpected variable name")
        try:
            encoded = value.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("environment values must be valid UTF-8") from None
        if b"\x00" in encoded or len(encoded) > MAX_ENVIRONMENT_VALUE_BYTES:
            raise ValueError("environment value is outside the supported bound")
    return copied


def _is_forbidden_environment_name(name: str) -> bool:
    return name in _FORBIDDEN_EXACT_NAMES or name.startswith(_FORBIDDEN_PREFIXES) or name.startswith("BASH_FUNC_")


def _validate_remote_path(value: PurePosixPath) -> PurePosixPath:
    if not isinstance(value, PurePosixPath):
        raise TypeError("remote paths must be PurePosixPath values")
    text = value.as_posix()
    if (
        not value.is_absolute()
        or text == "/"
        or len(text.encode("utf-8")) > 1024
        or any(part in {"", ".", ".."} for part in value.parts[1:])
        or any(ord(character) < 32 or ord(character) == 127 for character in text)
    ):
        raise ValueError("remote path must be canonical, absolute, bounded, and non-root")
    return value


def _validate_uid_gid(value: int, *, field: str) -> None:
    if type(value) is not int or not 0 <= value <= 2**32 - 1:
        raise ValueError(f"{field} is outside the supported POSIX identifier range")


def _validate_mode(value: int) -> None:
    if type(value) is not int or not 0 <= value <= 0o7777:
        raise ValueError("mode is outside the supported POSIX permission range")
