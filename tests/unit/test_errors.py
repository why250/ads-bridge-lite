"""Unit tests for stable bridge error classification and safety."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.errors import (  # noqa: E402
    MAX_ERROR_MESSAGE_CODEPOINTS,
    BridgeError,
    ErrorCategory,
    ErrorLayer,
    classify_error,
)


class BridgeErrorTests(unittest.TestCase):
    """Verify classification defaults, safe details, and JSON round trips."""

    def test_known_and_unknown_codes_have_stable_fail_closed_classification(self) -> None:
        self.assertIs(classify_error("INVALID_REQUEST").category, ErrorCategory.INPUT)
        self.assertIs(classify_error("UNAUTHORIZED").category, ErrorCategory.AUTHENTICATION)
        self.assertIs(classify_error("QUEUE_FULL").category, ErrorCategory.CAPACITY)
        self.assertIs(classify_error("FUTURE_UNKNOWN_CODE").category, ErrorCategory.INTERNAL)
        self.assertFalse(classify_error("FUTURE_UNKNOWN_CODE").retryable)

    def test_parameter_sdk_errors_preserve_policy_host_and_conflict_categories(self) -> None:
        self.assertIs(classify_error("CONSTRAINT_NOT_ALLOWED").category, ErrorCategory.POLICY)
        self.assertIs(classify_error("FRESH_READ_FAILED").category, ErrorCategory.HOST_API)
        self.assertIs(classify_error("SAVE_COMPLETION_UNKNOWN").category, ErrorCategory.HOST_STATE)
        self.assertIs(classify_error("RE_READ_MISMATCH").category, ErrorCategory.CONFLICT)

    def test_error_factory_round_trips_and_allows_context_override(self) -> None:
        error = BridgeError.from_code(
            "DEADLINE_EXCEEDED",
            "request deadline expired before execution",
            layer=ErrorLayer.DISPATCHER,
            retryable=False,
            details={"phase": "running"},
        )

        self.assertIs(error.category, ErrorCategory.TIMEOUT)
        self.assertEqual(error.http_status, 408)
        self.assertEqual(BridgeError.from_dict(error.to_dict()), error)
        self.assertIs(error.layer, ErrorLayer.DISPATCHER)

    def test_factory_bounds_message_and_details_are_defensively_copied(self) -> None:
        details = {"phase": "queue"}
        error = BridgeError.from_code("QUEUE_FULL", "x" * 3_000, details=details)
        details["phase"] = "changed"

        self.assertEqual(len(error.message), MAX_ERROR_MESSAGE_CODEPOINTS)
        self.assertEqual(error.details, {"phase": "queue"})
        self.assertTrue(error.retryable)

    def test_sensitive_or_non_json_details_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "forbidden sensitive"):
            BridgeError.from_code("INTERNAL_ERROR", "safe", details={"traceback": "hidden"})
        with self.assertRaisesRegex(ValueError, "non-finite"):
            BridgeError.from_code("INTERNAL_ERROR", "safe", details={"value": float("nan")})

    def test_only_script_errors_may_expose_one_bounded_root_traceback(self) -> None:
        script_error = BridgeError.from_code(
            "SCRIPT_RUNTIME_ERROR",
            "script failed",
            details={"traceback": "bounded caller-visible trace"},
        )

        self.assertEqual(script_error.details["traceback"], "bounded caller-visible trace")
        with self.assertRaisesRegex(ValueError, "forbidden sensitive"):
            BridgeError.from_code(
                "SCRIPT_RUNTIME_ERROR",
                "script failed",
                details={"nested": {"traceback": "not allowed"}},
            )


if __name__ == "__main__":
    unittest.main()
