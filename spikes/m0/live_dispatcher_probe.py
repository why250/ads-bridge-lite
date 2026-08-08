"""Read-only live probe to be started from the ADS Python Console."""

from __future__ import annotations

import json
from pathlib import Path
import threading
from typing import Any

from .main_thread_dispatcher import DispatcherTaskError, MainThreadDispatcher


_PROBE_LOCK = threading.Lock()
_PROBE_THREAD: threading.Thread | None = None


def _probe_output_path() -> Path:
    return Path(__file__).with_name("live_dispatcher_probe_result.json")


def start_live_probe() -> dict[str, Any]:
    """Start a background probe while this function still runs on the GUI thread.

    The probe performs only pure-Python callbacks.  It does not import
    ``keysight.ads.de`` and does not read or modify any ADS design.
    """

    global _PROBE_THREAD
    with _PROBE_LOCK:
        if _PROBE_THREAD is not None and _PROBE_THREAD.is_alive():
            return {
                "started": False,
                "reason": "probe_already_running",
                "output_path": str(_probe_output_path()),
            }

        dispatcher = MainThreadDispatcher.from_ads()
        output_path = _probe_output_path()

        def worker() -> None:
            result: dict[str, Any] = {
                "probe": "ads-bridge-m0-main-thread-dispatcher",
                "dispatcher": dispatcher.probe(),
                "caller_thread_id": threading.get_ident(),
                "calls": [],
                "exception": None,
            }
            try:
                for sequence in range(3):
                    outcome = dispatcher.dispatch(
                        lambda sequence=sequence: {
                            "sequence": sequence,
                            "gui_thread_id": threading.get_ident(),
                            "value": sequence + 1,
                        },
                        deadline_ms=5_000,
                    )
                    result["calls"].append(
                        {
                            "value": outcome.value,
                            "queue_ms": outcome.queue_ms,
                            "execution_ms": outcome.execution_ms,
                        }
                    )

                def raise_probe_error() -> None:
                    raise ValueError("m0-dispatcher-probe")

                try:
                    dispatcher.dispatch(raise_probe_error, deadline_ms=5_000)
                except DispatcherTaskError as exc:
                    result["exception"] = {
                        "exception_type": exc.exception_type,
                        "safe_message": exc.safe_message,
                    }

                gui_ids = {
                    item["value"]["gui_thread_id"] for item in result["calls"]
                }
                result["checks"] = {
                    "three_values_returned": [
                        item["value"]["value"] for item in result["calls"]
                    ]
                    == [1, 2, 3],
                    "one_gui_thread": gui_ids == {dispatcher.gui_thread_id},
                    "caller_is_not_gui_thread": (
                        result["caller_thread_id"] != dispatcher.gui_thread_id
                    ),
                    "exception_marshaled": result["exception"]
                    == {
                        "exception_type": "ValueError",
                        "safe_message": "m0-dispatcher-probe",
                    },
                }
                result["ok"] = all(result["checks"].values())
            except BaseException as exc:
                result["ok"] = False
                result["probe_failure"] = {
                    "exception_type": type(exc).__name__,
                    "message": str(exc)[:2_048],
                }
            finally:
                try:
                    dispatcher.close(timeout=2.0)
                except BaseException as exc:
                    result["close_failure"] = {
                        "exception_type": type(exc).__name__,
                        "message": str(exc)[:2_048],
                    }
                    result["ok"] = False
                serialized = json.dumps(
                    result, ensure_ascii=False, indent=2, sort_keys=True
                )
                try:
                    temporary = output_path.with_suffix(".json.tmp")
                    temporary.write_text(serialized, encoding="utf-8")
                    temporary.replace(output_path)
                    result["result_file_written"] = True
                except OSError as exc:
                    # A read-only ic-transfer staging directory is expected in
                    # the M0 live test.  Console output remains the authoritative
                    # evidence and does not require widening directory access.
                    result["result_file_written"] = False
                    result["result_file_error"] = {
                        "exception_type": type(exc).__name__,
                        "message": str(exc)[:2_048],
                    }
                print(
                    "ADS_BRIDGE_M0_LIVE_PROBE_RESULT="
                    + json.dumps(result, ensure_ascii=False, sort_keys=True),
                    flush=True,
                )

        _PROBE_THREAD = threading.Thread(
            target=worker,
            name="ads-bridge-m0-live-probe",
            daemon=True,
        )
        _PROBE_THREAD.start()
        return {
            "started": True,
            "output_path": str(output_path),
            "worker_thread": _PROBE_THREAD.name,
        }


__all__ = ["start_live_probe"]
