"""Standalone fixed ADS Addon loader copied verbatim into the trust root.

This module deliberately imports only the Python standard library.  The
external installer copies it to ``ads_bridge_loader/__init__.py``; ADS then
calls ``setup_addon`` and ``shutdown_addon`` through its documented Addon
lifecycle.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import socket
import stat
import sys
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any, Final, cast

LOADER_VERSION: Final = "1"
LOADER_CONFIG_SCHEMA: Final = "ads-bridge-loader-config/1"
LOADER_MANIFEST_SCHEMA: Final = "ads-bridge-loader-manifest/1"
ACTIVATION_STATE_SCHEMA: Final = "ads-bridge-activation-state/1"
STARTUP_STATE_SCHEMA: Final = "ads-bridge-startup-state/1"
DEPLOYMENT_SCHEMA: Final = "ads-bridge-deployment/1"
FILE_SET_SCHEMA: Final = "ads-bridge-file-set/1"
PROTOCOL: Final = "ads-bridge/1"
RELEASE_RUNTIME_SCHEMA: Final = "ads-bridge-release-runtime/1"
MAX_CONFIG_BYTES: Final = 16 * 1024
MAX_MANIFEST_BYTES: Final = 256 * 1024
MAX_STATE_BYTES: Final = 16 * 1024
MAX_RELEASE_FILES: Final = 128
MAX_RELEASE_FILE_BYTES: Final = 1024 * 1024
MAX_RELEASE_TOTAL_BYTES: Final = 8 * 1024 * 1024
_DIGEST_PATTERN: Final = re.compile(r"[0-9a-f]{64}")
_SCOPE_PATTERN: Final = re.compile(r"[a-z0-9_]{1,32}-[0-9a-f]{12}")
_CLIENT_PATTERN: Final = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_REQUEST_ID_PATTERN: Final = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_REQUIRED_RELEASE_FILES: Final = frozenset(
    {"__init__.py", "_version.py", "addon.py", "operations.py", "protocol.py", "runtime.py", "py.typed"}
)
_EXPECTED_OPERATION_NAMES: Final = (
    "health",
    "capabilities",
    "runtime.status",
    "runtime.activate",
    "runtime.rollback",
    "session.inspect",
    "catalog.list",
    "schematic.inspect_active",
    "schematic.inspect",
)
_STARTUP_PHASES: Final = frozenset({"starting", "ready", "failed"})
_STARTUP_INTERNAL_STAGES: Final = (
    "VERIFY_LOADER",
    "READ_ACTIVATION",
    "READ_PREVIOUS_STARTUP",
    "LOAD_RELEASE",
    "CREATE_RUNTIME",
    "BUILD_STARTING_STATE",
    "WRITE_STARTING_STATE",
    "QUEUE_GUI_START",
)
_STARTUP_INTERNAL_ERROR_CODES: Final = frozenset(f"INTERNAL_ERROR_{stage}" for stage in _STARTUP_INTERNAL_STAGES)
_STARTUP_ERROR_CODES: Final = (
    frozenset(
        {
            "GUI_DISPATCH_UNAVAILABLE",
            "GUI_CAPABILITY_UNAVAILABLE",
            "STARTUP_CANCELLED",
            "STARTUP_FAILED",
            "INTERNAL_ERROR",
        }
    )
    | _STARTUP_INTERNAL_ERROR_CODES
)


class _LoaderError(RuntimeError):
    """Stable internal failure without retaining a path or rejected value."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message[:256])
        self.code = code
        self.safe_message = message[:256]


class _DuplicateKeyError(ValueError):
    pass


