"""Read-only R0-01 probe for ADS 2025 Interactive Python Console.

Run explicitly in the ADS process that will host the bridge.  This probe does
not open, switch, modify, or save a design.  It prints one JSON object for the
capability matrix and uses only the public AEL functions documented by ADS Help.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import threading
from pathlib import Path


def _public_names(value: object, *, limit: int = 128) -> list[str]:
    names: list[str] = []
    for name in sorted(dir(value)):
        if name.startswith("_"):
            continue
        names.append(name)
        if len(names) == limit:
            break
    return names


def _safe_text(value: object, *, limit: int = 1_024) -> str:
    try:
        text = str(value)
    except BaseException as exc:  # pragma: no cover - defensive host probe
        return f"<{type(exc).__name__} while rendering value>"
    return text[:limit]


def _ael_probe() -> dict[str, object]:
    try:
        from keysight.ads import ael
    except BaseException as exc:
        return {"available": False, "exception_type": type(exc).__name__, "exception": _safe_text(exc)}

    result: dict[str, object] = {
        "available": True,
        "public_names": _public_names(ael),
        "source_api": "ael.call.execute/ael.call.evaluate",
        "context": "CmdOp",
    }
    try:
        named_call_result = ael.call.strcat("r0-ael-", "named-call")
        result["named_call"] = {
            "completed": named_call_result == "r0-ael-named-call",
            "result": _safe_text(named_call_result),
        }
    except BaseException as exc:
        result["named_call"] = {"exception_type": type(exc).__name__, "exception": _safe_text(exc)}

    try:
        valid_syntax = ael.call.check_syntax('strcat("r0-ael-", "syntax");')
        invalid_syntax = ael.call.check_syntax("3 +;")
        result["syntax_check"] = {"valid_accepted": valid_syntax == 1, "invalid_rejected": invalid_syntax == 0}
    except BaseException as exc:
        result["syntax_check"] = {"exception_type": type(exc).__name__, "exception": _safe_text(exc)}

    try:
        expression_result = ael.call.evaluate("3 * 8", "CmdOp")
        program_result = ael.call.execute('strcat("r0-ael-", "execute");', "CmdOp")
        result["source_execution"] = {
            "completed": expression_result == 24 and program_result is None,
            "evaluate_result": expression_result,
            "execute_result_is_none": program_result is None,
        }
    except BaseException as exc:
        result["source_execution"] = {"exception_type": type(exc).__name__, "exception": _safe_text(exc)}

    stdout = io.StringIO()
    stderr = io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            ael.call.execute(
                'fputs(stdout, "r0-ael-stdout"); fputs(stderr, "r0-ael-stderr");',
                "CmdOp",
            )
        result["python_stream_capture"] = {"stdout": stdout.getvalue(), "stderr": stderr.getvalue()}
    except BaseException as exc:
        result["python_stream_capture"] = {
            "stdout": stdout.getvalue(),
            "stderr": stderr.getvalue(),
            "exception_type": type(exc).__name__,
            "exception": _safe_text(exc),
        }
    return result


def _python_execution_probe() -> dict[str, object]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    namespace: dict[str, object] = {}
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        exec(
            "print('r0-python-stdout'); import sys; print('r0-python-stderr', file=sys.stderr); result = 6 * 7",
            namespace,
        )
    result: dict[str, object] = {
        "exec_completed": namespace.get("result") == 42,
        "stdout": stdout.getvalue(),
        "stderr": stderr.getvalue(),
    }
    try:
        exec("raise RuntimeError('r0-python-exception')", {})
    except BaseException as exc:
        result["exception_type"] = type(exc).__name__
        result["exception"] = _safe_text(exc)
    return result


def _de_probe() -> dict[str, object]:
    try:
        import keysight.ads.de as de
    except BaseException as exc:
        return {"available": False, "exception_type": type(exc).__name__, "exception": _safe_text(exc)}

    result: dict[str, object] = {"available": True, "public_names": _public_names(de)}
    for name in ("is_pde_app", "workspace_is_open"):
        member = getattr(de, name, None)
        if not callable(member):
            result[name] = "unavailable"
            continue
        try:
            result[name] = member()
        except BaseException as exc:
            result[name] = {"exception_type": type(exc).__name__, "exception": _safe_text(exc)}
    active_workspace = getattr(de, "active_workspace", None)
    if callable(active_workspace):
        try:
            workspace = active_workspace()
            result["active_workspace_path"] = _safe_text(getattr(workspace, "path", None))
        except BaseException as exc:
            result["active_workspace_path"] = {
                "exception_type": type(exc).__name__,
                "exception": _safe_text(exc),
            }
    return result


def run_probe() -> dict[str, object]:
    """Return JSON-compatible, read-only evidence for the R0 capability matrix."""

    ael_result = _ael_probe()
    source_execution = ael_result.get("source_execution")
    return {
        "probe": "ads-bridge-r0-01/1",
        "ads_install_name": Path(os.environ.get("HPEESOF_DIR", "")).name or None,
        "python_version": sys.version.split()[0],
        "thread_id": threading.get_ident(),
        "de": _de_probe(),
        "python_execution": _python_execution_probe(),
        "ael": ael_result,
        "ael_source_execution_proven": isinstance(source_execution, dict) and source_execution.get("completed") is True,
        "note": "The probe uses documented AEL functions only and does not open, modify, or save a design.",
    }


if __name__ == "__main__":
    print(json.dumps(run_probe(), ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True))
