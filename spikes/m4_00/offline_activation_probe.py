"""Linux-only isolated import, activation, rollback, and concurrency probe."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
from pathlib import Path
from types import ModuleType, SimpleNamespace

EXPECTED_OPERATIONS = (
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


def _canonical(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()


def _deployment_json(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _file_record(path: str, content: bytes) -> dict[str, object]:
    return {"mode": "0600", "path": path, "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content)}


def _private_tree(root: Path) -> None:
    for path in sorted(root.rglob("*")):
        os.chmod(path, 0o700 if path.is_dir() else 0o600)


def _load_module(source: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "ads_bridge_loader_activation_probe",
        source,
        submodule_search_locations=[str(source.parent)],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("loader activation probe spec is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


def _release_source(marker: str, *, session_error: bool) -> dict[str, bytes]:
    session_outcome = (
        'BridgeError.from_code("ADS_API_ERROR", "synthetic candidate error")'
        if session_error
        else '{"marker": MARKER, "operation": request.operation}'
    )
    init_source = f"""from types import MappingProxyType, SimpleNamespace

PROTOCOL = "ads-bridge/1"
RELEASE_RUNTIME_SCHEMA = "ads-bridge-release-runtime/1"
MARKER = {marker!r}


class BridgeError:
    def __init__(self, code, message, layer="ads", retryable=False, details=None):
        self.code = code
        self.message = message
        self.layer = layer
        self.retryable = retryable
        self.details = {{}} if details is None else dict(details)

    @classmethod
    def from_code(cls, code, message, **_keyword):
        return cls(code, message)

    @classmethod
    def from_dict(cls, value):
        return cls(value["code"], value["message"], value["layer"], value["retryable"], value["details"])

    def to_dict(self):
        return {{"layer": self.layer, "code": self.code, "message": self.message, "retryable": self.retryable, "details": dict(self.details)}}


class _Registry:
    names = {EXPECTED_OPERATIONS!r}


DEFAULT_OPERATION_REGISTRY = _Registry()


class DispatcherCapability:
    def __init__(self, **keyword):
        self.keyword = keyword


class CapabilityReport:
    @classmethod
    def from_registry(cls, **keyword):
        return cls()

    def to_dict(self):
        return {{"marker": MARKER}}


def _success(request):
    return {{"marker": MARKER, "operation": request.operation}}


def _session(request):
    return {session_outcome}


def create_ads2025_runtime(context):
    handlers = {{
        "health": _success,
        "session.inspect": _session,
        "catalog.list": _success,
        "schematic.inspect_active": _success,
        "schematic.inspect": _success,
    }}
    return SimpleNamespace(handlers=MappingProxyType(handlers), runtime_identity=dict(context))


def probe_qt_capability():
    return {{"available": True}}


class _QueuedGuiCallback:
    def __init__(self, callback):
        self.callback = callback
        self.cancelled = False

    def cancel(self):
        if self.cancelled:
            return False
        self.cancelled = True
        return True

    def deliver(self):
        if not self.cancelled:
            self.callback()


def queue_gui_callback(callback):
    return _QueuedGuiCallback(callback)


_ENDPOINT = {{"running": False, "handlers": {{}}, "identity": None, "pending": 0}}


def start_addon(_socket_path, handlers, *, runtime_identity=None):
    _ENDPOINT.update(running=True, handlers=dict(handlers), identity=dict(runtime_identity or {{}}))
    return {{"running": True}}


def replace_addon_handlers(handlers, *, runtime_identity, from_current_handler=True):
    if not _ENDPOINT["running"] or not from_current_handler or _ENDPOINT["pending"]:
        raise RuntimeError("synthetic endpoint is not quiescent")
    _ENDPOINT.update(handlers=dict(handlers), identity=dict(runtime_identity))


def addon_status():
    return {{
        "running": _ENDPOINT["running"],
        "pending_request_count": _ENDPOINT["pending"],
        "dispatcher": {{"active_handlers": 1}},
    }}


def stop_addon():
    _ENDPOINT.update(running=False, handlers={{}}, identity=None)
    return {{"running": False}}