class _LoaderRuntime:
    """Own the active verified release and the fixed endpoint control plane."""

    def __init__(
        self,
        config: Mapping[str, object],
        state: Mapping[str, object],
        package: ModuleType,
        release_runtime: object,
        state_path: Path,
    ) -> None:
        self._config = MappingProxyType(dict(config))
        self._state = MappingProxyType(dict(state))
        self._host_package = package
        self._package = package
        self._release_runtime = release_runtime
        self._state_path = state_path
        self._lock = threading.Lock()
        self._start_endpoint = _callable_attribute(package, "start_addon")
        self._replace_handlers = _callable_attribute(package, "replace_addon_handlers")
        self._stop_endpoint = _callable_attribute(package, "stop_addon")
        self._endpoint_status = _callable_attribute(package, "addon_status")
        self._probe_qt = _callable_attribute(package, "probe_qt_capability")
        self._queue_gui = _callable_attribute(package, "queue_gui_callback")
        self._handlers: Mapping[str, Callable[[object], object]] = MappingProxyType({})

    @property
    def active_release(self) -> str:
        return str(self._state["active_release_sha256"])

    @property
    def previous_release(self) -> str | None:
        value = self._state["previous_release_sha256"]
        return None if value is None else str(value)

    @property
    def generation(self) -> int:
        value = self._state["generation"]
        if type(value) is not int:
            raise _LoaderError("INVALID_STATE", "Activation generation is invalid.")
        return value

    def start(self) -> Mapping[str, object]:
        handlers = self._combined_handlers(self._package, self._release_runtime)
        capability = self._probe_qt()
        if not isinstance(capability, Mapping) or capability.get("available") is not True:
            raise _LoaderError("GUI_CAPABILITY_UNAVAILABLE", "The ADS GUI thread is unavailable for endpoint startup.")
        _prepare_socket_path(Path(str(self._config["socket_path"])))
        try:
            result = self._start_endpoint(
                str(self._config["socket_path"]),
                handlers,
                runtime_identity=self._runtime_identity(),
            )
        except BaseException:
            raise _LoaderError("STARTUP_FAILED", "The fixed endpoint could not be started.") from None
        self._handlers = MappingProxyType(dict(handlers))
        if not isinstance(result, Mapping):
            raise _LoaderError("STARTUP_FAILED", "The fixed endpoint returned an invalid startup result.")
        return dict(result)

    def queue_gui(self, callback: Callable[[], None]) -> object:
        handle = self._queue_gui(callback)
        if not callable(getattr(handle, "cancel", None)):
            raise _LoaderError("GUI_DISPATCH_UNAVAILABLE", "The ADS GUI callback handle is invalid.")
        return handle

    def stop(self) -> Mapping[str, object]:
        result = self._stop_endpoint()
        if not isinstance(result, Mapping):
            raise _LoaderError("SHUTDOWN_FAILED", "The fixed endpoint returned an invalid shutdown result.")
        return result

    def _combined_handlers(self, package: ModuleType, release_runtime: object) -> dict[str, Callable[[object], object]]:
        raw_handlers = getattr(release_runtime, "handlers", None)
        if not isinstance(raw_handlers, Mapping):
            raise _LoaderError("RELEASE_INCOMPATIBLE", "The release runtime handler mapping is invalid.")
        candidate_error_type = getattr(package, "BridgeError", None)
        host_error_type = getattr(self._host_package, "BridgeError", None)
        if not isinstance(candidate_error_type, type) or not isinstance(host_error_type, type):
            raise _LoaderError("RELEASE_INCOMPATIBLE", "The release error model is unavailable.")

        def adapt(handler: Callable[[object], object]) -> Callable[[object], object]:
            def call(request: object) -> object:
                outcome = handler(request)
                if isinstance(outcome, candidate_error_type):
                    to_dict = getattr(outcome, "to_dict", None)
                    from_dict = getattr(host_error_type, "from_dict", None)
                    if not callable(to_dict) or not callable(from_dict):
                        raise _LoaderError("RELEASE_INCOMPATIBLE", "The release error model is invalid.")
                    return from_dict(to_dict())
                return outcome

            return call

        handlers = {
            str(name): adapt(handler)
            for name, handler in raw_handlers.items()
            if isinstance(name, str) and callable(handler)
        }
        if len(handlers) != len(raw_handlers):
            raise _LoaderError("RELEASE_INCOMPATIBLE", "The release runtime handler mapping is invalid.")
        handlers.update(
            {
                "capabilities": self._handle_capabilities,
                "runtime.status": self._handle_status,
                "runtime.activate": self._handle_activate,
                "runtime.rollback": self._handle_rollback,
            }
        )
        registry = getattr(package, "DEFAULT_OPERATION_REGISTRY", None)
        names = getattr(registry, "names", None)
        if tuple(names or ()) != _EXPECTED_OPERATION_NAMES or set(handlers) != set(_EXPECTED_OPERATION_NAMES):
            raise _LoaderError("RELEASE_INCOMPATIBLE", "The release operation registry is incompatible.")
        if any(not callable(handler) for handler in handlers.values()):
            raise _LoaderError("RELEASE_INCOMPATIBLE", "The release contains an invalid handler.")
        return handlers

    def _handle_capabilities(self, request: object) -> object:
        try:
            if getattr(request, "operation", None) != "capabilities":
                return self._failure("INVALID_REQUEST", "The fixed capability handler received the wrong operation.")
            report_type = self._host_package.CapabilityReport
            dispatcher_type = self._host_package.DispatcherCapability
            registry = self._host_package.DEFAULT_OPERATION_REGISTRY
            report = report_type.from_registry(
                available_operations=self._handlers,
                dispatcher=dispatcher_type(
                    available=True,
                    backend="Qt.QueuedConnection+MainThreadDispatcher",
                    private_api=False,
                ),
                max_pending_requests=8,
                gui_concurrency=1,
                registry=registry,
            )
            return report.to_dict()
        except BaseException:
            return self._failure("INTERNAL_ERROR", "Runtime capabilities could not be constructed.")

    def _handle_status(self, request: object) -> object:
        if getattr(request, "operation", None) != "runtime.status":
            return self._failure("INVALID_REQUEST", "The fixed runtime status handler received the wrong operation.")
        return self._status_payload(changed=False, request_id=getattr(request, "request_id", None))

    def _handle_activate(self, request: object) -> object:
        return self._transition(request, rollback=False)

    def _handle_rollback(self, request: object) -> object:
        return self._transition(request, rollback=True)

    def _transition(self, request: object, *, rollback: bool) -> object:
        expected_operation = "runtime.rollback" if rollback else "runtime.activate"
        if getattr(request, "operation", None) != expected_operation:
            return self._failure("INVALID_REQUEST", "The fixed runtime handler received the wrong operation.")
        payload = getattr(request, "payload", None)
        request_id = getattr(request, "request_id", None)
        if not isinstance(payload, Mapping) or not isinstance(request_id, str):
            return self._failure("INVALID_REQUEST", "The runtime transition request is invalid.")
        release_sha256 = payload.get("release_sha256")
        expected_current = payload.get("expected_current_release")
        if not _is_digest(release_sha256) or not _is_digest(expected_current):
            return self._failure("INVALID_REQUEST", "The runtime transition digest is invalid.")

        with self._lock:
            if expected_current != self.active_release:
                return self._failure("ACTIVATION_CONFLICT", "The expected active release is stale.")
            if rollback and release_sha256 != self.previous_release:
                return self._failure(
                    "ROLLBACK_UNAVAILABLE", "The explicitly requested previous release is unavailable."
                )
            try:
                return self._activate_verified(str(release_sha256), request_id=request_id)
            except _LoaderError as error:
                return self._failure(error.code, error.safe_message)
            except BaseException:
                return self._failure("ACTIVATION_FAILED", "The verified runtime transition failed.")

    def _activate_verified(self, release_sha256: str, *, request_id: str) -> Mapping[str, object]:
        if release_sha256 == self.active_release:
            _verify_release(_client_root(), self._config, release_sha256)
            return self._status_payload(changed=False, request_id=request_id)

        endpoint_status = self._endpoint_status()
        if not isinstance(endpoint_status, Mapping):
            raise _LoaderError("ACTIVATION_FAILED", "The endpoint status is unavailable.")
        dispatcher_status = endpoint_status.get("dispatcher")
        if (
            endpoint_status.get("pending_request_count") != 0
            or not isinstance(dispatcher_status, Mapping)
            or dispatcher_status.get("active_handlers") != 1
        ):
            raise _LoaderError("ACTIVATION_BUSY", "The endpoint is not quiescent for activation.")

        next_generation = self.generation + 1
        candidate_package, candidate_runtime = _load_release(
            _client_root(), self._config, release_sha256, generation=next_generation
        )
        candidate_handlers = self._combined_handlers(candidate_package, candidate_runtime)
        previous_handlers = self._handlers
        previous_identity = self._runtime_identity()
        next_state = _activation_state(
            self._config,
            generation=next_generation,
            active=release_sha256,
            previous=self.active_release,
            request_id=request_id,
        )
        next_identity = _runtime_identity(self._config, next_state)

        self._replace_handlers(candidate_handlers, runtime_identity=next_identity, from_current_handler=True)
        try:
            _save_activation_state(
                self._state_path,
                config=self._config,
                expected=self._state,
                replacement=next_state,
            )
        except BaseException:
            with suppress(BaseException):
                self._replace_handlers(
                    previous_handlers,
                    runtime_identity=previous_identity,
                    from_current_handler=True,
                )
            raise _LoaderError("ACTIVATION_FAILED", "The activation state could not be committed.") from None

        self._package = candidate_package
        self._release_runtime = candidate_runtime
        self._state = MappingProxyType(next_state)
        self._handlers = MappingProxyType(dict(candidate_handlers))
        return self._status_payload(changed=True, request_id=request_id)

    def _status_payload(self, *, changed: bool, request_id: object) -> dict[str, object]:
        return {
            "schema": ACTIVATION_STATE_SCHEMA,
            "loader_version": LOADER_VERSION,
            "profile_scope": self._config["profile_scope"],
            "client_id": self._config["client_id"],
            "generation": self.generation,
            "active_release_sha256": self.active_release,
            "previous_release_sha256": self.previous_release,
            "changed": changed,
            "request_id": request_id if isinstance(request_id, str) else None,
        }

    def _runtime_identity(self) -> dict[str, object]:
        return _runtime_identity(self._config, self._state)

    def _failure(self, code: str, message: str) -> object:
        error_type = getattr(self._host_package, "BridgeError", None)
        from_code = getattr(error_type, "from_code", None)
        if not callable(from_code):
            raise _LoaderError("RELEASE_INCOMPATIBLE", "The release error model is unavailable.")
        return from_code(code, message)


