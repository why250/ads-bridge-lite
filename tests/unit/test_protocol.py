"""Unit tests for the formal M1 versioned request protocol."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from uuid import uuid4

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.operations import RiskLevel  # noqa: E402
from ads_bridge.protocol import (  # noqa: E402
    MAX_INPUT_STRING_CODEPOINTS,
    MAX_REQUEST_BYTES,
    PROTOCOL,
    JSONValue,
    ProtocolError,
    decode_request,
    encode_request,
)


class ProtocolTests(unittest.TestCase):
    """Verify framing, identity preservation, and strict schema validation."""

    def _request_value(self, **overrides: object) -> dict[str, object]:
        value: dict[str, object] = {
            "protocol": PROTOCOL,
            "request_id": str(uuid4()),
            "operation": "health",
            "risk": "read",
            "deadline_ms": 3_000,
            "target": {},
            "payload": {},
        }
        value.update(overrides)
        return value

    def _decode_value(self, value: dict[str, object]) -> object:
        raw = json.dumps(value, allow_nan=False, separators=(",", ":")).encode("utf-8")
        return decode_request(raw)

    def test_encoder_uses_registry_defaults_and_round_trips(self) -> None:
        request, frame = encode_request("session.inspect")

        self.assertTrue(frame.endswith(b"\n"))
        self.assertEqual(request, decode_request(frame[:-1]))
        self.assertEqual(request.protocol, PROTOCOL)
        self.assertEqual(request.deadline_ms, 5_000)
        self.assertIs(request.risk, RiskLevel.READ)

    def test_schematic_payload_schema_is_exact_and_bounded(self) -> None:
        request, _ = encode_request(
            "schematic.inspect_active",
            payload={"max_items_per_section": 200, "include_parameter_values": False},
        )
        self.assertEqual(request.deadline_ms, 15_000)

        invalid_payloads: tuple[dict[str, JSONValue], ...] = (
            {},
            {"max_items_per_section": 0, "include_parameter_values": False},
            {"max_items_per_section": 501, "include_parameter_values": False},
            {"max_items_per_section": True, "include_parameter_values": False},
            {"max_items_per_section": 200, "include_parameter_values": 0},
            {"max_items_per_section": 200, "include_parameter_values": False, "extra": True},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload), self.assertRaises(ProtocolError):
                encode_request("schematic.inspect_active", payload=payload)

    def test_target_accepts_only_an_optional_canonical_instance_uuid(self) -> None:
        server_instance_id = str(uuid4())
        request, _ = encode_request("health", target={"server_instance_id": server_instance_id})
        self.assertEqual(request.target, {"server_instance_id": server_instance_id})

        for invalid in (
            {"server_instance_id": server_instance_id.upper()},
            {"server_instance_id": "not-a-uuid"},
            {"unexpected": server_instance_id},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ProtocolError):
                encode_request("health", target=invalid)

    def test_all_post_identity_validation_errors_preserve_identity(self) -> None:
        request_id = str(uuid4())
        cases = (
            self._request_value(request_id=request_id, protocol="ads-bridge/99"),
            self._request_value(request_id=request_id, risk="write"),
            self._request_value(request_id=request_id, deadline_ms=99),
            self._request_value(request_id=request_id, target={"unexpected": True}),
            self._request_value(request_id=request_id, payload={"unexpected": True}),
        )
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ProtocolError) as captured:
                self._decode_value(value)
            self.assertEqual(captured.exception.request_id, request_id)
            self.assertEqual(captured.exception.operation, "health")

    def test_unknown_operation_is_rejected_with_safe_identity(self) -> None:
        request_id = str(uuid4())
        with self.assertRaises(ProtocolError) as captured:
            self._decode_value(self._request_value(request_id=request_id, operation="raw.python"))

        self.assertEqual(captured.exception.code, "OPERATION_NOT_ALLOWED")
        self.assertEqual(captured.exception.request_id, request_id)
        self.assertEqual(captured.exception.operation, "raw.python")

    def test_request_id_and_top_level_fields_are_strict(self) -> None:
        request_id = str(uuid4())
        with self.assertRaises(ProtocolError) as captured:
            self._decode_value(self._request_value(request_id=request_id.upper()))
        self.assertIsNone(captured.exception.request_id)

        value = self._request_value(request_id=request_id)
        value["unexpected"] = True
        with self.assertRaises(ProtocolError) as captured:
            self._decode_value(value)
        self.assertEqual(captured.exception.request_id, request_id)
        self.assertEqual(captured.exception.operation, "health")

    def test_strict_json_rejects_duplicate_non_finite_invalid_and_oversized_input(self) -> None:
        request_id = str(uuid4())
        duplicate = (
            '{"protocol":"'
            + PROTOCOL
            + '","request_id":"'
            + request_id
            + '","operation":"health","operation":"capabilities",'
            '"risk":"read","deadline_ms":3000,"target":{},"payload":{}}'
        ).encode("utf-8")
        invalid_frames = (
            b"",
            b"\xff",
            b"[]",
            duplicate,
            b'{"value":NaN}',
            b'{"value":1e400}',
            b"{} trailing",
            b"x" * (MAX_REQUEST_BYTES + 1),
        )
        for raw in invalid_frames:
            with self.subTest(raw=raw[:40]), self.assertRaises(ProtocolError):
                decode_request(raw)

    def test_global_string_and_nesting_limits_are_enforced(self) -> None:
        request_id = str(uuid4())
        with self.assertRaisesRegex(ProtocolError, "code-point limit") as captured:
            self._decode_value(
                self._request_value(
                    request_id=request_id,
                    payload={"value": "x" * (MAX_INPUT_STRING_CODEPOINTS + 1)},
                )
            )
        self.assertEqual(captured.exception.request_id, request_id)
        self.assertEqual(captured.exception.operation, "health")

        nested: object = None
        for _ in range(20):
            nested = [nested]
        with self.assertRaisesRegex(ProtocolError, "nesting limit") as captured:
            self._decode_value(self._request_value(request_id=request_id, payload={"value": nested}))
        self.assertEqual(captured.exception.request_id, request_id)
        self.assertEqual(captured.exception.operation, "health")

    def test_encoder_rejects_non_json_values_and_non_mapping_payloads(self) -> None:
        with self.assertRaises(ProtocolError):
            encode_request("health", payload={"value": float("nan")})
        with self.assertRaises(TypeError):
            encode_request("health", payload=[])  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
