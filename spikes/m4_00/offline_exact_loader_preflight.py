"""Verify the frozen failed loader can be isolated without invoking setup."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType


def _load_probe(source: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("ads_bridge_m4_exact_loader_preflight", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("console trace probe module spec is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> None:
    """Load and discard the exact loader definitions without calling setup."""

    source = Path(__file__).with_name("console_startup_trace_probe.py").resolve()
    probe = _load_probe(source)
    loader = probe._load_exact_failed_loader()
    checks: dict[str, bool] = {}
    try:
        loader_content, _metadata = probe._read_exact_loader_source(probe.EXPECTED_LOADER_SOURCE)
        checks["exact_digest"] = hashlib.sha256(loader_content).hexdigest() == probe.EXPECTED_LOADER_SHA256
        checks["isolated_module_loaded"] = sys.modules.get(probe.ISOLATED_LOADER_MODULE_NAME) is loader
        checks["original_module_absent"] = "ads_bridge_loader" not in sys.modules
        checks["runtime_clear"] = all(
            getattr(loader, name, object()) is None for name in ("_RUNTIME", "_PENDING_RUNTIME", "_PENDING_HANDLE")
        )
    finally:
        probe._discard_isolated_loader(loader)
    checks["isolated_module_discarded"] = probe.ISOLATED_LOADER_MODULE_NAME not in sys.modules
    result = {
        "schema": "ads-bridge-m4-00-exact-loader-preflight/1",
        "ok": all(checks.values()),
        "checks": checks,
    }
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    if not result["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
