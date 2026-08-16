"""Development-only Python and AEL execution for the R0 raw bridge."""

from __future__ import annotations

import builtins
import contextlib
import hashlib
import io
import traceback
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from importlib import import_module
from typing import Any, Final, cast

from ads_bridge._json import JSONModelError, JSONValue, copy_json_value
from ads_bridge.dispatcher import OperationHandler
from ads_bridge.errors import BridgeError
from ads_bridge.operations import RiskLevel
from ads_bridge.protocol import RequestEnvelope

SCRIPT_EXECUTION_SCHEMA: Final = "ads-bridge-script-execution/2"
SCRIPT_RESULT_VARIABLE: Final = "bridge_result"
MAX_SCRIPT_OUTPUT_CODEPOINTS: Final = 16_384
MAX_SCRIPT_TRACEBACK_CODEPOINTS: Final = 16_384
MAX_SCRIPT_EXCEPTION_MESSAGE_CODEPOINTS: Final = 4_096
AEL_EXECUTION_CONTEXT: Final = "CmdOp"

_SCRIPT_OPERATION: Final = "script.execute"
_PYTHON_LANGUAGE: Final = "python"
_AEL_LANGUAGE: Final = "ael"
_MAX_EXCEPTION_TYPE_CODEPOINTS: Final = 128

AELModuleLoader = Callable[[], object]


class _BoundedTextCapture(io.TextIOBase):
    """Writable text sink that retains at most one fixed number of code points."""

    def __init__(self, maximum: int) -> None:
        if type(maximum) is not int or maximum < 1:
            raise ValueError("capture maximum must be a positive integer")
        self._maximum = maximum
        self._parts: list[str] = []
        self._length = 0
        self._truncated = False

    @property
    def truncated(self) -> bool:
        """Return whether any written text was discarded."""

        return self._truncated

    def writable(self) -> bool:
        """Report that this bounded sink accepts text writes."""

        return True

    def write(self, text: str) -> int:
        """Retain a bounded prefix while reporting the full consumed length."""

        if not isinstance(text, str):
            raise TypeError("captured output must be text")
        remaining = self._maximum - self._length
        if remaining > 0:
            retained = text[:remaining]
            self._parts.append(retained)
            self._length += len(retained)
        if len(text) > remaining:
            self._truncated = True
        return len(text)

    def getvalue(self) -> str:
        """Return the retained text prefix."""

        return "".join(self._parts)


def _utc_timestamp() -> str:
    return datetime.now(UTC).isoformat()


