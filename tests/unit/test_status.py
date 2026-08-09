"""Unit tests for stable ADS-local endpoint status reports."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.client import EndpointUnavailableError, ResponseProtocolError  # noqa: E402
from ads_bridge.errors import BridgeError  # noqa: E402
from ads_bridge.protocol import encode_request  # noqa: E402
from ads_bridge.results import ExecutionResult, ExecutionState  # noqa: E402
from ads_bridge.status import (  # noqa: E402
    LOCAL_STATUS_SCHEMA,
    LocalStatusState,
    probe_local_status,
)


class _FakeClient:
    def __init__(self, outcome: ExecutionResult | BaseException) -> None:
        self.outcome = outcome
        self.operations: list[str] = []

    def call(self, operation: str) -> ExecutionResult:
        self.operations.append(operation)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class _FakeClientFactory:
    def __init__(self, client: _FakeClient) -> None:
        self.client = client

    def __call__(self, _path: str, _timeout: float) -> _FakeClient:
        return self.client


class LocalStatusTests(unittest.TestCase):
    """Verify exact JSON shape, exit codes, and safe failure classification."""

    @staticmethod
    def _success() -> ExecutionResult:
        request, _frame = encode_request("health")
        return ExecutionResult.success(request, data={"state": "ready"})

    @staticmethod
    def _failure() -> ExecutionResult:
        request, _frame = encode_request("health")
        return ExecutionResult.failure(
            request_id=request.request_id,
            operation=request.operation,
            error=BridgeError.from_code("NOT_PDE_APP", "ADS is not running in PDE mode."),
            execution_state=ExecutionState.COMPLETED,
        )

    def test_ready_status_has_exact_versioned_shape_and_zero_exit(self) -> None:
        client = _FakeClient(self._success())
        report = probe_local_status(
            "/runtime/endpoint.sock",
            client_factory=lambda _path, _timeout: client,
        )

        self.assertIs(report.state, LocalStatusState.READY)
        self.assertTrue(report.ok)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(client.operations, ["health"])
        value = report.to_dict()
        self.assertEqual(set(value), {"schema", "ok", "state", "socket_path", "health", "error"})
        self.assertEqual(value["schema"], LOCAL_STATUS_SCHEMA)
        self.assertEqual(value["state"], "ready")
        self.assertIsNone(value["error"])

    def test_failed_health_is_reachable_but_nonzero(self) -> None:
        client = _FakeClient(self._failure())
        report = probe_local_status(
            "/runtime/endpoint.sock",
            client_factory=lambda _path, _timeout: client,
        )

        self.assertIs(report.state, LocalStatusState.OPERATION_FAILED)
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(
            report.to_dict()["error"], {"code": "NOT_PDE_APP", "message": "ADS is not running in PDE mode."}
        )

    def test_unavailable_and_invalid_response_use_safe_stable_errors(self) -> None:
        cases = (
            (
                EndpointUnavailableError("private host path"),
                LocalStatusState.ENDPOINT_UNAVAILABLE,
                "ENDPOINT_UNAVAILABLE",
            ),
            (
                ResponseProtocolError("private response bytes"),
                LocalStatusState.INVALID_RESPONSE,
                "INVALID_RESPONSE",
            ),
        )
        for exception, expected_state, expected_code in cases:
            with self.subTest(state=expected_state):
                client = _FakeClient(exception)
                report = probe_local_status(
                    "/runtime/endpoint.sock",
                    client_factory=_FakeClientFactory(client),
                )
                self.assertIs(report.state, expected_state)
                self.assertEqual(report.exit_code, 1)
                error = report.to_dict()["error"]
                self.assertIsInstance(error, dict)
                assert isinstance(error, dict)
                self.assertEqual(error["code"], expected_code)
                self.assertNotIn("private", str(error))

    def test_invalid_configuration_is_json_reportable_with_exit_two(self) -> None:
        def invalid_factory(_path: str, _timeout: float) -> _FakeClient:
            raise ValueError("host-specific configuration detail")

        report = probe_local_status("relative.sock", client_factory=invalid_factory)

        self.assertIs(report.state, LocalStatusState.INVALID_CONFIGURATION)
        self.assertEqual(report.exit_code, 2)
        self.assertEqual(
            report.to_dict()["error"],
            {
                "code": "INVALID_CONFIGURATION",
                "message": "Local status requires a valid absolute socket path and timeout.",
            },
        )


if __name__ == "__main__":
    unittest.main()
