"""Isolated ADS GUI main-thread dispatcher for the M0 spike.

The private ADS module is imported only by :meth:`MainThreadDispatcher.from_ads`.
All other code, including tests, supplies a scheduler with the same small shape:
``schedule(callback) -> None``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import queue
import threading
import time
from typing import Any, Callable, Final, NoReturn


MAX_PENDING_REQUESTS: Final = 8
MAX_ERROR_MESSAGE_CODEPOINTS: Final = 2_048


class DispatcherError(RuntimeError):
    """Base class for errors that cross the dispatcher boundary."""


class DispatcherUnavailableError(DispatcherError):
    """The ADS main-thread scheduler cannot accept work."""


class DispatcherClosedError(DispatcherError):
    """The dispatcher is already closed."""


class DispatcherQueueFullError(DispatcherError):
    """The bounded FIFO has no free request slot."""


class DispatcherThreadViolationError(DispatcherError):
    """A blocking dispatch was attempted from the GUI thread itself."""


class DispatcherCloseTimeoutError(DispatcherError):
    """The worker could not stop because a submitted GUI task is still active."""


class DispatcherDeadlineExceededError(DispatcherError):
    """The request deadline expired before a structured result was available."""

    def __init__(self, *, phase: str, execution_state: str) -> None:
        super().__init__(f"dispatcher deadline exceeded during {phase}")
        self.phase = phase
        self.execution_state = execution_state


class DispatcherTaskError(DispatcherError):
    """A GUI-thread callable raised; traceback and exception object stay local."""

    def __init__(self, *, exception_type: str, safe_message: str) -> None:
        super().__init__(f"{exception_type}: {safe_message}")
        self.exception_type = exception_type
        self.safe_message = safe_message


@dataclass(frozen=True)
class DispatchOutcome:
    """A JSON-ready value plus dispatcher timing measurements."""

    value: Any
    queue_ms: int
    execution_ms: int


@dataclass
class _Request:
    callback: Callable[[], Any]
    enqueued_at: float
    deadline_at: float
    response_event: threading.Event = field(default_factory=threading.Event)
    completion_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    phase: str = "queued"
    cancelled_before_start: bool = False
    outcome: DispatchOutcome | None = None
    error: DispatcherError | None = None


_STOP: Final = object()


class MainThreadDispatcher:
    """Serialize background requests into one ADS GUI-thread scheduler.

    A dedicated worker drains a bounded FIFO.  It submits exactly one callback
    to the host scheduler, then waits for that callback to finish before it
    submits the next one.  Callers wait on their own result mailbox and never
    invoke ADS APIs directly.
    """

    def __init__(
        self,
        scheduler: Callable[[Callable[[], None]], None],
        *,
        gui_thread_id: int,
        backend: str,
        private_api: bool,
        max_pending_requests: int = MAX_PENDING_REQUESTS,
    ) -> None:
        if not callable(scheduler):
            raise TypeError("scheduler must be callable")
        if type(gui_thread_id) is not int or gui_thread_id <= 0:
            raise ValueError("gui_thread_id must be a positive integer")
        if not isinstance(backend, str) or not backend:
            raise ValueError("backend must be a non-empty string")
        if type(max_pending_requests) is not int or max_pending_requests <= 0:
            raise ValueError("max_pending_requests must be a positive integer")

        self._scheduler = scheduler
        self._gui_thread_id = gui_thread_id
        self._backend = backend
        self._private_api = bool(private_api)
        self._max_pending_requests = max_pending_requests
        self._queue: queue.Queue[_Request | object] = queue.Queue(
            maxsize=max_pending_requests
        )
        self._state_lock = threading.Lock()
        self._closed = False
        self._worker_ready = threading.Event()
        self._worker_thread_id: int | None = None
        self._worker = threading.Thread(
            target=self._worker_loop,
            name="ads-bridge-m0-dispatcher",
            daemon=True,
        )
        self._worker.start()
        if not self._worker_ready.wait(1.0):
            self._closed = True
            raise DispatcherUnavailableError("dispatcher worker did not start")

    @classmethod
    def from_ads(cls) -> "MainThreadDispatcher":
        """Create a dispatcher from the current ADS PDE GUI thread.

        This method is the spike's only import and lookup point for the private
        host scheduler.  It must be called by Addon setup or the ADS Python
        Console while that code is running on the GUI thread.
        """

        try:
            import _pde_app

            scheduler = _pde_app.ui.execute_in_main_thread
        except Exception as exc:
            raise DispatcherUnavailableError(
                "ADS private main-thread scheduler is unavailable"
            ) from exc
        if not callable(scheduler):
            raise DispatcherUnavailableError(
                "ADS private main-thread scheduler is not callable"
            )
        return cls(
            scheduler,
            gui_thread_id=threading.get_ident(),
            backend="_pde_app.ui.execute_in_main_thread",
            private_api=True,
        )

    @property
    def gui_thread_id(self) -> int:
        return self._gui_thread_id

    def probe(self) -> dict[str, Any]:
        """Return capability metadata without invoking the host API."""

        with self._state_lock:
            closed = self._closed
        return {
            "available": not closed and self._worker.is_alive(),
            "backend": self._backend,
            "private_api": self._private_api,
            "gui_thread_id": self._gui_thread_id,
            "worker_thread_id": self._worker_thread_id,
            "max_pending_requests": self._max_pending_requests,
            "gui_concurrency": 1,
        }

    def dispatch(
        self,
        callback: Callable[[], Any],
        *,
        deadline_ms: int,
    ) -> DispatchOutcome:
        """Run ``callback`` through the host scheduler and await its mailbox."""

        if not callable(callback):
            raise TypeError("callback must be callable")
        if type(deadline_ms) is not int or deadline_ms <= 0:
            raise ValueError("deadline_ms must be a positive integer")
        if threading.get_ident() == self._gui_thread_id:
            raise DispatcherThreadViolationError(
                "blocking dispatch from the GUI thread would deadlock"
            )

        with self._state_lock:
            if self._closed:
                raise DispatcherClosedError("dispatcher is closed")

        now = time.monotonic()
        request = _Request(
            callback=callback,
            enqueued_at=now,
            deadline_at=now + (deadline_ms / 1_000.0),
        )
        try:
            self._queue.put_nowait(request)
        except queue.Full as exc:
            raise DispatcherQueueFullError("dispatcher FIFO is full") from exc

        remaining = max(0.0, request.deadline_at - time.monotonic())
        if not request.response_event.wait(remaining):
            with request.lock:
                if not request.response_event.is_set():
                    if request.phase == "queued":
                        request.cancelled_before_start = True
                        request.error = DispatcherDeadlineExceededError(
                            phase="queue", execution_state="not_started"
                        )
                    else:
                        request.error = DispatcherDeadlineExceededError(
                            phase=request.phase,
                            execution_state="completion_unknown",
                        )
                    request.response_event.set()

        if request.error is not None:
            raise request.error
        if request.outcome is None:
            raise DispatcherUnavailableError(
                "dispatcher mailbox completed without a result"
            )
        return request.outcome

    def close(self, *, timeout: float = 2.0) -> None:
        """Reject queued work and stop the worker after active work completes."""

        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ValueError("timeout must be a positive number")
        with self._state_lock:
            if self._closed:
                return
            self._closed = True

        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, _Request):
                self._fail_not_started(
                    item, DispatcherClosedError("dispatcher closed before execution")
                )
            self._queue.task_done()

        self._queue.put(_STOP)
        self._worker.join(float(timeout))
        if self._worker.is_alive():
            raise DispatcherCloseTimeoutError(
                "dispatcher worker is waiting for an active GUI callback"
            )

    def _worker_loop(self) -> None:
        self._worker_thread_id = threading.get_ident()
        self._worker_ready.set()
        while True:
            item = self._queue.get()
            try:
                if item is _STOP:
                    return
                if not isinstance(item, _Request):
                    continue
                self._submit_one(item)
            finally:
                self._queue.task_done()

    def _submit_one(self, request: _Request) -> None:
        with request.lock:
            if request.cancelled_before_start:
                return
            if time.monotonic() >= request.deadline_at:
                request.error = DispatcherDeadlineExceededError(
                    phase="queue", execution_state="not_started"
                )
                request.cancelled_before_start = True
                request.response_event.set()
                return
            request.phase = "scheduled"

        def gui_callback() -> None:
            execution_started = time.monotonic()
            with request.lock:
                request.phase = "running"
            value: Any = None
            task_error: DispatcherError | None = None
            try:
                if threading.get_ident() != self._gui_thread_id:
                    raise DispatcherThreadViolationError(
                        "host scheduler executed outside the captured GUI thread"
                    )
                value = request.callback()
            except BaseException as exc:
                if isinstance(exc, DispatcherThreadViolationError):
                    task_error = exc
                else:
                    task_error = DispatcherTaskError(
                        exception_type=type(exc).__name__,
                        safe_message=_safe_exception_message(exc),
                    )
            execution_ms = max(
                0, int((time.monotonic() - execution_started) * 1_000)
            )
            with request.lock:
                request.phase = "completed"
                if not request.response_event.is_set():
                    if task_error is not None:
                        request.error = task_error
                    else:
                        request.outcome = DispatchOutcome(
                            value=value,
                            queue_ms=max(
                                0,
                                int(
                                    (execution_started - request.enqueued_at)
                                    * 1_000
                                ),
                            ),
                            execution_ms=execution_ms,
                        )
                    request.response_event.set()
            request.completion_event.set()

        try:
            self._scheduler(gui_callback)
        except BaseException as exc:
            self._fail_not_started(
                request,
                DispatcherUnavailableError(
                    f"host scheduler rejected callback: {_safe_exception_message(exc)}"
                ),
            )
            return

        # Even if the caller's deadline expires, the worker does not submit a
        # second GUI task until this one really finishes.  M0 has no safe host
        # cancellation primitive.
        request.completion_event.wait()

    @staticmethod
    def _fail_not_started(request: _Request, error: DispatcherError) -> None:
        with request.lock:
            if request.response_event.is_set():
                return
            request.error = error
            request.cancelled_before_start = True
            request.phase = "cancelled"
            request.response_event.set()


def _safe_exception_message(exc: BaseException) -> str:
    try:
        message = str(exc)
    except BaseException:
        message = "exception message unavailable"
    return message[:MAX_ERROR_MESSAGE_CODEPOINTS]


__all__ = [
    "DispatchOutcome",
    "DispatcherCloseTimeoutError",
    "DispatcherClosedError",
    "DispatcherDeadlineExceededError",
    "DispatcherError",
    "DispatcherQueueFullError",
    "DispatcherTaskError",
    "DispatcherThreadViolationError",
    "DispatcherUnavailableError",
    "MAX_PENDING_REQUESTS",
    "MainThreadDispatcher",
]
