"""Unit tests for the disposable M1-00 bounded protocol."""

from __future__ import annotations

import json
import unittest
from uuid import uuid4

from spikes.m1_00.protocol import (
    MAX_REQUEST_BYTES,
    PROTOCOL,
    ProtocolError,
    decode_request,
    encode_request,
    encode_response,
    error_response,
    success_response,
)


class M100ProtocolTests(unittest.TestCase):
    """Validate strict request framing and typed response helpers."""

    def _request_value(self, **overrides: object) -> dict[str, object]:
        value: dict[str, object] = {
            "protocol": PROTOCOL,
            "request_id": str(uuid4()),
            "operation": "probe",
            "deadline_ms": 5_000,
            "payload": {},
        }
        value.update(overrides)
        return value

    def _decode_value(self, value: dict[str, object]) -> object:
        raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
        return decode_request(raw)

    def test_probe_request_round_trip(self) -> None:
        request, frame = encode_request("probe", deadline_ms=5_000)

        self.assertTrue(frame.endswith(b"\n"))
        self.assertEqual(decode_request(frame[:-1]), request)

    def test_sleep_request_accepts_only_bounded_integer(self) -> None:
        request, _ = encode_request(
            "probe.sleep",
            deadline_ms=5_000,
            payload={"sleep_ms": 200},
        )

        self.assertEqual(request.payload, {"sleep_ms": 200})
        for invalid in (0, 251, True, 1.5, "10"):
            with self.subTest(invalid=invalid), self.assertRaises(ProtocolError):
                self._decode_value(
                    self._request_value(
                        operation="probe.sleep",
                        payload={"sleep_ms": invalid},
                    )
                )

    def test_unknown_and_payload_bearing_operations_are_rejected(self) -> None:
        with self.assertRaisesRegex(ProtocolError, "fixed M1-00 registry"):
            self._decode_value(self._request_value(operation="raw.python"))
        with self.assertRaisesRegex(ProtocolError, "does not accept payload"):
            self._decode_value(self._request_value(payload={"unexpected": True}))

    def test_deadline_range_rejects_bool_and_out_of_range_values(self) -> None:
        for invalid in (True, 99, 30_001, 1.5, "5000"):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ProtocolError, "deadline_ms"):
                self._decode_value(self._request_value(deadline_ms=invalid))

    def test_request_requires_canonical_uuid_and_exact_fields(self) -> None:
        with self.assertRaisesRegex(ProtocolError, "canonical lowercase"):
            self._decode_value(self._request_value(request_id=str(uuid4()).upper()))
        value = self._request_value()
        value["unexpected"] = True
        with self.assertRaisesRegex(ProtocolError, "fields"):
            self._decode_value(value)

    def test_duplicate_json_key_and_invalid_utf8_are_rejected(self) -> None:
        request_id = str(uuid4())
        duplicate = (
            '{"protocol":"'
            + PROTOCOL
            + '","request_id":"'
            + request_id
            + '","operation":"probe","operation":"probe.raise","deadline_ms":5000,"payload":{}}'
        ).encode("utf-8")
        with self.assertRaisesRegex(ProtocolError, "duplicate key"):
            decode_request(duplicate)
        with self.assertRaisesRegex(ProtocolError, "strict UTF-8"):
            decode_request(b"\xff")

    def test_empty_oversized_and_non_object_requests_are_rejected(self) -> None:
        with self.assertRaisesRegex(ProtocolError, "empty"):
            decode_request(b"")
        with self.assertRaisesRegex(ProtocolError, "byte limit"):
            decode_request(b"x" * (MAX_REQUEST_BYTES + 1))
        with self.assertRaisesRegex(ProtocolError, "JSON object"):
            decode_request(b"[]")

    def test_success_and_error_responses_are_bounded_json_lines(self) -> None:
        request, _ = encode_request("probe", deadline_ms=5_000)
        success = success_response(request, data={"value": 1}, meta={"timing_ms": {}})
        failure = error_response(
            request_id=request.request_id,
            operation=request.operation,
            code="HANDLER_ERROR",
            message="safe",
            execution_state="failed",
        )

        self.assertTrue(encode_response(success).endswith(b"\n"))
        self.assertTrue(encode_response(failure).endswith(b"\n"))
        self.assertTrue(success["ok"])
        self.assertFalse(failure["ok"])
        self.assertEqual(failure["meta"]["execution_state"], "failed")


if __name__ == "__main__":
    unittest.main()

