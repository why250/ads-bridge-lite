"""Unit tests for the explicit R0 raw Python and AEL execution boundary."""

from __future__ import annotations

import hashlib
import sys
import threading
import time
import unittest
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.dispatcher import MainThreadDispatcher  # noqa: E402
from ads_bridge.operations import (  # noqa: E402
    DEFAULT_OPERATION_REGISTRY,
    MAX_SCRIPT_SOURCE_CODEPOINTS,
    RAW_DEMO_OPERATION_REGISTRY,
    RiskLevel,
)
from ads_bridge.protocol import ProtocolError, encode_request  # noqa: E402
from ads_bridge.results import ExecutionResult  # noqa: E402
from ads_bridge.script_execution import (  # noqa: E402
    AEL_EXECUTION_CONTEXT,
    MAX_SCRIPT_OUTPUT_CODEPOINTS,
    SCRIPT_EXECUTION_SCHEMA,
    create_script_handler,
)


class _FakeAELCall:
    def __init__(self) -> None:
        self.execute_calls: list[tuple[str, str]] = []

    def check_syntax(self, source: str) -> bool:
        return source != "invalid-ael"

    def execute(self, source: str, context: str) -> None:
        self.execute_calls.append((source, context))
        if source == "runtime-ael":
            raise RuntimeError("fake AEL runtime detail")

    def geterror(self) -> str:
        return "fake ADS geterror detail"


class _FakeAELModule:
    def __init__(self) -> None:
        self.call = _FakeAELCall()


