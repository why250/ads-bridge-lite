"""External-process live acceptance probes for the M1-00 Qt endpoint."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from typing import Any

from spikes.m1_00.client import EndpointUnavailableError, M100Client


def _response_summary(response: dict[str, Any]) -> dict[str, Any]:
    error = response.get("error")
    data = response.get("data")
    return {
        "ok": response["ok"],
        "status": response["status"],
        "error_code": error.get("code") if isinstance(error, dict) else None,
        "execution_state": response["meta"]["execution_state"],
        "timing_ms": response["meta"]["timing_ms"],
        "slot_thread_id": response["meta"]["slot_thread_id"],
        "endpoint_gui_thread_id": response["meta"]["endpoint_gui_thread_id"],
        "qt_thread_matches": response["meta"]["qt_thread_matches"],
        "max_active_handlers": response["meta"]["max_active_handlers"],
        "window": data.get("current_window") if isinstance(data, dict) else None,
    }


def run_suite(socket_path: str) -> dict[str, Any]:
    """Run exception, deadline, recovery, and concurrency acceptance checks."""

    client = M100Client(socket_path)
    initial = client.call("probe", deadline_ms=5_000)
    intentional_error = client.call("probe.raise", deadline_ms=5_000)
    recovery = client.call("probe", deadline_ms=5_000)
    running_deadline = client.call(
        "probe.sleep",
        deadline_ms=100,
        payload={"sleep_ms": 200},
    )
    five_second = client.call("probe", deadline_ms=5_000)
    thirty_second = client.call("probe", deadline_ms=30_000)

    def concurrent_call(index: int) -> dict[str, Any]:
        response = M100Client(socket_path).call(
            "probe.sleep",
            deadline_ms=5_000,
            payload={"sleep_ms": 50},
        )
        return {"index": index, **_response_summary(response)}

    with ThreadPoolExecutor(max_workers=4) as pool:
        concurrent = list(pool.map(concurrent_call, range(4)))

    summaries = {
        "initial": _response_summary(initial),
        "intentional_error": _response_summary(intentional_error),
        "recovery": _response_summary(recovery),
        "running_deadline": _response_summary(running_deadline),
        "five_second": _response_summary(five_second),
        "thirty_second": _response_summary(thirty_second),
    }
    successful = [initial, recovery, five_second, thirty_second]
    gui_thread_ids = {
        item["meta"]["endpoint_gui_thread_id"]
        for item in successful
    } | {item["endpoint_gui_thread_id"] for item in concurrent}
    slot_thread_ids = {
        item["meta"]["slot_thread_id"]
        for item in successful
    } | {item["slot_thread_id"] for item in concurrent}
    checks = {
        "initial_probe_succeeded": initial["ok"],
        "queued_slot_is_gui_thread": len(gui_thread_ids) == 1 and slot_thread_ids == gui_thread_ids,
        "intentional_exception_typed": (
            not intentional_error["ok"]
            and intentional_error["error"]["code"] == "HANDLER_ERROR"
            and intentional_error["meta"]["execution_state"] == "failed"
        ),
        "request_after_exception_succeeded": recovery["ok"],
        "running_deadline_completion_unknown": (
            not running_deadline["ok"]
            and running_deadline["error"]["code"] == "DEADLINE_EXCEEDED"
            and running_deadline["meta"]["execution_state"] == "completion_unknown"
        ),
        "five_second_deadline_succeeded": five_second["ok"],
        "thirty_second_deadline_succeeded": thirty_second["ok"],
        "four_concurrent_callers_completed": len(concurrent) == 4 and all(item["ok"] for item in concurrent),
        "gui_handler_concurrency_is_one": all(item["max_active_handlers"] == 1 for item in concurrent),
        "qt_thread_matches": all(item["qt_thread_matches"] for item in concurrent)
        and all(item["meta"]["qt_thread_matches"] for item in successful),
    }
    return {
        "ok": all(checks.values()),
        "socket_path": socket_path,
        "checks": checks,
        "responses": summaries,
        "concurrent": concurrent,
    }


def run_single(socket_path: str) -> dict[str, Any]:
    """Return one window-aware fixed probe for manual GUI switching checks."""

    response = M100Client(socket_path).call("probe", deadline_ms=5_000)
    return {
        "ok": response["ok"],
        "socket_path": socket_path,
        "response": _response_summary(response),
        "data": response.get("data"),
    }


def run_stale_check(socket_path: str) -> dict[str, Any]:
    """Confirm an absent or stale ADS endpoint is recognized without fallback."""

    try:
        M100Client(socket_path).call("probe", deadline_ms=5_000)
    except EndpointUnavailableError:
        return {
            "ok": True,
            "socket_path": socket_path,
            "endpoint_unavailable": True,
            "fallback_used": False,
        }
    return {
        "ok": False,
        "socket_path": socket_path,
        "endpoint_unavailable": False,
        "fallback_used": False,
    }


def main() -> int:
    """Run the selected live probe and emit one structured result line."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("suite", "single", "stale"))
    parser.add_argument("--socket-path", required=True)
    arguments = parser.parse_args()
    if arguments.mode == "suite":
        result = run_suite(arguments.socket_path)
    elif arguments.mode == "single":
        result = run_single(arguments.socket_path)
    else:
        result = run_stale_check(arguments.socket_path)
    print(
        "ADS_BRIDGE_M1_00_RESULT="
        + json.dumps(result, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
        flush=True,
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

