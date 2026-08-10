"""Run one manually approved ADS Console trace without allowing endpoint startup.

This probe is intentionally tied to the exact loader that produced the third
M4-00 fresh-start failure. It temporarily replaces the in-memory queue method
with a sentinel, invokes the installed loader's real setup path, restores the
method, and prints the otherwise suppressed exception context chain.

The loader may atomically replace ``runtime/startup.json`` with a bounded
``failed`` state. The probe does not modify activation, Addon XML, releases,
designs, workspaces, or simulation data, and it never queues an endpoint.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import stat
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Final

EXPECTED_LOADER_SHA256: Final = "7f079f03aaa9c0ee3538947a861c2eda99da2c11881cf9ff1ff3e6ef44e16bca"
EXPECTED_LOADER_SOURCE: Final = Path(
    "/home/userone/.local/share/ads-bridge/profiles/default-8cfaacbbf96a/clients/"
    "codex-m400-live/loader/ads_bridge_loader/__init__.py"
)
ISOLATED_LOADER_MODULE_NAME: Final = "_ads_bridge_loader_m4_00_console_trace"
RESULT_PREFIX: Final = "ADS_BRIDGE_M4_00_CONSOLE_TRACE_RESULT="
RESULT_SCHEMA: Final = "ads-bridge-m4-00-console-trace/1"
MAX_EXCEPTION_CONTEXTS: Final = 16
MAX_EXCEPTION_MESSAGE_CHARS: Final = 4_096
MAX_TRACEBACK_CHARS: Final = 128 * 1_024


class _StopBeforeEndpointQueue(RuntimeError):
    """Unique sentinel proving the installed loader reached its queue boundary."""


class _ProbeRefused(RuntimeError):
    """Refuse to invoke setup when the exact safe preconditions do not hold."""


def _read_exact_loader_source(path: Path) -> tuple[bytes, os.stat_result]:
    """Read one owner-only loader source without following a replacement link."""

    getuid = getattr(os, "getuid", None)
    if not callable(getuid):
        raise _ProbeRefused("POSIX user identity is unavailable")
    try:
        metadata = path.lstat()
    except OSError as error:
        raise _ProbeRefused("installed loader source is unavailable") from error
    if (
        not stat.S_ISREG(metadata.st_mode)
        or path.is_symlink()
        or metadata.st_uid != getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o600
        or metadata.st_nlink != 1
    ):
        raise _ProbeRefused("installed loader source metadata is unsafe")

    descriptor: int | None = None
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        opened = os.fstat(descriptor)
        if (
            opened.st_dev != metadata.st_dev
            or opened.st_ino != metadata.st_ino
            or opened.st_size != metadata.st_size
            or not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
        ):
            raise _ProbeRefused("installed loader source changed while opening")
        content = bytearray()
        while chunk := os.read(descriptor, 64 * 1_024):
            content.extend(chunk)
            if len(content) > 1 * 1_024 * 1_024:
                raise _ProbeRefused("installed loader source exceeds the probe limit")
    except _ProbeRefused:
        raise
    except OSError as error:
        raise _ProbeRefused("installed loader source could not be read") from error
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if len(content) != metadata.st_size:
        raise _ProbeRefused("installed loader source changed while reading")
    return bytes(content), metadata


def _load_isolated_loader(path: Path) -> ModuleType:
    """Load one verified source under a probe-only module name without bytecode."""

    if ISOLATED_LOADER_MODULE_NAME in sys.modules:
        raise _ProbeRefused("isolated loader module name is already occupied")
    spec = importlib.util.spec_from_file_location(
        ISOLATED_LOADER_MODULE_NAME,
        path,
        submodule_search_locations=[str(path.parent)],
    )
    if spec is None or spec.loader is None:
        raise _ProbeRefused("installed loader module spec is unavailable")
    loader = importlib.util.module_from_spec(spec)
    saved_dont_write_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.modules[ISOLATED_LOADER_MODULE_NAME] = loader
    try:
        spec.loader.exec_module(loader)
    except BaseException:
        sys.modules.pop(ISOLATED_LOADER_MODULE_NAME, None)
        raise
    finally:
        sys.dont_write_bytecode = saved_dont_write_bytecode
    return loader


def _discard_isolated_loader(loader: ModuleType) -> None:
    """Remove only the exact probe-loaded module object."""

    current = sys.modules.get(ISOLATED_LOADER_MODULE_NAME)
    if current is None:
        return
    if current is not loader:
        raise _ProbeRefused("isolated loader module identity changed during probe")
    del sys.modules[ISOLATED_LOADER_MODULE_NAME]


def _load_exact_failed_loader() -> ModuleType:
    """Load the exact failed loader from its frozen path or refuse before setup."""

    path = EXPECTED_LOADER_SOURCE
    if path.name != "__init__.py" or path.parent.name != "ads_bridge_loader" or path.parent.parent.name != "loader":
        raise _ProbeRefused("installed loader module path shape is unexpected")
    content, _metadata = _read_exact_loader_source(path)
    if hashlib.sha256(content).hexdigest() != EXPECTED_LOADER_SHA256:
        raise _ProbeRefused("installed loader source digest is not the third-failure loader")
    return _load_isolated_loader(path)


def _require_clear_runtime(loader: ModuleType, *, when: str) -> None:
    """Require that setup did not leave a live or pending runtime behind."""

    names = ("_RUNTIME", "_PENDING_RUNTIME", "_PENDING_HANDLE")
    if any(not hasattr(loader, name) or getattr(loader, name) is not None for name in names):
        raise _ProbeRefused(f"loader runtime is not clear {when}")


def _exception_contexts(error: BaseException) -> tuple[list[dict[str, object]], list[BaseException]]:
    """Render the explicit context chain ignored by ``raise ... from None``."""

    records: list[dict[str, object]] = []
    errors: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and len(records) < MAX_EXCEPTION_CONTEXTS and id(current) not in seen:
        seen.add(id(current))
        errors.append(current)
        rendered = "".join(traceback.format_exception(type(current), current, current.__traceback__, chain=False))
        records.append(
            {
                "index": len(records),
                "exception_type": type(current).__name__,
                "message": str(current)[:MAX_EXCEPTION_MESSAGE_CHARS],
                "traceback": rendered[:MAX_TRACEBACK_CHARS],
                "suppressed_context": bool(current.__suppress_context__),
            }
        )
        current = current.__context__
    if current is not None:
        records.append(
            {
                "index": len(records),
                "exception_type": "TRUNCATED",
                "message": "exception context chain exceeded the fixed probe limit",
                "traceback": "",
                "suppressed_context": False,
            }
        )
    return records, errors


def run_probe() -> dict[str, object]:
    """Run the exact pre-queue path and return a JSON-safe diagnostic record."""

    loader = _load_exact_failed_loader()
    try:
        _require_clear_runtime(loader, when="before probe")
        runtime_type = getattr(loader, "_LoaderRuntime", None)
        setup_addon = getattr(loader, "setup_addon", None)
        if not isinstance(runtime_type, type) or not callable(setup_addon):
            raise _ProbeRefused("installed loader diagnostic surface is unavailable")
        original_queue = getattr(runtime_type, "queue_gui", None)
        if not callable(original_queue):
            raise _ProbeRefused("installed loader queue boundary is unavailable")

        queue_boundary_reached = False

        def stop_before_endpoint_queue(_runtime: object, callback: Callable[[], None]) -> object:
            nonlocal queue_boundary_reached
            if not callable(callback):
                raise _ProbeRefused("installed loader supplied a non-callable GUI callback")
            queue_boundary_reached = True
            raise _StopBeforeEndpointQueue("M4-00 probe stopped before endpoint queue")

        caught: BaseException | None = None
        runtime_type.queue_gui = stop_before_endpoint_queue
        try:
            setup_addon(None)
        except BaseException as error:
            caught = error
        finally:
            runtime_type.queue_gui = original_queue

        if caught is None:
            raise _ProbeRefused("installed loader returned without reaching the protected queue boundary")
        _require_clear_runtime(loader, when="after probe")
        exception_chain, errors = _exception_contexts(caught)
        sentinel_observed = any(isinstance(error, _StopBeforeEndpointQueue) for error in errors)
        if queue_boundary_reached != sentinel_observed:
            raise _ProbeRefused("probe queue sentinel identity is inconsistent")
        return {
            "schema": RESULT_SCHEMA,
            "status": "prequeue_path_succeeded" if sentinel_observed else "startup_failure_reproduced",
            "loader_sha256": EXPECTED_LOADER_SHA256,
            "queue_boundary_reached": queue_boundary_reached,
            "endpoint_queued": False,
            "runtime_clear_after": True,
            "exception_chain": exception_chain,
        }
    finally:
        _discard_isolated_loader(loader)


def main() -> None:
    """Print one prefixed canonical JSON result for copying from ADS Console."""

    try:
        result = run_probe()
    except BaseException as error:
        exception_chain, _errors = _exception_contexts(error)
        result = {
            "schema": RESULT_SCHEMA,
            "status": "probe_refused_or_failed",
            "loader_sha256": EXPECTED_LOADER_SHA256,
            "queue_boundary_reached": False,
            "endpoint_queued": False,
            "runtime_clear_after": None,
            "exception_chain": exception_chain,
        }
    print(RESULT_PREFIX + json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))


if __name__ == "__main__":
    main()