""".encode()
    return {
        "__init__.py": init_source,
        "_version.py": b'__version__ = "probe"\n',
        "addon.py": b"# fixed probe stub\n",
        "operations.py": b"# fixed probe stub\n",
        "protocol.py": b"# fixed probe stub\n",
        "runtime.py": b"# fixed probe stub\n",
        "py.typed": b"\n",
    }


def _write_release(
    releases_root: Path,
    *,
    profile_scope: str,
    client_id: str,
    marker: str,
    session_error: bool,
) -> tuple[str, Path]:
    files = _release_source(marker, session_error=session_error)
    records = [_file_record(f"ads_bridge/{name}", files[name]) for name in sorted(files)]
    digest = hashlib.sha256(_deployment_json({"schema": "ads-bridge-file-set/1", "files": records})).hexdigest()
    release_id = f"sha256-{digest[:24]}"
    release_root = releases_root / release_id
    package_root = release_root / "ads_bridge"
    package_root.mkdir(parents=True, mode=0o700)
    for name, content in files.items():
        (package_root / name).write_bytes(content)
    manifest = {
        "schema": "ads-bridge-deployment/1",
        "bundle_sha256": digest,
        "client_id": client_id,
        "profile_scope": profile_scope,
        "release_id": release_id,
        "files": records,
    }
    (release_root / "manifest.json").write_bytes(_deployment_json(manifest))
    _private_tree(release_root)
    return digest, release_root


def _request(operation: str, *, release: str | None = None, expected: str | None = None, suffix: int = 1) -> object:
    payload = {} if release is None else {"release_sha256": release, "expected_current_release": expected}
    return SimpleNamespace(
        operation=operation,
        payload=payload,
        request_id=f"11111111-2222-4333-8444-{suffix:012d}",
    )


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: offline_activation_probe.py LOADER_TEMPLATE")
    loader_template = Path(sys.argv[1])
    if not loader_template.is_absolute() or not loader_template.is_file():
        raise SystemExit("loader template is unavailable")

    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="ads-bridge-m4-activation-") as temporary:
        remote_root = Path(temporary) / "remote"
        profile_scope = "default-8cfaacbbf96a"
        client_id = "activation-probe"
        client_root = remote_root / "profiles" / profile_scope / "clients" / client_id
        releases_root = client_root / "releases"
        releases_root.mkdir(parents=True, mode=0o700)
        release_a, _root_a = _write_release(
            releases_root,
            profile_scope=profile_scope,
            client_id=client_id,
            marker="a",
            session_error=False,
        )
        release_b, _root_b = _write_release(
            releases_root,
            profile_scope=profile_scope,
            client_id=client_id,
            marker="b",
            session_error=True,
        )
        release_c, _root_c = _write_release(
            releases_root,
            profile_scope=profile_scope,
            client_id=client_id,
            marker="c",
            session_error=False,
        )
        loader_root = client_root / "loader"
        loader_package = loader_root / "ads_bridge_loader"
        runtime_root = client_root / "runtime"
        loader_package.mkdir(parents=True, mode=0o700)
        runtime_root.mkdir(mode=0o700)
        loader_source = loader_template.read_bytes()
        loader_init = loader_package / "__init__.py"
        loader_init.write_bytes(loader_source)
        socket_scope = hashlib.sha256(
            b"ads-bridge-loader-socket\0" + profile_scope.encode() + b"\0" + client_id.encode()
        ).hexdigest()[:16]
        socket_path = remote_root / "sockets" / socket_scope / "endpoint.sock"
        socket_path.parent.mkdir(parents=True, mode=0o700)
        config = {
            "schema": "ads-bridge-loader-config/1",
            "loader_version": "1",
            "profile_scope": profile_scope,
            "client_id": client_id,
            "socket_path": str(socket_path),
        }
        config_bytes = _canonical(config)
        (loader_package / "config.json").write_bytes(config_bytes)
        loader_manifest = {
            "schema": "ads-bridge-loader-manifest/1",
            "loader_version": "1",
            "profile_scope": profile_scope,
            "client_id": client_id,
            "files": [
                {**_file_record("ads_bridge_loader/__init__.py", loader_source), "mode": 0o600},
                {**_file_record("ads_bridge_loader/config.json", config_bytes), "mode": 0o600},
            ],
        }
        (loader_root / "manifest.json").write_bytes(_canonical(loader_manifest))
        state = {
            "schema": "ads-bridge-activation-state/1",
            "loader_version": "1",
            "profile_scope": profile_scope,
            "client_id": client_id,
            "generation": 1,
            "active_release_sha256": release_a,
            "previous_release_sha256": None,
            "last_request_id": None,
        }
        state_path = runtime_root / "activation.json"
        state_path.write_bytes(_canonical(state))
        _private_tree(remote_root)
        os.chmod(loader_package, 0o500)

        loader = _load_module(loader_init)
        live_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        live_socket.bind(str(socket_path))
        os.chmod(socket_path, 0o600)
        live_socket.listen(1)
        try:
            loader._prepare_socket_path(socket_path)
        except loader._LoaderError as error:
            checks["live_socket_preserved"] = error.code == "ENDPOINT_IN_USE" and socket_path.exists()
        finally:
            live_socket.close()
        loader.setup_addon(None)
        pending_start = loader._PENDING_HANDLE
        if pending_start is None:
            raise RuntimeError("loader startup was not queued")
        pending_start.deliver()
        checks["stale_socket_recovered"] = not socket_path.exists()
        startup_path = runtime_root / "startup.json"
        startup = json.loads(startup_path.read_bytes())
        checks["queued_startup_ready"] = (
            startup["phase"] == "ready" and startup["error_code"] is None and startup["gui_thread_id"] is not None
        )
        runtime = loader._RUNTIME
        checks["fresh_start_a"] = (
            runtime is not None and runtime.active_release == release_a and runtime.generation == 1
        )
        if runtime is None:
            raise RuntimeError("loader runtime was not published")

        original_status = runtime._endpoint_status
        runtime._endpoint_status = lambda: {"pending_request_count": 1, "dispatcher": {"active_handlers": 1}}
        busy = runtime._handlers["runtime.activate"](
            _request("runtime.activate", release=release_b, expected=release_a, suffix=2)
        )
        checks["busy_preserves_a"] = (
            getattr(busy, "code", None) == "ACTIVATION_BUSY" and runtime.active_release == release_a
        )
        runtime._endpoint_status = original_status

        original_save = loader._save_activation_state

        def fail_save(*_argument: object, **_keyword: object) -> None:
            raise loader._LoaderError("ACTIVATION_FAILED", "synthetic state failure")

        loader._save_activation_state = fail_save
        failed = runtime._handlers["runtime.activate"](
            _request("runtime.activate", release=release_b, expected=release_a, suffix=3)
        )
        checks["commit_failure_restores_a"] = (
            getattr(failed, "code", None) == "ACTIVATION_FAILED"
            and runtime.active_release == release_a
            and runtime._handlers["health"](_request("health"))["marker"] == "a"
        )
        loader._save_activation_state = original_save

        activated = runtime._handlers["runtime.activate"](
            _request("runtime.activate", release=release_b, expected=release_a, suffix=4)
        )
        checks["activate_b"] = (
            activated["changed"] is True and runtime.active_release == release_b and runtime.generation == 2
        )
        adapted = runtime._handlers["session.inspect"](_request("session.inspect", suffix=5))
        checks["candidate_error_adapted"] = (
            isinstance(adapted, runtime._host_package.BridgeError) and adapted.code == "ADS_API_ERROR"
        )
        stale = runtime._handlers["runtime.activate"](
            _request("runtime.activate", release=release_c, expected=release_a, suffix=6)
        )
        checks["stale_expected_rejected"] = (
            getattr(stale, "code", None) == "ACTIVATION_CONFLICT" and runtime.active_release == release_b
        )
        rolled_back = runtime._handlers["runtime.rollback"](
            _request("runtime.rollback", release=release_a, expected=release_b, suffix=7)
        )
        checks["rollback_a"] = (
            rolled_back["changed"] is True
            and runtime.active_release == release_a
            and runtime.previous_release == release_b
            and runtime.generation == 3
        )

        barrier = threading.Barrier(3)
        outcomes: list[object] = []

        def activate(target: str, suffix: int) -> None:
            barrier.wait()
            outcomes.append(
                runtime._handlers["runtime.activate"](
                    _request("runtime.activate", release=target, expected=release_a, suffix=suffix)
                )
            )

        first = threading.Thread(target=activate, args=(release_b, 8))
        second = threading.Thread(target=activate, args=(release_c, 9))
        first.start()
        second.start()
        barrier.wait()
        first.join()
        second.join()
        changed_count = sum(isinstance(outcome, dict) and outcome.get("changed") is True for outcome in outcomes)
        conflict_count = sum(getattr(outcome, "code", None) == "ACTIVATION_CONFLICT" for outcome in outcomes)
        checks["concurrent_cas_single_winner"] = (
            changed_count == 1
            and conflict_count == 1
            and runtime.active_release in {release_b, release_c}
            and runtime.generation == 4
        )
        persisted = json.loads(state_path.read_bytes())
        checks["persisted_matches_active"] = (
            persisted["active_release_sha256"] == runtime.active_release and persisted["generation"] == 4
        )
        loader.shutdown_addon(None)
        pending_stop = loader._SHUTDOWN_HANDLE
        if pending_stop is None:
            raise RuntimeError("loader shutdown was not queued")
        pending_stop.deliver()
        checks["clean_shutdown"] = loader._RUNTIME is None and loader._SHUTDOWN_HANDLE is None
        loader.setup_addon(None)
        cancelled_start = loader._PENDING_HANDLE
        if cancelled_start is None:
            raise RuntimeError("second loader startup was not queued")
        loader.shutdown_addon(None)
        cancelled_start.deliver()
        cancelled_state = json.loads(startup_path.read_bytes())
        checks["pending_start_cancelled"] = (
            loader._RUNTIME is None
            and loader._PENDING_HANDLE is None
            and cancelled_state["phase"] == "failed"
            and cancelled_state["error_code"] == "STARTUP_CANCELLED"
        )
        original_load_release = loader._load_release

        def fail_release_load(*_argument: object, **_keyword: object) -> None:
            raise ValueError("synthetic secret detail")

        loader._load_release = fail_release_load
        try:
            loader.setup_addon(None)
        except RuntimeError as error:
            internal_stage = json.loads(startup_path.read_bytes())
            checks["internal_stage_recorded"] = (
                str(error) == "ADS Bridge loader failed closed: INTERNAL_ERROR_LOAD_RELEASE."
                and internal_stage["phase"] == "failed"
                and internal_stage["error_code"] == "INTERNAL_ERROR_LOAD_RELEASE"
                and "secret" not in json.dumps(internal_stage, sort_keys=True)
            )
        finally:
            loader._load_release = original_load_release
        tampered_state = dict(cancelled_state)
        tampered_state["error_code"] = "UNKNOWN"
        startup_path.write_bytes(_canonical(tampered_state))
        try:
            loader.setup_addon(None)
        except RuntimeError as error:
            checks["tampered_startup_rejected"] = "INVALID_STATE" in str(error) and loader._RUNTIME is None
        checks["no_pycache"] = not any(
            path.name == "__pycache__" or path.suffix in {".pyc", ".pyo"} for path in remote_root.rglob("*")
        )

    required = {
        "fresh_start_a",
        "live_socket_preserved",
        "stale_socket_recovered",
        "queued_startup_ready",
        "busy_preserves_a",
        "commit_failure_restores_a",
        "activate_b",
        "candidate_error_adapted",
        "stale_expected_rejected",
        "rollback_a",
        "concurrent_cas_single_winner",
        "persisted_matches_active",
        "clean_shutdown",
        "pending_start_cancelled",
        "internal_stage_recorded",
        "tampered_startup_rejected",
        "no_pycache",
    }
    result = {"ok": set(checks) == required and all(checks.values()), "checks": checks}
    print("ADS_BRIDGE_M4_00_OFFLINE_ACTIVATION_PROBE=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
    if not result["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
