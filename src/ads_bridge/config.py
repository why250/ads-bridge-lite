"""Side-effect-free discovery and resolution of remote connection profiles."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Final, TypeAlias, TypeVar

CONFIG_FILENAME: Final = ".env"
CONFIG_PATH_ENV: Final = "ADS_BRIDGE_CONFIG"
PROFILE_ENV: Final = "ADS_BRIDGE_PROFILE"
MAX_CONFIG_BYTES: Final = 64 * 1024
MAX_CONFIG_VALUE_LENGTH: Final = 4096

_USER_CONFIG_DIRECTORY: Final = ".ads-bridge"
_PROFILE_PATTERN: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9_]{0,63}")
_ENVIRONMENT_KEY_PATTERN: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_SSH_TARGET_PATTERN: Final = re.compile(r"[^\s\x00-\x1f\x7f]{1,255}")
_REMOTE_USER_PATTERN: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}\$?")
_PORT_PATTERN: Final = re.compile(r"[0-9]{1,5}")
_DISCOVERY_PATTERN: Final = re.compile(
    rb"(?m)^[ \t]*(?:export[ \t]+)?(?:ADS_BRIDGE_SSH_TARGET|ADS_BRIDGE_REMOTE_ROOT)"
    rb"(?:_[A-Za-z0-9_]+)?[ \t]*="
)


class ConfigurationError(ValueError):
    """A configuration source or value failed strict validation."""

    def __init__(self, code: str, message: str, *, field: str | None = None) -> None:
        """Initialize an error without retaining a rejected configuration value."""

        safe_message = message[:512]
        super().__init__(safe_message)
        self.code = code
        self.field = field
        self.safe_message = safe_message


class ConfigurationSource(StrEnum):
    """Source selected by configuration-file discovery."""

    EXPLICIT = "explicit"
    ENVIRONMENT = "environment"
    WORKTREE = "worktree"
    USER = "user"
    NONE = "none"


class ProfileSelectionSource(StrEnum):
    """Source that selected the case-sensitive profile name."""

    EXPLICIT = "explicit"
    ENVIRONMENT = "environment"
    CONFIG_FILE = "config_file"
    DEFAULT = "default"


class ConfigurationValueSource(StrEnum):
    """Source of one resolved profile field."""

    ENVIRONMENT = "environment"
    CONFIG_FILE = "config_file"


@dataclass(frozen=True)
class ConfigurationDiscovery:
    """Result of deterministic configuration-file discovery."""

    path: Path | None
    source: ConfigurationSource

    def __post_init__(self) -> None:
        """Enforce a coherent path/source pair."""

        if not isinstance(self.source, ConfigurationSource):
            raise TypeError("configuration source must be a ConfigurationSource")
        if (self.path is None) is not (self.source is ConfigurationSource.NONE):
            raise ValueError("only the none configuration source may omit a path")


@dataclass(frozen=True)
class _FieldSpec:
    attribute: str
    environment_key: str
    required: bool = False


_FIELD_SPECS: Final = (
    _FieldSpec("ssh_target", "ADS_BRIDGE_SSH_TARGET", required=True),
    _FieldSpec("remote_user", "ADS_BRIDGE_REMOTE_USER"),
    _FieldSpec("jump_host", "ADS_BRIDGE_JUMP_HOST"),
    _FieldSpec("jump_user", "ADS_BRIDGE_JUMP_USER"),
    _FieldSpec("remote_root", "ADS_BRIDGE_REMOTE_ROOT", required=True),
    _FieldSpec("remote_socket", "ADS_BRIDGE_REMOTE_SOCKET"),
    _FieldSpec("remote_port", "ADS_BRIDGE_REMOTE_PORT"),
    _FieldSpec("local_port", "ADS_BRIDGE_LOCAL_PORT"),
    _FieldSpec("remote_token_file", "ADS_BRIDGE_REMOTE_TOKEN_FILE"),
    _FieldSpec("ads_install_root", "ADS_INSTALL_ROOT"),
    _FieldSpec("test_workspace", "ADS_TEST_WORKSPACE"),
)
_FIELD_BY_ATTRIBUTE: Final = {spec.attribute: spec for spec in _FIELD_SPECS}
_PROFILE_FIELD_NAMES: Final = frozenset(_FIELD_BY_ATTRIBUTE)
_Decoded = TypeVar("_Decoded")


@dataclass(frozen=True)
class BridgeProfile:
    """Validated remote connection profile plus non-secret resolution metadata."""

    name: str | None
    ssh_target: str
    remote_root: PurePosixPath
    config: ConfigurationDiscovery
    selection_source: ProfileSelectionSource
    value_sources: Mapping[str, ConfigurationValueSource]
    remote_user: str | None = None
    jump_host: str | None = None
    jump_user: str | None = None
    remote_socket: PurePosixPath | None = None
    remote_port: int | None = None
    local_port: int | None = None
    remote_token_file: PurePosixPath | None = None
    ads_install_root: PurePosixPath | None = None
    test_workspace: PurePosixPath | None = None

    def __post_init__(self) -> None:
        """Defensively freeze metadata and enforce cross-field isolation."""

        _validate_profile_name(self.name)
        _validate_ssh_target(self.ssh_target, field="ssh_target")
        if not isinstance(self.remote_root, PurePosixPath):
            raise TypeError("profile remote_root must be a PurePosixPath")
        _validate_remote_path(str(self.remote_root), field="remote_root", forbid_root=True)
        if not isinstance(self.config, ConfigurationDiscovery):
            raise TypeError("profile config must be a ConfigurationDiscovery")
        if not isinstance(self.selection_source, ProfileSelectionSource):
            raise TypeError("profile selection_source must be a ProfileSelectionSource")
        if self.remote_user is not None:
            _validate_remote_user(self.remote_user, field="remote_user")
        if self.jump_host is not None:
            _validate_ssh_target(self.jump_host, field="jump_host")
        if self.jump_user is not None:
            _validate_remote_user(self.jump_user, field="jump_user")
        for field, path in (
            ("remote_socket", self.remote_socket),
            ("remote_token_file", self.remote_token_file),
            ("ads_install_root", self.ads_install_root),
            ("test_workspace", self.test_workspace),
        ):
            if path is not None:
                if not isinstance(path, PurePosixPath):
                    raise TypeError(f"profile {field} must be a PurePosixPath")
                _validate_remote_path(str(path), field=field)
        for field, port in (("remote_port", self.remote_port), ("local_port", self.local_port)):
            if port is not None and (type(port) is not int or not 1 <= port <= 65535):
                raise ValueError(f"{field} must be an integer in 1..65535")
        if self.test_workspace is not None:
            protected_paths = (self.remote_root, self.remote_socket, self.remote_token_file)
            if any(path is not None and _paths_overlap(path, self.test_workspace) for path in protected_paths):
                raise ValueError("runtime paths and test_workspace must not overlap")
        if self.ads_install_root is not None and _paths_overlap(self.remote_root, self.ads_install_root):
            raise ValueError("remote_root and ads_install_root must not overlap")

        sources = dict(self.value_sources)
        if not set(sources).issubset(_PROFILE_FIELD_NAMES):
            raise ValueError("profile value_sources contains an unknown field")
        if any(not isinstance(source, ConfigurationValueSource) for source in sources.values()):
            raise TypeError("profile value source must be a ConfigurationValueSource")
        object.__setattr__(self, "value_sources", MappingProxyType(sources))

    @property
    def scope_key(self) -> str:
        """Return a filename-safe key that remains distinct on case-insensitive filesystems."""

        raw_name = "default" if self.name is None else self.name
        digest = hashlib.sha256(b"ads-bridge-profile\0" + raw_name.encode("ascii")).hexdigest()[:12]
        return f"{raw_name.lower()[:32]}-{digest}"


_LocalPath: TypeAlias = str | os.PathLike[str]


def discover_configuration(
    explicit_path: _LocalPath | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    cwd: _LocalPath | None = None,
    home: _LocalPath | None = None,
) -> ConfigurationDiscovery:
    """Discover one config without loading or mutating the process environment.

    Precedence is an explicit path, ``ADS_BRIDGE_CONFIG``, the nearest relevant
    ``.env`` while walking upward from ``cwd``, then ``~/.ads-bridge/.env``.
    """

    environment = _copy_environment(environ)
    base_cwd = _absolute_local_path(Path.cwd() if cwd is None else cwd, base=Path.cwd(), home=home)
    home_path = _absolute_local_path(Path.home() if home is None else home, base=base_cwd, home=home)

    if explicit_path is not None:
        path = _absolute_local_path(explicit_path, base=base_cwd, home=home_path)
        _require_configuration_file(path)
        return ConfigurationDiscovery(path=path, source=ConfigurationSource.EXPLICIT)

    if CONFIG_PATH_ENV in environment:
        raw_path = environment[CONFIG_PATH_ENV]
        if not raw_path or raw_path != raw_path.strip():
            raise ConfigurationError(
                "INVALID_CONFIG_PATH",
                f"{CONFIG_PATH_ENV} must name a non-empty path without surrounding whitespace.",
                field=CONFIG_PATH_ENV,
            )
        path = _absolute_local_path(raw_path, base=base_cwd, home=home_path)
        _require_configuration_file(path)
        return ConfigurationDiscovery(path=path, source=ConfigurationSource.ENVIRONMENT)

    for parent in (base_cwd, *base_cwd.parents):
        candidate = parent / CONFIG_FILENAME
        if candidate.is_file() and _looks_like_bridge_configuration(candidate):
            return ConfigurationDiscovery(path=candidate, source=ConfigurationSource.WORKTREE)

    user_path = home_path / _USER_CONFIG_DIRECTORY / CONFIG_FILENAME
    if user_path.is_file():
        return ConfigurationDiscovery(path=user_path, source=ConfigurationSource.USER)
    return ConfigurationDiscovery(path=None, source=ConfigurationSource.NONE)


def load_profile(
    profile: str | None = None,
    *,
    config_path: _LocalPath | None = None,
    environ: Mapping[str, str] | None = None,
    cwd: _LocalPath | None = None,
    home: _LocalPath | None = None,
) -> BridgeProfile:
    """Resolve and validate one exact case-sensitive profile.

    Process environment values override values from the discovered ``.env``.
    Named profiles use an exact ``_<profile>`` suffix and never inherit the
    unsuffixed default profile or a differently-cased profile.
    """

    environment = _copy_environment(environ)
    _validate_environment_keys(environment)
    discovery = discover_configuration(
        config_path,
        environ=environment,
        cwd=cwd,
        home=home,
    )
    file_values = {} if discovery.path is None else _read_configuration_file(discovery.path)
    _validate_configuration_keys(file_values)

    selected_profile, selection_source = _select_profile(profile, environment, file_values)
    if selected_profile is not None and not _profile_has_values(selected_profile, environment, file_values):
        raise ConfigurationError(
            "PROFILE_NOT_FOUND",
            "The selected profile has no exact case-sensitive configuration values.",
            field=PROFILE_ENV,
        )

    raw_values: dict[str, str] = {}
    value_sources: dict[str, ConfigurationValueSource] = {}
    for spec in _FIELD_SPECS:
        key = _profiled_key(spec.environment_key, selected_profile)
        if key in environment:
            raw_values[spec.attribute] = environment[key]
            value_sources[spec.attribute] = ConfigurationValueSource.ENVIRONMENT
        elif key in file_values:
            raw_values[spec.attribute] = file_values[key]
            value_sources[spec.attribute] = ConfigurationValueSource.CONFIG_FILE
        elif spec.required:
            raise ConfigurationError(
                "MISSING_REQUIRED_VALUE",
                f"Profile requires {key}.",
                field=key,
            )

    decoded = _decode_profile_values(raw_values)
    try:
        return BridgeProfile(
            name=selected_profile,
            ssh_target=_require_decoded(decoded, "ssh_target", str),
            remote_root=_require_decoded(decoded, "remote_root", PurePosixPath),
            config=discovery,
            selection_source=selection_source,
            value_sources=value_sources,
            remote_user=_optional_decoded(decoded, "remote_user", str),
            jump_host=_optional_decoded(decoded, "jump_host", str),
            jump_user=_optional_decoded(decoded, "jump_user", str),
            remote_socket=_optional_decoded(decoded, "remote_socket", PurePosixPath),
            remote_port=_optional_decoded(decoded, "remote_port", int),
            local_port=_optional_decoded(decoded, "local_port", int),
            remote_token_file=_optional_decoded(decoded, "remote_token_file", PurePosixPath),
            ads_install_root=_optional_decoded(decoded, "ads_install_root", PurePosixPath),
            test_workspace=_optional_decoded(decoded, "test_workspace", PurePosixPath),
        )
    except (TypeError, ValueError) as error:
        raise ConfigurationError("INVALID_PROFILE_CONFIGURATION", str(error)) from error


def _copy_environment(environ: Mapping[str, str] | None) -> dict[str, str]:
    source = os.environ if environ is None else environ
    environment = dict(source)
    if any(not isinstance(key, str) or not isinstance(value, str) for key, value in environment.items()):
        raise TypeError("configuration environment must map strings to strings")
    return environment


def _absolute_local_path(value: _LocalPath, *, base: Path, home: _LocalPath | None) -> Path:
    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ConfigurationError("INVALID_CONFIG_PATH", "Configuration path must be a non-empty local path.")
    path = Path(raw)
    if raw == "~" or raw.startswith(("~/", "~\\")):
        home_path = Path.home() if home is None else Path(home)
        remainder = raw[2:] if len(raw) > 1 else ""
        path = home_path / remainder
    elif raw.startswith("~"):
        raise ConfigurationError("INVALID_CONFIG_PATH", "Named-user home expansion is not supported.")
    if not path.is_absolute():
        path = base / path
    return path.resolve(strict=False)


def _require_configuration_file(path: Path) -> None:
    if not path.is_file():
        raise ConfigurationError("CONFIG_NOT_FOUND", "The requested configuration file does not exist.")


def _looks_like_bridge_configuration(path: Path) -> bool:
    try:
        if path.stat().st_size > MAX_CONFIG_BYTES:
            return False
        content = path.read_bytes()
    except OSError:
        return False
    return _DISCOVERY_PATTERN.search(content) is not None


def _read_configuration_file(path: Path) -> dict[str, str]:
    try:
        if path.stat().st_size > MAX_CONFIG_BYTES:
            raise ConfigurationError("CONFIG_TOO_LARGE", "Configuration file exceeds 64 KiB.")
        content = path.read_bytes()
    except ConfigurationError:
        raise
    except OSError as error:
        raise ConfigurationError("CONFIG_IO_ERROR", "Configuration file could not be read.") from error
    if len(content) > MAX_CONFIG_BYTES:
        raise ConfigurationError("CONFIG_TOO_LARGE", "Configuration file exceeds 64 KiB.")
    try:
        text = content.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as error:
        raise ConfigurationError("CONFIG_ENCODING_ERROR", "Configuration file must be strict UTF-8.") from error
    if "\x00" in text:
        raise ConfigurationError("CONFIG_SYNTAX_ERROR", "Configuration file must not contain NUL bytes.")

    values: dict[str, str] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        parsed = _parse_configuration_line(line, line_number=line_number)
        if parsed is None:
            continue
        key, value = parsed
        if key in values:
            raise ConfigurationError(
                "DUPLICATE_CONFIG_KEY",
                f"Configuration key is duplicated at line {line_number}.",
                field=key,
            )
        values[key] = value
    return values


def _parse_configuration_line(line: str, *, line_number: int) -> tuple[str, str] | None:
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    if stripped.startswith("export "):
        stripped = stripped[7:].lstrip()
    if "=" not in stripped:
        raise ConfigurationError("CONFIG_SYNTAX_ERROR", f"Expected KEY=VALUE at line {line_number}.")
    raw_key, raw_value = stripped.split("=", 1)
    key = raw_key.strip()
    if not _ENVIRONMENT_KEY_PATTERN.fullmatch(key):
        raise ConfigurationError("CONFIG_SYNTAX_ERROR", f"Invalid key at line {line_number}.")
    value = _parse_configuration_value(raw_value.strip(), line_number=line_number)
    if len(value) > MAX_CONFIG_VALUE_LENGTH:
        raise ConfigurationError(
            "CONFIG_VALUE_TOO_LARGE",
            f"Configuration value exceeds 4096 code points at line {line_number}.",
            field=key,
        )
    return key, value


def _parse_configuration_value(raw_value: str, *, line_number: int) -> str:
    if not raw_value:
        return ""
    if raw_value.startswith('"'):
        try:
            value, end = json.JSONDecoder().raw_decode(raw_value)
        except json.JSONDecodeError as error:
            raise ConfigurationError(
                "CONFIG_SYNTAX_ERROR",
                f"Invalid double-quoted value at line {line_number}.",
            ) from error
        if not isinstance(value, str) or not _valid_value_tail(raw_value[end:]):
            raise ConfigurationError("CONFIG_SYNTAX_ERROR", f"Invalid quoted value at line {line_number}.")
        return value
    if raw_value.startswith("'"):
        end = raw_value.find("'", 1)
        if end < 0 or not _valid_value_tail(raw_value[end + 1 :]):
            raise ConfigurationError("CONFIG_SYNTAX_ERROR", f"Invalid single-quoted value at line {line_number}.")
        return raw_value[1:end]

    for index, character in enumerate(raw_value):
        if character == "#" and (index == 0 or raw_value[index - 1].isspace()):
            return raw_value[:index].rstrip()
    return raw_value.rstrip()


def _valid_value_tail(tail: str) -> bool:
    stripped = tail.strip()
    return not stripped or stripped.startswith("#")


def _validate_configuration_keys(values: Mapping[str, str]) -> None:
    for key in values:
        if key == PROFILE_ENV or _is_profile_field_key(key):
            continue
        if key.startswith("ADS_BRIDGE_") or key.startswith(("ADS_INSTALL_ROOT_", "ADS_TEST_WORKSPACE_")):
            raise ConfigurationError(
                "UNKNOWN_CONFIG_KEY",
                "Configuration contains an unknown ads-bridge key.",
                field=key,
            )


def _validate_environment_keys(values: Mapping[str, str]) -> None:
    for key in values:
        if key in {CONFIG_PATH_ENV, PROFILE_ENV} or _is_profile_field_key(key):
            continue
        if key.startswith("ADS_BRIDGE_") or key.startswith(("ADS_INSTALL_ROOT_", "ADS_TEST_WORKSPACE_")):
            raise ConfigurationError(
                "UNKNOWN_ENVIRONMENT_KEY",
                "Process environment contains an unknown ads-bridge key.",
                field=key,
            )


def _is_profile_field_key(key: str) -> bool:
    for spec in _FIELD_SPECS:
        if key == spec.environment_key:
            return True
        prefix = f"{spec.environment_key}_"
        if key.startswith(prefix) and _PROFILE_PATTERN.fullmatch(key[len(prefix) :]):
            return True
    return False


def _select_profile(
    explicit: str | None,
    environment: Mapping[str, str],
    file_values: Mapping[str, str],
) -> tuple[str | None, ProfileSelectionSource]:
    if explicit is not None:
        return _validate_profile_name(explicit), ProfileSelectionSource.EXPLICIT
    if PROFILE_ENV in environment:
        return _validate_profile_name(environment[PROFILE_ENV]), ProfileSelectionSource.ENVIRONMENT
    if PROFILE_ENV in file_values:
        return _validate_profile_name(file_values[PROFILE_ENV]), ProfileSelectionSource.CONFIG_FILE
    return None, ProfileSelectionSource.DEFAULT


def _validate_profile_name(profile: str | None) -> str | None:
    if profile is None:
        return None
    if not isinstance(profile, str) or not _PROFILE_PATTERN.fullmatch(profile):
        raise ConfigurationError(
            "INVALID_PROFILE",
            "Profile must contain 1..64 ASCII letters, digits, or underscores and start with a letter or digit.",
            field=PROFILE_ENV,
        )
    return profile


def _profile_has_values(
    profile: str,
    environment: Mapping[str, str],
    file_values: Mapping[str, str],
) -> bool:
    return any(
        _profiled_key(spec.environment_key, profile) in environment
        or _profiled_key(spec.environment_key, profile) in file_values
        for spec in _FIELD_SPECS
    )


def _profiled_key(base: str, profile: str | None) -> str:
    return base if profile is None else f"{base}_{profile}"


def _decode_profile_values(raw_values: Mapping[str, str]) -> dict[str, object]:
    decoded: dict[str, object] = {}
    for field, raw_value in raw_values.items():
        if not isinstance(raw_value, str):
            raise TypeError("configuration values must be strings")
        key = _FIELD_BY_ATTRIBUTE[field].environment_key
        try:
            if field in {"ssh_target", "jump_host"}:
                decoded[field] = _validate_ssh_target(raw_value, field=field)
            elif field in {"remote_user", "jump_user"}:
                decoded[field] = _validate_remote_user(raw_value, field=field)
            elif field in {"remote_port", "local_port"}:
                decoded[field] = _validate_port(raw_value, field=field)
            elif field in {
                "remote_root",
                "remote_socket",
                "remote_token_file",
                "ads_install_root",
                "test_workspace",
            }:
                decoded[field] = _validate_remote_path(
                    raw_value,
                    field=field,
                    forbid_root=field == "remote_root",
                )
            else:  # pragma: no cover - fixed field registry
                raise RuntimeError("profile field has no decoder")
        except ValueError as error:
            raise ConfigurationError("INVALID_VALUE", str(error), field=key) from error
    return decoded


def _validate_ssh_target(value: str, *, field: str) -> str:
    if value != value.strip() or not _SSH_TARGET_PATTERN.fullmatch(value) or value.startswith("-"):
        raise ValueError(f"{field} must be a non-option SSH target without whitespace or control characters")
    return value


def _validate_remote_user(value: str, *, field: str) -> str:
    if not _REMOTE_USER_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must be a portable remote user name")
    return value


def _validate_port(value: str, *, field: str) -> int:
    if value != value.strip() or not _PORT_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must be a decimal integer in 1..65535")
    port = int(value)
    if not 1 <= port <= 65535:
        raise ValueError(f"{field} must be a decimal integer in 1..65535")
    return port


def _validate_remote_path(value: str, *, field: str, forbid_root: bool = False) -> PurePosixPath:
    if (
        not value
        or value != value.strip()
        or len(value) > MAX_CONFIG_VALUE_LENGTH
        or "\x00" in value
        or "\n" in value
        or "\r" in value
        or not value.startswith("/")
    ):
        raise ValueError(f"{field} must be an absolute bounded POSIX path")
    path = PurePosixPath(value)
    if (
        str(path) != value
        or any(part in {".", ".."} for part in value.split("/"))
        or (forbid_root and path == PurePosixPath("/"))
    ):
        raise ValueError(f"{field} must be a normalized non-root POSIX path")
    return path


def _paths_overlap(first: PurePosixPath, second: PurePosixPath) -> bool:
    return first == second or first.is_relative_to(second) or second.is_relative_to(first)


def _require_decoded(values: Mapping[str, object], field: str, expected: type[_Decoded]) -> _Decoded:
    value = values.get(field)
    if not isinstance(value, expected):  # pragma: no cover - required registry and decoder invariant
        raise RuntimeError(f"required decoded profile field is missing: {field}")
    return value


def _optional_decoded(values: Mapping[str, object], field: str, expected: type[_Decoded]) -> _Decoded | None:
    value = values.get(field)
    if value is None:
        return None
    if not isinstance(value, expected):  # pragma: no cover - decoder invariant
        raise RuntimeError(f"decoded profile field has unexpected type: {field}")
    return value


__all__ = [
    "CONFIG_FILENAME",
    "CONFIG_PATH_ENV",
    "MAX_CONFIG_BYTES",
    "PROFILE_ENV",
    "BridgeProfile",
    "ConfigurationDiscovery",
    "ConfigurationError",
    "ConfigurationSource",
    "ConfigurationValueSource",
    "ProfileSelectionSource",
    "discover_configuration",
    "load_profile",
]
