"""GUI-thread execution boundary for fixed synchronous ADS handlers."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Final, TypeAlias

from ads_bridge._json import JSONValue
from ads_bridge.errors import BridgeError, ErrorLayer
from ads_bridge.operations import DEFAULT_OPERATION_REGISTRY, OperationRegistry
from ads_bridge.protocol import RequestEnvelope
from ads_bridge.results import ExecutionResult, ExecutionState, ResultValidationError

OperationHandler: TypeAlias = Callable[[RequestEnvelope], Mapping[str, JSONValue] | BridgeError]
_MAX_EXCEPTION_TYPE_CODEPOINTS: Final = 128


def _milliseconds(seconds: float) -> int:
    return max(0, int(round(seconds * 1_000)))


class MainThreadDispatcher:
    """Execute fixed handlers serially from one captured GUI thread."""

    def __init__(
        self,
        handlers: Mapping[str, OperationHandler],
        *,
        registry: OperationRegistry = DEFAULT_OPERATION_REGISTRY,
        gui_thread_id: int | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """Capture the GUI thread and freeze the installed handler mapping."""

        installed = dict(handlers)
        unknown = set(installed).difference(registry)
        if unknown:
            raise ValueError("dispatcher handlers contain operations outside the fixed registry")
        if any(not callable(handler) for handler in installed.values()):
            raise TypeError("dispatcher handlers must be callable")
        actual_thread_id = threading.get_ident() if gui_thread_id is None else gui_thread_id
        if type(actual_thread_id) is not int or actual_thread_id <= 0:
            raise ValueError("dispatcher gui_thread_id must be a positive integer")
        if not callable(monotonic):
            raise TypeError("dispatcher monotonic clock must be callable")

        self._handlers: Mapping[str, OperationHandler] = MappingProxyType(installed)
        self._registry = registry
        self._gui_thread_id = actual_thread_id
        self._monotonic = monotonic
        self._active_handlers = 0
        self._max_active_handlers = 0
        self._request_count = 0

    @property
    def gui_thread_id(self) -> int:
        """Return the only thread allowed to execute installed handlers."""

        return self._gui_thread_id

    @property
    def available_operations(self) -> tuple[str, ...]:
        """Return fixed operations with an installed handler."""

        return tuple(self._handlers)

    def probe(self) -> dict[str, JSONValue]:
        """Return non-secret dispatcher identity, limits, and counters."""

        return {
            "available": True,
            "backend": "Qt.QueuedConnection+MainThreadDispatcher",
            "gui_thread_id": self._gui_thread_id,
            "caller_thread_id": threading.get_ident(),
            "caller_is_gui_thread": threading.get_ident() == self._gui_thread_id,
            "available_operations": list(self.available_operations),
            "active_handlers": self._active_handlers,
            "max_active_handlers": self._max_active_handlers,
            "request_count": self._request_count,
            "gui_concurrency": 1,
        }

    def dispatch(self, request: RequestEnvelope, *, received_at: float) -> ExecutionResult:
        """Execute one validated request or return a typed pre-dispatch failure."""

        if not isinstance(request, RequestEnvelope):
            raise TypeError("dispatcher request must be a RequestEnvelope")
        if not isinstance(received_at, (int, float)) or isinstance(received_at, bool):
            raise TypeError("dispatcher received_at must be a monotonic timestamp")

        started_at = self._monotonic()
        queue_ms = _milliseconds(started_at - float(received_at))
        if threading.get_ident() != self._gui_thread_id:
            return self._failure(
                request,
                BridgeError.from_code(
                    "GUI_CAPABILITY_UNAVAILABLE",
                    "Dispatcher callback did not run on the captured GUI thread.",
                ),
                execution_state=ExecutionState.NOT_STARTED,
                queue_ms=queue_ms,
                execution_ms=0,
                total_ms=queue_ms,
            )
        if self._active_handlers != 0:
            return self._failure(
                request,
                BridgeError.from_code(
                    "REQUEST_IN_PROGRESS",
                    "A GUI handler is already active; reentrant dispatch is refused.",
                    retryable=True,
                ),
                execution_state=ExecutionState.NOT_STARTED,
                queue_ms=queue_ms,
                execution_ms=0,
                total_ms=queue_ms,
            )
        if queue_ms > request.deadline_ms:
            return self._failure(
                request,
                BridgeError.from_code(
                    "DEADLINE_EXCEEDED",
                    "Request deadline elapsed before the GUI handler started.",
                    layer=ErrorLayer.QUEUE,
                    retryable=True,
                    details={"phase": "queue"},
                ),
                execution_state=ExecutionState.NOT_STARTED,
                queue_ms=queue_ms,
                execution_ms=0,
                total_ms=queue_ms,
            )

        handler = self._handlers.get(request.operation)
        if handler is None:
            return self._failure(
                request,
                BridgeError.from_code(
                    "DISPATCHER_UNAVAILABLE",
                    "The fixed operation handler is not installed.",
                ),
                execution_state=ExecutionState.NOT_STARTED,
                queue_ms=queue_ms,
                execution_ms=0,
                total_ms=queue_ms,
            )

        self._active_handlers += 1
        self._max_active_handlers = max(self._max_active_handlers, self._active_handlers)
        self._request_count += 1
        outcome: Mapping[str, JSONValue] | BridgeError
        try:
            outcome = handler(request)
        except BaseException as exc:
            exception_type = type(exc).__name__[:_MAX_EXCEPTION_TYPE_CODEPOINTS]
            outcome = BridgeError.from_code(
                "ADS_API_ERROR",
                "The fixed ADS handler raised an exception.",
                details={"exception_type": exception_type},
            )
        finally:
            self._active_handlers -= 1

        completed_at = self._monotonic()
        execution_ms = _milliseconds(completed_at - started_at)
        total_ms = _milliseconds(completed_at - float(received_at))
        if total_ms > request.deadline_ms:
            return self._failure(
                request,
                BridgeError.from_code(
                    "DEADLINE_EXCEEDED",
                    "GUI execution crossed the request deadline; completion cannot be claimed.",
                    layer=ErrorLayer.DISPATCHER,
                    retryable=False,
                    details={"phase": "running"},
                ),
                execution_state=ExecutionState.COMPLETION_UNKNOWN,
                queue_ms=queue_ms,
                execution_ms=execution_ms,
                total_ms=total_ms,
            )
        if isinstance(outcome, BridgeError):
            return self._failure(
                request,
                outcome,
                execution_state=ExecutionState.COMPLETED,
                queue_ms=queue_ms,
                execution_ms=execution_ms,
                total_ms=total_ms,
            )
        try:
            return ExecutionResult.success(
                request,
                data=outcome,
                metadata=self._metadata(queue_ms, execution_ms, total_ms),
            )
        except (ResultValidationError, TypeError, ValueError):
            return self._failure(
                request,
                BridgeError.from_code(
                    "INTERNAL_ERROR",
                    "The fixed handler returned an invalid structured result.",
                ),
                execution_state=ExecutionState.COMPLETED,
                queue_ms=queue_ms,
                execution_ms=execution_ms,
                total_ms=total_ms,
            )

    def _failure(
        self,
        request: RequestEnvelope,
        error: BridgeError,
        *,
        execution_state: ExecutionState,
        queue_ms: int,
        execution_ms: int,
        total_ms: int,
    ) -> ExecutionResult:
        return ExecutionResult.failure(
            request_id=request.request_id,
            operation=request.operation,
            error=error,
            execution_state=execution_state,
            metadata=self._metadata(queue_ms, execution_ms, total_ms),
        )

    def _metadata(self, queue_ms: int, execution_ms: int, total_ms: int) -> dict[str, JSONValue]:
        return {
            "timing_ms": {"queue": queue_ms, "execution": execution_ms, "total": total_ms},
            "gui_thread_id": self._gui_thread_id,
            "slot_thread_id": threading.get_ident(),
            "active_handlers": self._active_handlers,
            "max_active_handlers": self._max_active_handlers,
            "gui_concurrency": 1,
        }


__all__ = ["MainThreadDispatcher", "OperationHandler"]
