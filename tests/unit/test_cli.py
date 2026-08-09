"""Unit tests for the minimal ads-bridge local status CLI."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.cli import main  # noqa: E402
from ads_bridge.protocol import encode_request  # noqa: E402
from ads_bridge.results import ExecutionResult  # noqa: E402
from ads_bridge.status import LocalStatusReport, LocalStatusState  # noqa: E402


class CliTests(unittest.TestCase):
    """Verify stable JSON, concise human output, and command usage errors."""

    @staticmethod
    def _ready_report() -> LocalStatusReport:
        request, _frame = encode_request("health")
        health = ExecutionResult.success(request, data={"state": "ready"})
        return LocalStatusReport(
            state=LocalStatusState.READY,
            socket_path="/runtime/endpoint.sock",
            health=health,
        )

    def test_local_status_json_is_one_machine_readable_object(self) -> None:
        report = self._ready_report()
        output = io.StringIO()
        with (
            mock.patch("ads_bridge.cli.probe_local_status", return_value=report) as probe,
            redirect_stdout(output),
        ):
            exit_code = main(
                [
                    "local",
                    "status",
                    "--socket",
                    "/runtime/endpoint.sock",
                    "--timeout",
                    "2.5",
                    "--json",
                ]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue()), report.to_dict())
        probe.assert_called_once_with("/runtime/endpoint.sock", timeout_seconds=2.5)

    def test_local_status_human_failure_is_concise_and_nonzero(self) -> None:
        report = LocalStatusReport(
            state=LocalStatusState.ENDPOINT_UNAVAILABLE,
            socket_path="/runtime/endpoint.sock",
            error_code="ENDPOINT_UNAVAILABLE",
            error_message="ADS local endpoint is unavailable, stale, or unsafe.",
        )
        output = io.StringIO()
        with mock.patch("ads_bridge.cli.probe_local_status", return_value=report), redirect_stdout(output):
            exit_code = main(["local", "status", "--socket", "/runtime/endpoint.sock"])

        self.assertEqual(exit_code, 1)
        rendered = output.getvalue()
        self.assertIn("endpoint_unavailable", rendered)
        self.assertIn("ENDPOINT_UNAVAILABLE", rendered)

    def test_missing_explicit_socket_is_usage_error(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as caught:
            main(["local", "status", "--json"])

        self.assertEqual(caught.exception.code, 2)
        self.assertIn("--socket", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
