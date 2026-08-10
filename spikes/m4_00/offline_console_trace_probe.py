"""Offline checks for the manually triggered M4-00 Console trace probe."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from types import ModuleType


def _load_probe(source: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("ads_bridge_m4_console_trace_probe_test", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("console trace probe module spec is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_loader(*, fail_before_queue: bool, active: bool = False) -> ModuleType:
    module = ModuleType("ads_bridge_loader")
    module.__file__ = "/synthetic/loader/ads_bridge_loader/__init__.py"
    module._RUNTIME = object() if active else None
    module._PENDING_RUNTIME = None
    module._PENDING_HANDLE = None

    class LoaderRuntime:
        def queue_gui(self, callback: object) -> object:
            return callback

    def setup_addon(_addon: object) -> None:
        if fail_before_queue:
            try:
                raise ValueError("synthetic hidden root cause")
            except ValueError:
                raise RuntimeError("ADS Bridge loader failed closed: INTERNAL_ERROR.") from None
        LoaderRuntime().queue_gui(lambda: None)

    module._LoaderRuntime = LoaderRuntime
    module.setup_addon = setup_addon
    return module


def main() -> None:
    """Exercise root-cause, sentinel, and refusal outcomes without ADS imports."""

    source = Path(__file__).with_name("console_startup_trace_probe.py").resolve()
    probe = _load_probe(source)
    original_loader_factory = probe._load_exact_failed_loader
    checks: dict[str, bool] = {}
    try:
        with tempfile.TemporaryDirectory(prefix="ads-bridge-m4-isolated-loader-") as temporary:
            isolated_source = Path(temporary) / "loader_probe.py"
            isolated_source.write_text("PROBE_VALUE = 7\n", encoding="utf-8")
            isolated = probe._load_isolated_loader(isolated_source)
            checks["isolated_source_loaded"] = (
                isolated.PROBE_VALUE == 7 and sys.modules.get(probe.ISOLATED_LOADER_MODULE_NAME) is isolated
            )
            probe._discard_isolated_loader(isolated)
            checks["isolated_source_discarded"] = probe.ISOLATED_LOADER_MODULE_NAME not in sys.modules

        failed_loader = _fake_loader(fail_before_queue=True)
        probe._load_exact_failed_loader = lambda: failed_loader
        failed = probe.run_probe()
        chain = failed["exception_chain"]
        checks["hidden_context_recovered"] = (
            failed["status"] == "startup_failure_reproduced"
            and failed["queue_boundary_reached"] is False
            and isinstance(chain, list)
            and any(record["exception_type"] == "ValueError" for record in chain)
            and failed_loader._LoaderRuntime.queue_gui.__name__ == "queue_gui"
        )

        queued_loader = _fake_loader(fail_before_queue=False)
        probe._load_exact_failed_loader = lambda: queued_loader
        queued = probe.run_probe()
        queued_chain = queued["exception_chain"]
        checks["queue_boundary_stopped"] = (
            queued["status"] == "prequeue_path_succeeded"
            and queued["queue_boundary_reached"] is True
            and queued["endpoint_queued"] is False
            and any(record["exception_type"] == "_StopBeforeEndpointQueue" for record in queued_chain)
            and queued_loader._LoaderRuntime.queue_gui.__name__ == "queue_gui"
        )

        active_loader = _fake_loader(fail_before_queue=False, active=True)
        probe._load_exact_failed_loader = lambda: active_loader
        try:
            probe.run_probe()
        except BaseException as error:
            checks["active_runtime_refused"] = type(error).__name__ == "_ProbeRefused"
        else:
            checks["active_runtime_refused"] = False
    finally:
        probe._load_exact_failed_loader = original_loader_factory

    result = {
        "schema": "ads-bridge-m4-00-offline-console-trace-probe/1",
        "ok": all(checks.values()),
        "checks": checks,
    }
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    if not result["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