def _source_digest(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _safe_exception_message(exc: BaseException) -> str:
    try:
        message = str(exc)
    except BaseException as render_error:  # pragma: no cover - defensive host boundary
        message = f"<{type(render_error).__name__} while rendering exception>"
    return message[:MAX_SCRIPT_EXCEPTION_MESSAGE_CODEPOINTS]


def _safe_traceback(exc: BaseException) -> str:
    try:
        rendered = "".join(traceback.format_exception(exc))
    except BaseException as render_error:  # pragma: no cover - defensive host boundary
        rendered = f"<{type(render_error).__name__} while rendering traceback>"
    return rendered[:MAX_SCRIPT_TRACEBACK_CODEPOINTS]


def _base_execution_fields(
    *,
    language: str,
    source_sha256: str,
    started_at: str,
    finished_at: str,
    stdout: _BoundedTextCapture,
    stderr: _BoundedTextCapture,
) -> dict[str, JSONValue]:
    return {
        "language": language,
        "context": AEL_EXECUTION_CONTEXT if language == _AEL_LANGUAGE else None,
        "source_sha256": source_sha256,
        "started_at": started_at,
        "finished_at": finished_at,
        "stdout": stdout.getvalue(),
        "stderr": stderr.getvalue(),
        "stdout_truncated": stdout.truncated,
        "stderr_truncated": stderr.truncated,
        "output_capture": (
            "python_redirect" if language == _PYTHON_LANGUAGE else "python_redirect_only_ael_devices_unavailable"
        ),
    }


def _exception_error(
    code: str,
    message: str,
    *,
    language: str,
    phase: str,
    exc: BaseException,
    source_sha256: str,
    started_at: str,
    stdout: _BoundedTextCapture,
    stderr: _BoundedTextCapture,
    ael_error: str | None = None,
) -> BridgeError:
    details = _base_execution_fields(
        language=language,
        source_sha256=source_sha256,
        started_at=started_at,
        finished_at=_utc_timestamp(),
        stdout=stdout,
        stderr=stderr,
    )
    details.update(
        {
            "phase": phase,
            "exception_type": type(exc).__name__[:_MAX_EXCEPTION_TYPE_CODEPOINTS],
            "exception_message": _safe_exception_message(exc),
            "traceback": _safe_traceback(exc),
            "ael_error": ael_error,
        }
    )
    line_number = getattr(exc, "lineno", None)
    if type(line_number) is int and line_number > 0:
        details["line"] = line_number
    return BridgeError.from_code(code, message, details=details)


def _result_error(
    code: str,
    message: str,
    *,
    phase: str,
    source_sha256: str,
    started_at: str,
    stdout: _BoundedTextCapture,
    stderr: _BoundedTextCapture,
) -> BridgeError:
    details = _base_execution_fields(
        language=_PYTHON_LANGUAGE,
        source_sha256=source_sha256,
        started_at=started_at,
        finished_at=_utc_timestamp(),
        stdout=stdout,
        stderr=stderr,
    )
    details["phase"] = phase
    return BridgeError.from_code(code, message, details=details)


def _success_data(
    *,
    language: str,
    result: JSONValue,
    source_sha256: str,
    started_at: str,
    stdout: _BoundedTextCapture,
    stderr: _BoundedTextCapture,
) -> dict[str, JSONValue]:
    data = _base_execution_fields(
        language=language,
        source_sha256=source_sha256,
        started_at=started_at,
        finished_at=_utc_timestamp(),
        stdout=stdout,
        stderr=stderr,
    )
    return {"schema": SCRIPT_EXECUTION_SCHEMA, **data, "result": result}


def _execute_python(
    source: str,
    *,
    source_sha256: str,
    started_at: str,
    stdout: _BoundedTextCapture,
    stderr: _BoundedTextCapture,
) -> Mapping[str, JSONValue] | BridgeError:
    try:
        code = compile(source, "<ads-bridge-python>", "exec", dont_inherit=True)
    except (OverflowError, SyntaxError, ValueError) as exc:
        return _exception_error(
            "SCRIPT_SYNTAX_ERROR",
            "Python source could not be compiled.",
            language=_PYTHON_LANGUAGE,
            phase="compile",
            exc=exc,
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
        )

    namespace: dict[str, Any] = {
        "__builtins__": builtins.__dict__,
        "__name__": "__ads_bridge_script__",
    }
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            exec(code, namespace, namespace)
    except BaseException as exc:
        return _exception_error(
            "SCRIPT_RUNTIME_ERROR",
            "Python source raised an exception.",
            language=_PYTHON_LANGUAGE,
            phase="execute",
            exc=exc,
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
        )

    if SCRIPT_RESULT_VARIABLE not in namespace:
        return _result_error(
            "SCRIPT_RESULT_MISSING",
            f"Python source must assign {SCRIPT_RESULT_VARIABLE}.",
            phase="result",
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
        )
    try:
        result = copy_json_value(namespace[SCRIPT_RESULT_VARIABLE], path=SCRIPT_RESULT_VARIABLE)
    except JSONModelError:
        return _result_error(
            "SCRIPT_RESULT_INVALID",
            f"{SCRIPT_RESULT_VARIABLE} is outside the bounded JSON data model.",
            phase="result",
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
        )
    return _success_data(
        language=_PYTHON_LANGUAGE,
        result=result,
        source_sha256=source_sha256,
        started_at=started_at,
        stdout=stdout,
        stderr=stderr,
    )


def _default_ael_module_loader() -> object:
    return import_module("keysight.ads.ael")


def _attribute(value: object, name: str) -> object:
    return getattr(value, name)


def _ael_function(ael_module: object, name: str) -> Callable[..., object]:
    bridge = _attribute(ael_module, "call")
    function = getattr(bridge, name)
    if not callable(function):
        raise RuntimeError(f"ADS AEL function {name} is unavailable")
    return cast(Callable[..., object], function)


def _read_ael_error(ael_module: object) -> str | None:
    try:
        value = _ael_function(ael_module, "geterror")()
        return str(value)[:MAX_SCRIPT_EXCEPTION_MESSAGE_CODEPOINTS]
    except BaseException:
        return None


def _execute_ael(
    source: str,
    *,
    source_sha256: str,
    started_at: str,
    stdout: _BoundedTextCapture,
    stderr: _BoundedTextCapture,
    ael_module_loader: AELModuleLoader,
) -> Mapping[str, JSONValue] | BridgeError:
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            ael_module = ael_module_loader()
            syntax_valid = _ael_function(ael_module, "check_syntax")(source)
    except BaseException as exc:
        return _exception_error(
            "SCRIPT_RUNTIME_ERROR",
            "ADS AEL syntax preflight failed.",
            language=_AEL_LANGUAGE,
            phase="preflight",
            exc=exc,
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
        )
    if not bool(syntax_valid):
        syntax_error = SyntaxError("ADS check_syntax rejected the AEL program")
        return _exception_error(
            "SCRIPT_SYNTAX_ERROR",
            "AEL source failed ADS syntax validation.",
            language=_AEL_LANGUAGE,
            phase="compile",
            exc=syntax_error,
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
        )

    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            program_result = _ael_function(ael_module, "execute")(source, AEL_EXECUTION_CONTEXT)
        if program_result is not None:
            raise RuntimeError("ADS AEL execute returned an unexpected value")
    except BaseException as exc:
        return _exception_error(
            "SCRIPT_RUNTIME_ERROR",
            "AEL source raised an exception through the ADS Python bridge.",
            language=_AEL_LANGUAGE,
            phase="execute",
            exc=exc,
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
            ael_error=_read_ael_error(ael_module),
        )
    return _success_data(
        language=_AEL_LANGUAGE,
        result=None,
        source_sha256=source_sha256,
        started_at=started_at,
        stdout=stdout,
        stderr=stderr,
    )


def create_script_handler(*, ael_module_loader: AELModuleLoader | None = None) -> OperationHandler:
    """Create the explicit R0 handler for Python and documented AEL source execution.

    Python receives a fresh namespace with normal builtins and must assign
    ``bridge_result``. AEL is syntax-checked and executed in the documented
    ``CmdOp`` context. Neither language is a security sandbox.
    """

    load_ael = _default_ael_module_loader if ael_module_loader is None else ael_module_loader

    def execute_script(request: RequestEnvelope) -> Mapping[str, JSONValue] | BridgeError:
        if request.operation != _SCRIPT_OPERATION or request.risk is not RiskLevel.RUN:
            return BridgeError.from_code(
                "INVALID_REQUEST",
                "The script handler received the wrong operation identity.",
            )
        if set(request.payload) != {"language", "source"}:
            return BridgeError.from_code(
                "INVALID_REQUEST",
                "The script handler received an invalid payload.",
            )
        language = request.payload["language"]
        source = request.payload["source"]
        if language not in {_PYTHON_LANGUAGE, _AEL_LANGUAGE} or not isinstance(source, str):
            return BridgeError.from_code(
                "INVALID_REQUEST",
                "The script handler accepts only Python or AEL source.",
            )

        started_at = _utc_timestamp()
        source_sha256 = _source_digest(source)
        stdout = _BoundedTextCapture(MAX_SCRIPT_OUTPUT_CODEPOINTS)
        stderr = _BoundedTextCapture(MAX_SCRIPT_OUTPUT_CODEPOINTS)
        if language == _PYTHON_LANGUAGE:
            return _execute_python(
                source,
                source_sha256=source_sha256,
                started_at=started_at,
                stdout=stdout,
                stderr=stderr,
            )
        return _execute_ael(
            source,
            source_sha256=source_sha256,
            started_at=started_at,
            stdout=stdout,
            stderr=stderr,
            ael_module_loader=load_ael,
        )

    return execute_script


def create_python_script_handler() -> OperationHandler:
    """Return the R0 handler under the D0 factory name for compatibility."""

    return create_script_handler()


__all__ = [
    "AEL_EXECUTION_CONTEXT",
    "MAX_SCRIPT_EXCEPTION_MESSAGE_CODEPOINTS",
    "MAX_SCRIPT_OUTPUT_CODEPOINTS",
    "MAX_SCRIPT_TRACEBACK_CODEPOINTS",
    "SCRIPT_EXECUTION_SCHEMA",
    "SCRIPT_RESULT_VARIABLE",
    "create_python_script_handler",
    "create_script_handler",
]
