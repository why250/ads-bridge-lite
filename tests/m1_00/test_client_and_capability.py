"""Tests for the external M1-00 client and fail-closed capability gate."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from spikes.m1_00.capability import probe_qt_capability
from spikes.m1_00.client import (
    EndpointUnavailableError,
    M100Client,
    ResponseProtocolError,
)
from spikes.m1_00.protocol import PROTOCOL, encode_request


class M100ClientTests(unittest.TestCase):
    """Check local validation and stale endpoint classification."""

    def test_socket_path_must_be_absolute(self) -> None:
        with self.assertRaisesRegex(ValueError, "absolute Unix path"):
            M100Client("relative.sock")

    def test_absent_socket_is_endpoint_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            socket_path = str(Path(directory) / "absent.sock").replace("\\", "/")
            if not socket_path.startswith("/"):
                socket_path = "/" + socket_path
            with self.assertRaises(EndpointUnavailableError):
                M100Client(socket_path).call("probe", deadline_ms=5_000)

    def test_response_identity_is_strict(self) -> None:
        request, _ = encode_request("probe", deadline_ms=5_000)
        response = {
            "protocol": PROTOCOL,
            "request_id": "00000000-0000-0000-0000-000000000000",
            "operation": "probe",
            "ok": True,
            "status": "succeeded",
            "data": {},
            "error": None,
            "meta": {},
        }
        with self.assertRaisesRegex(ResponseProtocolError, "identity mismatch"):
            M100Client._validate_response(response, request)

    def test_capability_fails_closed_without_ads_gui_context(self) -> None:
        capability = probe_qt_capability()

        self.assertFalse(capability["available"])
        self.assertIsNone(capability["fallback"])
        self.assertIn(
            capability["reason"],
            {"pyside2_unavailable", "qt_application_unavailable", "caller_is_not_gui_thread"},
        )


if __name__ == "__main__":
    unittest.main()

