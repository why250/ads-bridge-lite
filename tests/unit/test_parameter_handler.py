"""Unit tests for the unregistered strict parameter-write handler."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import MethodType, SimpleNamespace

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.errors import BridgeError, ErrorLayer  # noqa: E402
from ads_bridge.operations import DEFAULT_OPERATION_REGISTRY, OperationRegistry, RiskLevel  # noqa: E402
from ads_bridge.parameter_handler import (  # noqa: E402
    PARAMETER_WRITE_OPERATION_SPEC,
    create_parameter_write_handler,
)
from ads_bridge.parameter_write import (  # noqa: E402
    PARAMETER_WRITE_OPERATION,
    ParameterWriteErrorCode,
    ParameterWriteExecutor,
    ParameterWriteRequest,
)
from ads_bridge.protocol import PROTOCOL, ProtocolError, RequestEnvelope, decode_request, encode_request  # noqa: E402

REQUEST_ID = "5e6f063f-626c-4b8b-b8e2-8ec9aec54ef8"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


class _RecordingExecutor:
    def __init__(self, result: object) -> None:
        self.result = result
        self.requests: list[ParameterWriteRequest] = []

    def execute(self, request: ParameterWriteRequest) -> object:
        self.requests.append(request)
        return self.result


def _executor(result: object) -> tuple[ParameterWriteExecutor, _RecordingExecutor]:
    recording = _RecordingExecutor(result)
    executor = object.__new__(ParameterWriteExecutor)
    executor.execute = MethodType(  # type: ignore[method-assign]
        lambda _self, request: recording.execute(request),
        executor,
    )
    return executor, recording


def _request(
    *, operation: str = PARAMETER_WRITE_OPERATION, payload: dict[str, object] | None = None
) -> RequestEnvelope:
    actual_payload: dict[str, object] = {
        "constraint_name": "fixture.src1.vdc",
        "proposed": "2 V",
        "expected_current_fingerprint": DIGEST_A,
        "expected_preview_fingerprint": DIGEST_B,
    }
    if payload is not None:
        actual_payload = payload
    return RequestEnvelope(
        protocol=PROTOCOL,
        request_id=REQUEST_ID,
        operation=operation,
        risk=RiskLevel.WRITE,
        deadline_ms=30_000,
        target={},
        payload=actual_payload,  # type: ignore[arg-type]
    )


def _result(*, succeeded: bool, error_code: ParameterWriteErrorCode | None) -> object:
    encoded = {
        "schema": "ads-bridge-parameter-write-result/1",
        "outcome": "succeeded" if succeeded else "failed_no_change",
        "succeeded": succeeded,
    }
    return SimpleNamespace(
        boundary=SimpleNamespace(succeeded=succeeded),
        error_code=error_code,
        to_dict=lambda: dict(encoded),
    )


class ParameterWriteHandlerTests(unittest.TestCase):
    """Verify exact parsing, envelope-owned identity, and typed failures."""

    def test_factory_requires_the_concrete_server_owned_executor(self) -> None:
        with self.assertRaises(TypeError):
            create_parameter_write_handler(object())  # type: ignore[arg-type]

    def test_operation_spec_is_usable_only_in_an_explicit_isolated_registry(self) -> None:
        self.assertNotIn(PARAMETER_WRITE_OPERATION, DEFAULT_OPERATION_REGISTRY)
        with self.assertRaises(ProtocolError) as refused:
            encode_request(PARAMETER_WRITE_OPERATION, payload=_request().payload)
        self.assertEqual(refused.exception.code, "OPERATION_NOT_ALLOWED")

        isolated_registry = OperationRegistry((*DEFAULT_OPERATION_REGISTRY.values(), PARAMETER_WRITE_OPERATION_SPEC))
        envelope, raw = encode_request(
            PARAMETER_WRITE_OPERATION,
            payload=_request().payload,
            request_id=REQUEST_ID,
            registry=isolated_registry,
        )

        self.assertIs(envelope.risk, RiskLevel.WRITE)
        self.assertEqual(decode_request(raw.rstrip(b"\n"), registry=isolated_registry), envelope)

    def test_success_builds_the_only_five_field_internal_request(self) -> None:
        executor, recording = _executor(_result(succeeded=True, error_code=None))
        outcome = create_parameter_write_handler(executor)(_request())

        self.assertNotIsInstance(outcome, BridgeError)
        self.assertEqual(len(recording.requests), 1)
        self.assertEqual(
            recording.requests[0],
            ParameterWriteRequest(
                REQUEST_ID,
                "fixture.src1.vdc",
                "2 V",
                DIGEST_A,
                DIGEST_B,
            ),
        )

    def test_wrong_operation_and_payload_shape_fail_before_execution(self) -> None:
        executor, recording = _executor(_result(succeeded=True, error_code=None))
        handler = create_parameter_write_handler(executor)

        wrong_operation = handler(_request(operation="schematic.inspect"))
        missing = handler(_request(payload={"constraint_name": "fixture.src1.vdc"}))
        extra = handler(
            _request(
                payload={
                    "constraint_name": "fixture.src1.vdc",
                    "proposed": "2 V",
                    "expected_current_fingerprint": DIGEST_A,
                    "expected_preview_fingerprint": DIGEST_B,
                    "python": "forbidden",
                }
            )
        )

        self.assertEqual([wrong_operation.code, missing.code, extra.code], ["INVALID_REQUEST"] * 3)  # type: ignore[union-attr]
        self.assertEqual(recording.requests, [])

    def test_invalid_scalar_and_digest_fail_before_execution(self) -> None:
        executor, recording = _executor(_result(succeeded=True, error_code=None))
        handler = create_parameter_write_handler(executor)
        base = _request().payload

        invalid_scalar = handler(_request(payload={**base, "proposed": ["2 V"]}))
        invalid_digest = handler(_request(payload={**base, "expected_preview_fingerprint": "not-a-digest"}))

        self.assertEqual(invalid_scalar.code, "INVALID_REQUEST")  # type: ignore[union-attr]
        self.assertEqual(invalid_digest.code, "INVALID_REQUEST")  # type: ignore[union-attr]
        self.assertEqual(recording.requests, [])

    def test_reconciliation_failure_is_top_level_non_retryable_server_error(self) -> None:
        failed = _result(
            succeeded=False,
            error_code=ParameterWriteErrorCode.RECONCILIATION_STATE_UNAVAILABLE,
        )
        executor, _recording = _executor(failed)
        outcome = create_parameter_write_handler(executor)(_request())

        self.assertIsInstance(outcome, BridgeError)
        assert isinstance(outcome, BridgeError)
        self.assertEqual(outcome.code, "RECONCILIATION_STATE_UNAVAILABLE")
        self.assertIs(outcome.layer, ErrorLayer.SERVER)
        self.assertFalse(outcome.retryable)
        self.assertEqual(
            outcome.details["parameter_write_result"],
            failed.to_dict(),  # type: ignore[attr-defined]
        )

    def test_host_failure_preserves_exact_code_and_recovery_result(self) -> None:
        failed = _result(succeeded=False, error_code=ParameterWriteErrorCode.SAVE_COMPLETION_UNKNOWN)
        executor, _recording = _executor(failed)
        outcome = create_parameter_write_handler(executor)(_request())

        self.assertIsInstance(outcome, BridgeError)
        assert isinstance(outcome, BridgeError)
        self.assertEqual(outcome.code, "SAVE_COMPLETION_UNKNOWN")
        self.assertIs(outcome.layer, ErrorLayer.ADS)
        self.assertFalse(outcome.retryable)


if __name__ == "__main__":
    unittest.main()