def _pairs_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKeyError("duplicate key")
        result[key] = value
    return result


def _read_json(path: Path, *, maximum: int) -> dict[str, object]:
    content = _read_regular_file(path, maximum=maximum)
    try:
        value = json.loads(
            content.decode("utf-8", errors="strict"),
            object_pairs_hook=_pairs_without_duplicates,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("non-finite constant")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise _LoaderError("INVALID_STATE", "A loader JSON file is invalid.") from None
    if not isinstance(value, dict):
        raise _LoaderError("INVALID_STATE", "A loader JSON file has an invalid root.")
    return value


def _require_directory(path: Path, *, mode: int = 0o700) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise _LoaderError("UNSAFE_LAYOUT", "A required private directory is unavailable.") from None
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or path.is_symlink()
        or metadata.st_uid != _current_uid()
        or stat.S_IMODE(metadata.st_mode) != mode
    ):
        raise _LoaderError("UNSAFE_LAYOUT", "A required directory has unsafe metadata.")
    return metadata


def _require_file(path: Path, *, mode: int = 0o600) -> os.stat_result:
    try:
        metadata = path.lstat()
    except OSError:
        raise _LoaderError("UNSAFE_LAYOUT", "A required private file is unavailable.") from None
    if (
        not stat.S_ISREG(metadata.st_mode)
        or path.is_symlink()
        or metadata.st_uid != _current_uid()
        or stat.S_IMODE(metadata.st_mode) != mode
        or metadata.st_nlink != 1
    ):
        raise _LoaderError("UNSAFE_LAYOUT", "A required file has unsafe metadata.")
    return metadata


