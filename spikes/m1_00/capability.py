"""Fail-closed capability gate for the M1-00 PySide2 endpoint."""

from __future__ import annotations

import threading
from typing import Any


def probe_qt_capability() -> dict[str, Any]:
    """Report whether the caller can safely create the Qt endpoint."""

    try:
        from PySide2.QtCore import QCoreApplication, QThread, Qt
        from PySide2.QtNetwork import QLocalServer
    except Exception as exc:
        return {
            "available": False,
            "backend": None,
            "fallback": None,
            "reason": "pyside2_unavailable",
            "exception_type": type(exc).__name__,
        }

    application = QCoreApplication.instance()
    if application is None:
        return {
            "available": False,
            "backend": None,
            "fallback": None,
            "reason": "qt_application_unavailable",
        }
    qt_thread_matches = QThread.currentThread() == application.thread()
    if not qt_thread_matches:
        return {
            "available": False,
            "backend": None,
            "fallback": None,
            "reason": "caller_is_not_gui_thread",
            "caller_thread_id": threading.get_ident(),
        }
    return {
        "available": True,
        "backend": "PySide2.QLocalServer+Qt.QueuedConnection",
        "fallback": None,
        "caller_thread_id": threading.get_ident(),
        "qt_thread_matches": True,
        "queued_connection_value": int(Qt.QueuedConnection),
        "user_access_option": bool(hasattr(QLocalServer, "UserAccessOption")),
    }


def start_qt_endpoint(socket_path: str) -> dict[str, Any]:
    """Start the endpoint only when the public Qt capability is available."""

    capability = probe_qt_capability()
    if not capability["available"]:
        return {"running": False, "capability": capability}
    from spikes.m1_00.qt_endpoint import start_endpoint

    status = start_endpoint(socket_path)
    status["capability"] = capability
    return status


__all__ = ["probe_qt_capability", "start_qt_endpoint"]

