"""Unit tests for transport-neutral execution results."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.errors import BridgeError, ErrorLayer  # noqa: E402
from ads_bridge.protocol import encode_request  # noqa: E402
from ads_bridge.results import (  # noqa: E402
    MAX_WARNINGS,
    ExecutionResult,
    ExecutionState,
    ExecutionStatus,
    ResultValidationError,
    encode_result,
)


class ExecutionResultTests(unittest.TestCase):
    """Verify success/failure invariants, identity, and response framing."""

    def test_success_round_trips_through_exact_envelope_and_frame(self) -> None:
        request, _ = encode_request("health")
        source_data = {"state": "ready"}
        result = ExecutionResult.success(
            request,
            data=source_data,
            warnings=("limited diagnostic",),
            metadata={"timing_ms": {"queue": 1, "execution": 2, "total": 3}},
        )
        source_data["state"] = "changed"

        frame = encode_result(result)
        decoded = json.loads(frame[:-1].decode("utf-8"))
        restored = ExecutionResult.from_dict(decoded)
        self.assertEqual(restored, result)
        self.assertTrue(restored.ok)
        self.assertIs(restored.status, ExecutionStatus.SUCCEEDED)
        self.assertEqual(restored.data, {"state": "ready"})

    def test_timeout_preserves_identity_and_completion_uncertainty(self) -> None:
        request, _ = encode_request("session.inspect")
        error = BridgeError.from_code(
            "DEADLINE_EXCEEDED",
            "GUI execution exceeded the deadline",
            layer=ErrorLayer.DISPATCHER,
            details={"phase": "running"},
        )
        result = ExecutionResult.failure(
            request_id=request.request_id,
            operation=request.operation,
            error=error,
            execution_state=ExecutionState.COMPLETION_UNKNOWN,
        )

        self.assertFalse(result.ok)
        self.assertIs(result.status, ExecutionStatus.TIMED_OUT)
        self.assertEqual(result.request_id, request.request_id)
        self.assertEqual(ExecutionResult.from_dict(result.to_dict()), result)

    def test_unauthorized_failure_can_omit_identity(self) -> None:
        error = BridgeError.from_code("UNAUTHORIZED", "authentication required")
        result = ExecutionResult.failure(
            request_id=None,
            operation=None,
            error=error,
            execution_state=ExecutionState.NOT_STARTED,
        )

        self.assertIsNone(result.request_id)
        self.assertIsNone(result.operation)
        self.assertEqual(result.error, error)

    def test_inconsistent_terminal_states_are_rejected(self) -> None:
        request, _ = encode_request("health")
        internal = BridgeError.from_code("INTERNAL_ERROR", "safe")
        deadline = BridgeError.from_code("DEADLINE_EXCEEDED", "safe")
        invalid_arguments = (
            {
                "request_id": request.request_id,
                "operation": request.operation,
                "status": ExecutionStatus.SUCCEEDED,
                "execution_state": ExecutionState.NOT_STARTED,
                "data": {},
            },
            {
                "request_id": request.request_id,
                "operation": request.operation,
                "status": ExecutionStatus.FAILED,
                "execution_state": ExecutionState.COMPLETED,
                "error": deadline,
            },
            {
                "request_id": request.request_id,
                "operation": request.operation,
                "status": ExecutionStatus.TIMED_OUT,
                "execution_state": ExecutionState.COMPLETED,
                "error": deadline,
            },
            {
                "request_id": request.request_id,
                "operation": request.operation,
                "status": ExecutionStatus.FAILED,
                "execution_state": ExecutionState.COMPLETED,
                "data": {},
                "error": internal,
            },
        )
        for arguments in invalid_arguments:
            with self.subTest(arguments=arguments), self.assertRaises(ResultValidationError):
                ExecutionResult(**arguments)

    def test_warning_and_response_byte_limits_are_enforced(self) -> None:
        request, _ = encode_request("health")
        with self.assertRaisesRegex(ResultValidationError, "more than"):
            ExecutionResult.success(request, data={}, warnings=("warning",) * (MAX_WARNINGS + 1))

        oversized = ExecutionResult.success(
            request,
            data={"items": ["x" * 16_384 for _ in range(33)]},
        )
        with self.assertRaisesRegex(ResultValidationError, "byte limit"):
            encode_result(oversized)


if __name__ == "__main__":
    unittest.main()