class ScriptExecutionTests(unittest.TestCase):
    """Verify dual-language success, failures, capture, and protocol bounds."""

    def setUp(self) -> None:
        self.ael_module = _FakeAELModule()

    def _dispatch(self, source: str, *, language: str = "python") -> ExecutionResult:
        request, _ = encode_request(
            "script.execute",
            payload={"language": language, "source": source},
            registry=RAW_DEMO_OPERATION_REGISTRY,
        )
        dispatcher = MainThreadDispatcher(
            {"script.execute": create_script_handler(ael_module_loader=lambda: self.ael_module)},
            registry=RAW_DEMO_OPERATION_REGISTRY,
            gui_thread_id=threading.get_ident(),
        )
        return dispatcher.dispatch(request, received_at=time.monotonic())

    def test_default_registry_remains_closed_and_raw_registry_is_explicit(self) -> None:
        self.assertNotIn("script.execute", DEFAULT_OPERATION_REGISTRY)
        operation = RAW_DEMO_OPERATION_REGISTRY["script.execute"]
        self.assertIs(operation.risk, RiskLevel.RUN)
        self.assertTrue(operation.dispatcher_required)
        self.assertEqual(operation.default_deadline_ms, 10_000)

    def test_python_success_returns_result_output_digest_and_timestamps(self) -> None:
        source = (
            "import sys\n"
            "print('python-out')\n"
            "print('python-err', file=sys.stderr)\n"
            "bridge_result = {'answer': 6 * 7, 'values': [True, None]}"
        )
        result = self._dispatch(source)

        self.assertTrue(result.ok)
        assert result.data is not None
        self.assertEqual(result.data["schema"], SCRIPT_EXECUTION_SCHEMA)
        self.assertEqual(result.data["language"], "python")
        self.assertIsNone(result.data["context"])
        self.assertEqual(result.data["result"], {"answer": 42, "values": [True, None]})
        self.assertEqual(result.data["stdout"], "python-out\n")
        self.assertEqual(result.data["stderr"], "python-err\n")
        self.assertEqual(result.data["output_capture"], "python_redirect")
        self.assertFalse(result.data["stdout_truncated"])
        self.assertFalse(result.data["stderr_truncated"])
        self.assertEqual(result.data["source_sha256"], hashlib.sha256(source.encode()).hexdigest())
        self.assertIsInstance(result.data["started_at"], str)
        self.assertIsInstance(result.data["finished_at"], str)
        self.assertEqual(result.metadata["gui_thread_id"], threading.get_ident())
        self.assertEqual(result.metadata["slot_thread_id"], threading.get_ident())

    def test_python_output_is_bounded_without_changing_print_semantics(self) -> None:
        result = self._dispatch(f"print('x' * {MAX_SCRIPT_OUTPUT_CODEPOINTS + 100}, end='')\nbridge_result = 1")

        self.assertTrue(result.ok)
        assert result.data is not None
        stdout = result.data["stdout"]
        self.assertIsInstance(stdout, str)
        assert isinstance(stdout, str)
        self.assertEqual(len(stdout), MAX_SCRIPT_OUTPUT_CODEPOINTS)
        self.assertTrue(result.data["stdout_truncated"])

    def test_python_syntax_and_runtime_errors_include_bounded_diagnostics(self) -> None:
        syntax = self._dispatch("bridge_result =")
        runtime = self._dispatch("print('before-error')\nraise RuntimeError('caller-visible runtime text')")

        self.assertFalse(syntax.ok)
        assert syntax.error is not None
        self.assertEqual(syntax.error.code, "SCRIPT_SYNTAX_ERROR")
        self.assertEqual(syntax.error.details["phase"], "compile")
        self.assertEqual(syntax.error.details["exception_type"], "SyntaxError")
        self.assertIn("bridge_result", str(syntax.error.details["traceback"]))

        self.assertFalse(runtime.ok)
        assert runtime.error is not None
        self.assertEqual(runtime.error.code, "SCRIPT_RUNTIME_ERROR")
        self.assertEqual(runtime.error.details["phase"], "execute")
        self.assertEqual(runtime.error.details["exception_type"], "RuntimeError")
        self.assertEqual(runtime.error.details["exception_message"], "caller-visible runtime text")
        self.assertIn("caller-visible runtime text", str(runtime.error.details["traceback"]))
        self.assertEqual(runtime.error.details["stdout"], "before-error\n")

    def test_missing_and_non_json_python_results_fail_explicitly(self) -> None:
        missing = self._dispatch("value = 1")
        invalid = self._dispatch("bridge_result = object()")

        self.assertFalse(missing.ok)
        assert missing.error is not None
        self.assertEqual(missing.error.code, "SCRIPT_RESULT_MISSING")
        self.assertIn("source_sha256", missing.error.details)

        self.assertFalse(invalid.ok)
        assert invalid.error is not None
        self.assertEqual(invalid.error.code, "SCRIPT_RESULT_INVALID")

    def test_python_namespace_is_fresh_for_every_request(self) -> None:
        first = self._dispatch("leaked = 1\nbridge_result = leaked")
        second = self._dispatch('bridge_result = "leaked" in globals()')

        assert first.data is not None
        assert second.data is not None
        self.assertEqual(first.data["result"], 1)
        self.assertEqual(second.data["result"], False)

    def test_ael_source_is_checked_and_executed_in_cmdop_context(self) -> None:
        result = self._dispatch('strcat("r0-", "ael");', language="ael")

        self.assertTrue(result.ok)
        assert result.data is not None
        self.assertEqual(result.data["schema"], SCRIPT_EXECUTION_SCHEMA)
        self.assertEqual(result.data["language"], "ael")
        self.assertEqual(result.data["context"], AEL_EXECUTION_CONTEXT)
        self.assertIsNone(result.data["result"])
        self.assertEqual(result.data["output_capture"], "python_redirect_only_ael_devices_unavailable")
        self.assertEqual(self.ael_module.call.execute_calls, [('strcat("r0-", "ael");', "CmdOp")])

    def test_ael_syntax_and_runtime_failures_are_structured(self) -> None:
        syntax = self._dispatch("invalid-ael", language="ael")
        runtime = self._dispatch("runtime-ael", language="ael")

        self.assertFalse(syntax.ok)
        assert syntax.error is not None
        self.assertEqual(syntax.error.code, "SCRIPT_SYNTAX_ERROR")
        self.assertEqual(syntax.error.details["language"], "ael")
        self.assertEqual(syntax.error.details["phase"], "compile")

        self.assertFalse(runtime.ok)
        assert runtime.error is not None
        self.assertEqual(runtime.error.code, "SCRIPT_RUNTIME_ERROR")
        self.assertEqual(runtime.error.details["language"], "ael")
        self.assertEqual(runtime.error.details["phase"], "execute")
        self.assertEqual(runtime.error.details["ael_error"], "fake ADS geterror detail")
        self.assertIn("fake AEL runtime detail", str(runtime.error.details["traceback"]))

    def test_language_payload_and_source_limits_fail_before_dispatch(self) -> None:
        invalid_payloads = (
            {"language": "ruby", "source": "puts 1"},
            {"language": "python"},
            {"language": "python", "source": "bridge_result = None", "extra": None},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload), self.assertRaises(ProtocolError):
                encode_request("script.execute", payload=payload, registry=RAW_DEMO_OPERATION_REGISTRY)

        with self.assertRaises(ProtocolError):
            encode_request(
                "script.execute",
                payload={"language": "python", "source": "x" * (MAX_SCRIPT_SOURCE_CODEPOINTS + 1)},
                registry=RAW_DEMO_OPERATION_REGISTRY,
            )


if __name__ == "__main__":
    unittest.main()