def _read_regular_file(path: Path, *, maximum: int) -> bytes:
    metadata = _require_file(path)
    if metadata.st_size > maximum:
        raise _LoaderError("INVALID_STATE", "A loader file exceeds its byte limit.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor: int | None = None
    try:
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        if (
            opened.st_dev != metadata.st_dev
            or opened.st_ino != metadata.st_ino
            or opened.st_size != metadata.st_size
            or not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
        ):
            raise _LoaderError("UNSAFE_LAYOUT", "A loader file changed while being opened.")
        content = bytearray()
        while chunk := os.read(descriptor, min(64 * 1024, maximum + 1 - len(content))):
            content.extend(chunk)
            if len(content) > maximum:
                raise _LoaderError("INVALID_STATE", "A loader file exceeds its byte limit.")
    except _LoaderError:
        raise
    except OSError:
        raise _LoaderError("UNSAFE_LAYOUT", "A loader file could not be read safely.") from None
    finally:
        if descriptor is not None:
            with suppress(OSError):
                os.close(descriptor)
    if len(content) != metadata.st_size:
        raise _LoaderError("UNSAFE_LAYOUT", "A loader file changed while being read.")
    return bytes(content)


def _exact_entries(root: Path, expected: Mapping[str, str]) -> None:
    actual: dict[str, str] = {}
    try:
        for entry in os.scandir(root):
            kind = "d" if entry.is_dir(follow_symlinks=False) else "f" if entry.is_file(follow_symlinks=False) else "x"
            actual[entry.name] = kind
    except OSError:
        raise _LoaderError("UNSAFE_LAYOUT", "A managed directory could not be enumerated.") from None
    if actual != dict(expected):
        raise _LoaderError("UNSAFE_LAYOUT", "A managed directory entry set is invalid.")


def _loader_root() -> Path:
    package_root = Path(__file__).absolute().parent
    loader_root = package_root.parent
    if package_root.name != "ads_bridge_loader" or loader_root.name != "loader":
        raise _LoaderError("UNSAFE_LAYOUT", "The loader trust-root location is invalid.")
    return loader_root


def _client_root() -> Path:
    return _loader_root().parent


def _load_config_and_verify_loader() -> tuple[dict[str, object], Path]:
    loader_root = _loader_root()
    package_root = loader_root / "ads_bridge_loader"
    _require_directory(loader_root)
    # Owner read/execute without write prevents CPython from creating import-time bytecode beside this source.
    _require_directory(package_root, mode=0o500)
    _exact_entries(loader_root, {"ads_bridge_loader": "d", "manifest.json": "f"})
    _exact_entries(package_root, {"__init__.py": "f", "config.json": "f"})
    config_path = package_root / "config.json"
    manifest_path = loader_root / "manifest.json"
    config = _read_json(config_path, maximum=MAX_CONFIG_BYTES)
    if set(config) != {"schema", "loader_version", "profile_scope", "client_id", "socket_path"}:
        raise _LoaderError("INVALID_CONFIG", "Loader configuration fields are invalid.")
    if config["schema"] != LOADER_CONFIG_SCHEMA or config["loader_version"] != LOADER_VERSION:
        raise _LoaderError("INVALID_CONFIG", "Loader configuration version is incompatible.")
    if not isinstance(config["profile_scope"], str) or _SCOPE_PATTERN.fullmatch(config["profile_scope"]) is None:
        raise _LoaderError("INVALID_CONFIG", "Loader profile identity is invalid.")
    if not isinstance(config["client_id"], str) or _CLIENT_PATTERN.fullmatch(config["client_id"]) is None:
        raise _LoaderError("INVALID_CONFIG", "Loader client identity is invalid.")
    socket_path = config["socket_path"]
    if (
        not isinstance(socket_path, str)
        or not socket_path.startswith("/")
        or ".." in Path(socket_path).parts
        or len(socket_path.encode("utf-8")) > 100
        or Path(socket_path) != _expected_socket_path(config)
    ):
        raise _LoaderError("INVALID_CONFIG", "Loader socket identity is invalid.")

    manifest = _read_json(manifest_path, maximum=MAX_MANIFEST_BYTES)
    if set(manifest) != {"schema", "loader_version", "profile_scope", "client_id", "files"}:
        raise _LoaderError("INVALID_CONFIG", "Loader manifest fields are invalid.")
    if (
        manifest["schema"] != LOADER_MANIFEST_SCHEMA
        or manifest["loader_version"] != LOADER_VERSION
        or manifest["profile_scope"] != config["profile_scope"]
        or manifest["client_id"] != config["client_id"]
    ):
        raise _LoaderError("INVALID_CONFIG", "Loader manifest identity is invalid.")
    records = manifest["files"]
    if not isinstance(records, list) or len(records) != 2:
        raise _LoaderError("INVALID_CONFIG", "Loader manifest file records are invalid.")
    expected_paths = ("ads_bridge_loader/__init__.py", "ads_bridge_loader/config.json")
    for record, expected_path in zip(records, expected_paths, strict=True):
        if not isinstance(record, dict) or set(record) != {"path", "size_bytes", "sha256", "mode"}:
            raise _LoaderError("INVALID_CONFIG", "Loader manifest file record is invalid.")
        if record["path"] != expected_path or record["mode"] != 0o600 or not _is_digest(record["sha256"]):
            raise _LoaderError("INVALID_CONFIG", "Loader manifest file identity is invalid.")
        file_path = loader_root / expected_path
        content = _read_regular_file(file_path, maximum=MAX_MANIFEST_BYTES)
        if record["size_bytes"] != len(content) or record["sha256"] != hashlib.sha256(content).hexdigest():
            raise _LoaderError("INVALID_CONFIG", "Loader trust-root digest verification failed.")
    return config, _client_root() / "runtime" / "activation.json"


def _expected_socket_path(config: Mapping[str, object]) -> Path:
    client_root = _client_root()
    remote_root = client_root.parents[3]
    profile_scope = str(config.get("profile_scope", ""))
    client_id = str(config.get("client_id", ""))
    socket_scope = hashlib.sha256(
        b"ads-bridge-loader-socket\0" + profile_scope.encode("ascii") + b"\0" + client_id.encode("ascii")
    ).hexdigest()[:16]
    return remote_root / "sockets" / socket_scope / "endpoint.sock"


def _prepare_socket_path(path: Path) -> None:
    """Remove only a verified stale owned socket; preserve any live listener."""

    _require_directory(path.parent)
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return
    except OSError:
        raise _LoaderError("UNSAFE_LAYOUT", "The endpoint path could not be inspected.") from None
    if (
        not stat.S_ISSOCK(metadata.st_mode)
        or path.is_symlink()
        or metadata.st_uid != _current_uid()
        or stat.S_IMODE(metadata.st_mode) != 0o600
        or metadata.st_nlink != 1
    ):
        raise _LoaderError("UNSAFE_LAYOUT", "The endpoint path has unsafe metadata.")

    address_family = getattr(socket, "AF_UNIX", None)
    if not isinstance(address_family, int):
        raise _LoaderError("UNSAFE_LAYOUT", "Unix endpoint probing is unavailable.")
    probe = socket.socket(address_family, socket.SOCK_STREAM)
    probe.settimeout(0.25)
    try:
        probe.connect(str(path))
    except ConnectionRefusedError:
        pass
    except FileNotFoundError:
        return
    except OSError:
        raise _LoaderError("ENDPOINT_IN_USE", "The existing endpoint could not be proven stale.") from None
    else:
        raise _LoaderError("ENDPOINT_IN_USE", "A live endpoint already owns the selected socket.")
    finally:
        probe.close()

    try:
        current = path.lstat()
        if (
            current.st_dev != metadata.st_dev
            or current.st_ino != metadata.st_ino
            or not stat.S_ISSOCK(current.st_mode)
            or current.st_uid != metadata.st_uid
            or stat.S_IMODE(current.st_mode) != 0o600
            or current.st_nlink != 1
        ):
            raise _LoaderError("UNSAFE_LAYOUT", "The stale endpoint changed before removal.")
        path.unlink()
    except _LoaderError:
        raise
    except OSError:
        raise _LoaderError("UNSAFE_LAYOUT", "The stale endpoint could not be removed safely.") from None
    if os.path.lexists(path):
        raise _LoaderError("UNSAFE_LAYOUT", "The stale endpoint remains after removal.")


def _load_activation_state(path: Path, config: Mapping[str, object]) -> dict[str, object]:
    _require_directory(path.parent)
    _verify_runtime_entries(path.parent)
    state = _read_json(path, maximum=MAX_STATE_BYTES)
    _validate_activation_state(state, config)
    return state


def _verify_runtime_entries(runtime_root: Path) -> None:
    expected = {"activation.json": "f"}
    if os.path.lexists(runtime_root / "startup.json"):
        expected["startup.json"] = "f"
    _exact_entries(runtime_root, expected)


def _validate_activation_state(state: Mapping[str, object], config: Mapping[str, object]) -> None:
    if set(state) != {
        "schema",
        "loader_version",
        "profile_scope",
        "client_id",
        "generation",
        "active_release_sha256",
        "previous_release_sha256",
        "last_request_id",
    }:
        raise _LoaderError("INVALID_STATE", "Activation state fields are invalid.")
    if (
        state["schema"] != ACTIVATION_STATE_SCHEMA
        or state["loader_version"] != LOADER_VERSION
        or state["profile_scope"] != config["profile_scope"]
        or state["client_id"] != config["client_id"]
        or type(state["generation"]) is not int
        or not 1 <= int(state["generation"]) <= 2**63 - 1
        or not _is_digest(state["active_release_sha256"])
        or (state["previous_release_sha256"] is not None and not _is_digest(state["previous_release_sha256"]))
        or (state["last_request_id"] is not None and not _is_request_id(state["last_request_id"]))
    ):
        raise _LoaderError("INVALID_STATE", "Activation state identity is invalid.")


def _activation_state(
    config: Mapping[str, object],
    *,
    generation: int,
    active: str,
    previous: str | None,
    request_id: str | None,
) -> dict[str, object]:
    state: dict[str, object] = {
        "schema": ACTIVATION_STATE_SCHEMA,
        "loader_version": LOADER_VERSION,
        "profile_scope": config["profile_scope"],
        "client_id": config["client_id"],
        "generation": generation,
        "active_release_sha256": active,
        "previous_release_sha256": previous,
        "last_request_id": request_id,
    }
    _validate_activation_state(state, config)
    return state


def _load_startup_state(path: Path, config: Mapping[str, object]) -> dict[str, object] | None:
    _require_directory(path.parent)
    _verify_runtime_entries(path.parent)
    if not os.path.lexists(path):
        return None
    state = _read_json(path, maximum=MAX_STATE_BYTES)
    _validate_startup_state(state, config)
    return state


def _validate_startup_state(state: Mapping[str, object], config: Mapping[str, object]) -> None:
    if set(state) != {
        "schema",
        "loader_version",
        "profile_scope",
        "client_id",
        "phase",
        "process_id",
        "setup_thread_id",
        "gui_thread_id",
        "startup_generation",
        "startup_release_sha256",
        "error_code",
    }:
        raise _LoaderError("INVALID_STATE", "Startup state fields are invalid.")
    phase = state["phase"]
    process_id = state["process_id"]
    setup_thread_id = state["setup_thread_id"]
    gui_thread_id = state["gui_thread_id"]
    generation = state["startup_generation"]
    error_code = state["error_code"]
    if (
        state["schema"] != STARTUP_STATE_SCHEMA
        or state["loader_version"] != LOADER_VERSION
        or state["profile_scope"] != config["profile_scope"]
        or state["client_id"] != config["client_id"]
        or not isinstance(phase, str)
        or phase not in _STARTUP_PHASES
        or type(process_id) is not int
        or process_id < 1
        or type(setup_thread_id) is not int
        or setup_thread_id < 1
        or (gui_thread_id is not None and (type(gui_thread_id) is not int or gui_thread_id < 1))
        or type(generation) is not int
        or generation < 1
        or not _is_digest(state["startup_release_sha256"])
        or (error_code is not None and (not isinstance(error_code, str) or error_code not in _STARTUP_ERROR_CODES))
    ):
        raise _LoaderError("INVALID_STATE", "Startup state identity is invalid.")
    if (
        (phase == "starting" and (gui_thread_id is not None or error_code is not None))
        or (phase == "ready" and (gui_thread_id is None or error_code is not None))
        or (phase == "failed" and error_code is None)
    ):
        raise _LoaderError("INVALID_STATE", "Startup state phase is inconsistent.")


def _startup_state(
    config: Mapping[str, object],
    activation: Mapping[str, object],
    *,
    phase: str,
    setup_thread_id: int,
    gui_thread_id: int | None,
    error_code: str | None,
) -> dict[str, object]:
    state: dict[str, object] = {
        "schema": STARTUP_STATE_SCHEMA,
        "loader_version": LOADER_VERSION,
        "profile_scope": config["profile_scope"],
        "client_id": config["client_id"],
        "phase": phase,
        "process_id": os.getpid(),
        "setup_thread_id": setup_thread_id,
        "gui_thread_id": gui_thread_id,
        "startup_generation": activation["generation"],
        "startup_release_sha256": activation["active_release_sha256"],
        "error_code": error_code,
    }
    _validate_startup_state(state, config)
    return state


def _save_startup_state(
    path: Path,
    *,
    config: Mapping[str, object],
    expected: Mapping[str, object] | None,
    replacement: Mapping[str, object],
) -> None:
    current = _load_startup_state(path, config)
    if (None if current is None else dict(current)) != (None if expected is None else dict(expected)):
        raise _LoaderError("INVALID_STATE", "Startup state changed before commit.")
    _validate_startup_state(replacement, config)
    content = _canonical_json(dict(replacement)) + b"\n"
    if len(content) > MAX_STATE_BYTES:
        raise _LoaderError("INVALID_STATE", "Startup state exceeds its byte limit.")
    temporary = path.parent / f".startup-{os.getpid()}-{threading.get_ident()}.tmp"
    descriptor: int | None = None
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        written = 0
        while written < len(content):
            count = os.write(descriptor, content[written:])
            if count <= 0:
                raise OSError("short startup write")
            written += count
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = None
        os.replace(temporary, path)
        os.chmod(path, 0o600)
        directory_descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
        _require_file(path)
        persisted = _load_startup_state(path, config)
        if persisted is None or dict(persisted) != dict(replacement):
            raise _LoaderError("INVALID_STATE", "Startup state verification failed.")
    except _LoaderError:
        raise
    except OSError:
        raise _LoaderError("INVALID_STATE", "Startup state could not be saved atomically.") from None
    finally:
        if descriptor is not None:
            with suppress(OSError):
                os.close(descriptor)
        if os.path.lexists(temporary):
            with suppress(OSError):
                temporary.unlink()


def _save_activation_state(
    path: Path,
    *,
    config: Mapping[str, object],
    expected: Mapping[str, object],
    replacement: Mapping[str, object],
) -> None:
    current = _load_activation_state(path, config)
    if dict(current) != dict(expected):
        raise _LoaderError("ACTIVATION_CONFLICT", "Activation state changed before commit.")
    content = _canonical_json(dict(replacement)) + b"\n"
    if len(content) > MAX_STATE_BYTES:
        raise _LoaderError("ACTIVATION_FAILED", "Activation state exceeds its byte limit.")
    temporary = path.parent / f".activation-{os.getpid()}-{threading.get_ident()}.tmp"
    descriptor: int | None = None
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        written = 0
        while written < len(content):
            count = os.write(descriptor, content[written:])
            if count <= 0:
                raise OSError("short activation write")
            written += count
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = None
        os.replace(temporary, path)
        os.chmod(path, 0o600)
        directory_descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
        _require_file(path)
    except _LoaderError:
        raise
    except OSError:
        raise _LoaderError("ACTIVATION_FAILED", "Activation state could not be saved atomically.") from None
    finally:
        if descriptor is not None:
            with suppress(OSError):
                os.close(descriptor)
        if os.path.lexists(temporary):
            with suppress(OSError):
                temporary.unlink()


def _verify_release(client_root: Path, config: Mapping[str, object], release_sha256: str) -> Path:
    if not _is_digest(release_sha256):
        raise _LoaderError("RELEASE_INVALID", "Release identity is invalid.")
    releases_root = client_root / "releases"
    release_root = releases_root / f"sha256-{release_sha256[:24]}"
    package_root = release_root / "ads_bridge"
    _require_directory(releases_root)
    _require_directory(release_root)
    _require_directory(package_root)
    _exact_entries(release_root, {"ads_bridge": "d", "manifest.json": "f"})
    manifest = _read_json(release_root / "manifest.json", maximum=MAX_MANIFEST_BYTES)
    if set(manifest) != {"schema", "bundle_sha256", "client_id", "profile_scope", "release_id", "files"}:
        raise _LoaderError("RELEASE_INVALID", "Release manifest fields are invalid.")
    if (
        manifest["schema"] != DEPLOYMENT_SCHEMA
        or manifest["bundle_sha256"] != release_sha256
        or manifest["client_id"] != config["client_id"]
        or manifest["profile_scope"] != config["profile_scope"]
        or manifest["release_id"] != release_root.name
    ):
        raise _LoaderError("RELEASE_INVALID", "Release manifest identity is invalid.")
    if _read_regular_file(release_root / "manifest.json", maximum=MAX_MANIFEST_BYTES) != _canonical_deployment_json(
        manifest
    ):
        raise _LoaderError("RELEASE_INVALID", "Release manifest is not canonical.")
    records = manifest["files"]
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_RELEASE_FILES:
        raise _LoaderError("RELEASE_INVALID", "Release manifest file count is invalid.")
    expected_entries: dict[str, str] = {}
    total_bytes = 0
    normalized_records: list[dict[str, object]] = []
    for record in records:
        if not isinstance(record, dict) or set(record) != {"path", "size_bytes", "sha256", "mode"}:
            raise _LoaderError("RELEASE_INVALID", "Release manifest file record is invalid.")
        path_value = record["path"]
        size_value = record["size_bytes"]
        if (
            not isinstance(path_value, str)
            or not path_value.startswith("ads_bridge/")
            or "/" in path_value.removeprefix("ads_bridge/")
            or type(size_value) is not int
            or not 0 <= size_value <= MAX_RELEASE_FILE_BYTES
            or record["mode"] != "0600"
            or not _is_digest(record["sha256"])
        ):
            raise _LoaderError("RELEASE_INVALID", "Release manifest file metadata is invalid.")
        name = path_value.removeprefix("ads_bridge/")
        if name in expected_entries:
            raise _LoaderError("RELEASE_INVALID", "Release manifest contains a duplicate path.")
        expected_entries[name] = "f"
        total_bytes += size_value
        if total_bytes > MAX_RELEASE_TOTAL_BYTES:
            raise _LoaderError("RELEASE_INVALID", "Release content exceeds its byte limit.")
        normalized_records.append(dict(record))
    if not _REQUIRED_RELEASE_FILES.issubset(expected_entries):
        raise _LoaderError("RELEASE_INCOMPATIBLE", "Release is missing required runtime files.")
    _exact_entries(package_root, expected_entries)
    for record in normalized_records:
        path = release_root / str(record["path"])
        content = _read_regular_file(path, maximum=MAX_RELEASE_FILE_BYTES)
        if len(content) != record["size_bytes"] or hashlib.sha256(content).hexdigest() != record["sha256"]:
            raise _LoaderError("RELEASE_INVALID", "Release file digest verification failed.")
    file_set = _canonical_deployment_json({"schema": FILE_SET_SCHEMA, "files": normalized_records})
    if hashlib.sha256(file_set).hexdigest() != release_sha256:
        raise _LoaderError("RELEASE_INVALID", "Release file-set digest verification failed.")
    return release_root


def _load_release(
    client_root: Path,
    config: Mapping[str, object],
    release_sha256: str,
    *,
    generation: int,
) -> tuple[ModuleType, object]:
    release_root = _verify_release(client_root, config, release_sha256)
    saved_path = list(sys.path)
    active_modules = {
        name: module
        for name, module in tuple(sys.modules.items())
        if name == "ads_bridge" or name.startswith("ads_bridge.")
    }
    for name in active_modules:
        sys.modules.pop(name, None)
    sys.path.insert(0, str(release_root))
    sys.dont_write_bytecode = True
    package: ModuleType | None = None
    try:
        package = importlib.import_module("ads_bridge")
        if getattr(package, "PROTOCOL", None) != PROTOCOL:
            raise _LoaderError("RELEASE_INCOMPATIBLE", "Release protocol is incompatible.")
        if getattr(package, "RELEASE_RUNTIME_SCHEMA", None) != RELEASE_RUNTIME_SCHEMA:
            raise _LoaderError("RELEASE_INCOMPATIBLE", "Release runtime API is incompatible.")
        registry = getattr(package, "DEFAULT_OPERATION_REGISTRY", None)
        if tuple(getattr(registry, "names", ())) != _EXPECTED_OPERATION_NAMES:
            raise _LoaderError("RELEASE_INCOMPATIBLE", "Release operation registry is incompatible.")
        factory = _callable_attribute(package, "create_ads2025_runtime")
        runtime = factory(
            {
                "loader_version": LOADER_VERSION,
                "release_sha256": release_sha256,
                "profile_scope": config["profile_scope"],
                "client_id": config["client_id"],
                "generation": generation,
            }
        )
        if not isinstance(getattr(runtime, "handlers", None), Mapping):
            raise _LoaderError("RELEASE_INCOMPATIBLE", "Release runtime factory returned an invalid object.")
        return package, runtime
    except _LoaderError:
        raise
    except BaseException:
        raise _LoaderError("RELEASE_INCOMPATIBLE", "Release import or isolated validation failed.") from None
    finally:
        for name in tuple(sys.modules):
            if name == "ads_bridge" or name.startswith("ads_bridge."):
                sys.modules.pop(name, None)
        sys.modules.update(active_modules)
        sys.path[:] = saved_path


def _runtime_identity(config: Mapping[str, object], state: Mapping[str, object]) -> dict[str, object]:
    return {
        "loader_version": LOADER_VERSION,
        "release_sha256": state["active_release_sha256"],
        "profile_scope": config["profile_scope"],
        "client_id": config["client_id"],
        "generation": state["generation"],
    }


def _state_generation(state: Mapping[str, object]) -> int:
    value = state.get("generation")
    if type(value) is not int or value < 1:
        raise _LoaderError("INVALID_STATE", "Activation generation is invalid.")
    return value


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _canonical_deployment_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _callable_attribute(value: object, name: str) -> Callable[..., Any]:
    function = getattr(value, name, None)
    if not callable(function):
        raise _LoaderError("RELEASE_INCOMPATIBLE", "A required release entry point is unavailable.")
    return cast(Callable[..., Any], function)


def _current_uid() -> int:
    getuid = getattr(os, "getuid", None)
    if not callable(getuid):
        raise _LoaderError("UNSAFE_LAYOUT", "The loader requires a POSIX user identity.")
    value = getuid()
    if type(value) is not int or value < 0:
        raise _LoaderError("UNSAFE_LAYOUT", "The loader POSIX user identity is invalid.")
    return value


def _is_digest(value: object) -> bool:
    return isinstance(value, str) and _DIGEST_PATTERN.fullmatch(value) is not None


def _is_request_id(value: object) -> bool:
    return isinstance(value, str) and _REQUEST_ID_PATTERN.fullmatch(value) is not None


_RUNTIME: _LoaderRuntime | None = None
_PENDING_RUNTIME: _LoaderRuntime | None = None
_PENDING_HANDLE: object | None = None
_PENDING_CONTEXT: tuple[Path, Mapping[str, object], Mapping[str, object]] | None = None
_SHUTDOWN_HANDLE: object | None = None


def _startup_failure_code(error: BaseException) -> str:
    if isinstance(error, _LoaderError) and error.code in _STARTUP_ERROR_CODES:
        return error.code
    if isinstance(error, _LoaderError):
        return "STARTUP_FAILED"
    return "INTERNAL_ERROR"


def _startup_internal_error_code(stage: str) -> str:
    if stage not in _STARTUP_INTERNAL_STAGES:
        return "INTERNAL_ERROR"
    return f"INTERNAL_ERROR_{stage}"


def _clear_pending_start() -> None:
    global _PENDING_RUNTIME, _PENDING_HANDLE, _PENDING_CONTEXT
    _PENDING_RUNTIME = None
    _PENDING_HANDLE = None
    _PENDING_CONTEXT = None


def setup_addon(_addon: object) -> None:
    """Validate synchronously, then queue endpoint startup to the ADS GUI thread."""

    global _RUNTIME, _PENDING_RUNTIME, _PENDING_HANDLE, _PENDING_CONTEXT
    if _RUNTIME is not None or _PENDING_RUNTIME is not None:
        raise RuntimeError("ADS Bridge loader is already running.")
    stage = "VERIFY_LOADER"
    config: dict[str, object] | None = None
    state: dict[str, object] | None = None
    startup_path: Path | None = None
    previous_startup: dict[str, object] | None = None
    previous_startup_loaded = False
    setup_thread_id: int | None = None
    try:
        config, state_path = _load_config_and_verify_loader()
        stage = "READ_ACTIVATION"
        state = _load_activation_state(state_path, config)
        startup_path = state_path.parent / "startup.json"
        stage = "READ_PREVIOUS_STARTUP"
        previous_startup = _load_startup_state(startup_path, config)
        previous_startup_loaded = True
        setup_thread_id = threading.get_ident()
        stage = "LOAD_RELEASE"
        package, release_runtime = _load_release(
            _client_root(),
            config,
            str(state["active_release_sha256"]),
            generation=_state_generation(state),
        )
        stage = "CREATE_RUNTIME"
        runtime = _LoaderRuntime(config, state, package, release_runtime, state_path)
        stage = "BUILD_STARTING_STATE"
        starting = _startup_state(
            config,
            state,
            phase="starting",
            setup_thread_id=setup_thread_id,
            gui_thread_id=None,
            error_code=None,
        )
        stage = "WRITE_STARTING_STATE"
        _save_startup_state(
            startup_path,
            config=config,
            expected=previous_startup,
            replacement=starting,
        )
        _PENDING_RUNTIME = runtime
        _PENDING_CONTEXT = (startup_path, MappingProxyType(dict(config)), MappingProxyType(dict(starting)))
        stage = "QUEUE_GUI_START"

        def start_on_gui_thread() -> None:
            global _RUNTIME
            if _PENDING_RUNTIME is not runtime:
                return
            failure: BaseException | None = None
            try:
                runtime.start()
                ready = _startup_state(
                    config,
                    state,
                    phase="ready",
                    setup_thread_id=setup_thread_id,
                    gui_thread_id=threading.get_ident(),
                    error_code=None,
                )
                _save_startup_state(
                    startup_path,
                    config=config,
                    expected=starting,
                    replacement=ready,
                )
            except BaseException as error:
                failure = error
            if failure is None:
                _RUNTIME = runtime
                _clear_pending_start()
                return
            with suppress(BaseException):
                runtime.stop()
            failed = _startup_state(
                config,
                state,
                phase="failed",
                setup_thread_id=setup_thread_id,
                gui_thread_id=threading.get_ident(),
                error_code=_startup_failure_code(failure),
            )
            with suppress(_LoaderError):
                _save_startup_state(
                    startup_path,
                    config=config,
                    expected=starting,
                    replacement=failed,
                )
            _clear_pending_start()

        try:
            _PENDING_HANDLE = runtime.queue_gui(start_on_gui_thread)
        except BaseException as error:
            failed = _startup_state(
                config,
                state,
                phase="failed",
                setup_thread_id=setup_thread_id,
                gui_thread_id=None,
                error_code="GUI_DISPATCH_UNAVAILABLE",
            )
            _clear_pending_start()
            _save_startup_state(
                startup_path,
                config=config,
                expected=starting,
                replacement=failed,
            )
            if isinstance(error, _LoaderError):
                raise error
            raise _LoaderError("GUI_DISPATCH_UNAVAILABLE", "Endpoint startup could not be queued.") from None
    except _LoaderError as error:
        _clear_pending_start()
        raise RuntimeError(f"ADS Bridge loader failed closed: {error.code}.") from None
    except BaseException:
        error_code = _startup_internal_error_code(stage)
        _clear_pending_start()
        if (
            config is not None
            and state is not None
            and startup_path is not None
            and previous_startup_loaded
            and setup_thread_id is not None
        ):
            with suppress(BaseException):
                failed = _startup_state(
                    config,
                    state,
                    phase="failed",
                    setup_thread_id=setup_thread_id,
                    gui_thread_id=None,
                    error_code=error_code,
                )
                _save_startup_state(
                    startup_path,
                    config=config,
                    expected=previous_startup,
                    replacement=failed,
                )
        raise RuntimeError(f"ADS Bridge loader failed closed: {error_code}.") from None


def shutdown_addon(_addon: object) -> None:
    """Cancel pending startup or queue exact endpoint shutdown to the GUI thread."""

    global _RUNTIME, _SHUTDOWN_HANDLE
    pending_handle = _PENDING_HANDLE
    pending_context = _PENDING_CONTEXT
    pending_runtime = _PENDING_RUNTIME
    if pending_handle is not None and pending_runtime is not None:
        cancel = getattr(pending_handle, "cancel", None)
        cancelled = bool(cancel()) if callable(cancel) else False
        if cancelled and pending_context is not None:
            startup_path, config, starting = pending_context
            failed = dict(starting)
            failed.update({"phase": "failed", "error_code": "STARTUP_CANCELLED"})
            with suppress(_LoaderError):
                _save_startup_state(
                    startup_path,
                    config=config,
                    expected=starting,
                    replacement=failed,
                )
            _clear_pending_start()
            return
    runtime = _RUNTIME
    if runtime is None:
        return
    _RUNTIME = None

    def stop_on_gui_thread() -> None:
        global _SHUTDOWN_HANDLE
        try:
            runtime.stop()
        finally:
            _SHUTDOWN_HANDLE = None

    try:
        _SHUTDOWN_HANDLE = runtime.queue_gui(stop_on_gui_thread)
    except BaseException:
        _RUNTIME = runtime
        raise RuntimeError("ADS Bridge loader failed closed: SHUTDOWN_FAILED.") from None


__all__ = ["LOADER_VERSION", "setup_addon", "shutdown_addon"]
