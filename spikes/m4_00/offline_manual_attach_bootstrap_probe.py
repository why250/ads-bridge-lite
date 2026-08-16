"""Verify the fixed manual attach bootstrap without importing ADS or starting Qt."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = PROJECT_ROOT / "spikes" / "m4_00" / "manual_attach_bootstrap.py"


def main() -> int:
    source = BOOTSTRAP.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(BOOTSTRAP))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    imported = {
        alias.name
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == "ads_bridge"
        for alias in node.names
    }
    module_imports = {alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names}
    checks = {
        "exact_public_import": imported == {"manual_attach_readonly"},
        "one_attach_call": sum(
            isinstance(call.func, ast.Name) and call.func.id == "manual_attach_readonly" for call in calls
        )
        == 1,
        "no_exec_eval_compile": not any(
            isinstance(call.func, ast.Name) and call.func.id in {"exec", "eval", "compile"} for call in calls
        ),
        "bytecode_disabled_before_import": source.index("sys.dont_write_bytecode = True")
        < source.index("from ads_bridge import manual_attach_readonly"),
        "fixed_release": source.count("sha256-1a4dea4c4515ab93aa4ef990") == 1,
        "loaded_release_checked": "ads_bridge" in module_imports
        and source.count("loaded_package != expected_package") == 1,
        "fixed_socket": source.count("/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock") == 1,
        "bounded_result_marker": source.count("ADS_BRIDGE_MANUAL_ATTACH_RESULT=") == 1,
    }
    for name, passed in checks.items():
        print(f"{name}: {'PASS' if passed else 'FAIL'}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
