from __future__ import annotations

import queue
import threading
import time
import unittest

from spikes.m0.main_thread_dispatcher import (
    DispatcherDeadlineExceededError,
    DispatcherTaskError,
    DispatcherThreadViolationError,
    DispatcherUnavailableError,
    MainThreadDispatcher,
)


class _FakeGuiScheduler:
    def __init__(self) -> None:
        self._queue: queue.Queue[object] = queue.Queue()
        self._stop = object()
        self.ready = threading.Event()
        self.thread_id: int | None = None
        self.schedule_callers: list[int] = []
        self.thread = threading.Thread(target=self._run, name="fake-ads-gui", daemon=True)
        self.thread.start()
        if not self.ready.wait(1.0):
            raise RuntimeError("fake GUI did not start")

    def schedule(self, callback: object) -> None:
        self.schedule_callers.append(threading.get_ident())
        self._queue.put(callback)

    def run_on_gui(self, callback: object) -> None:
        self._queue.put(callback)

    def close(self) -> None:
        self._queue.put(self._stop)
        self.thread.join(1.0)

    def _run(self) -> None:
        self.thread_id = threading.get_ident()
        self.ready.set()
        while True:
            item = self._queue.get()
            try:
                if item is self._stop:
                    return
                item()
            finally:
                self._queue.task_done()


class MainThreadDispatcherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gui = _FakeGuiScheduler()
        assert self.gui.thread_id is not None
        self.dispatcher = MainThreadDispatcher(
            self.gui.schedule,
            gui_thread_id=self.gui.thread_id,
            backend="fake.execute_in_main_thread",
            private_api=False,
        )

    def tearDown(self) -> None:
        self.dispatcher.close()
        self.gui.close()

    def test_probe_reports_isolated_capability(self) -> None:
        probe = self.dispatcher.probe()
        self.assertTrue(probe["available"])
        self.assertEqual("fake.execute_in_main_thread", probe["backend"])
        self.assertFalse(probe["private_api"])
        self.assertEqual(self.gui.thread_id, probe["gui_thread_id"])
        self.assertEqual(1, probe["gui_concurrency"])

    def test_consecutive_calls_return_structured_values_from_gui_thread(self) -> None:
        values = []
        for sequence in range(3):
            outcome = self.dispatcher.dispatch(
                lambda sequence=sequence: {
                    "sequence": sequence,
                    "thread_id": threading.get_ident(),
                },
                deadline_ms=1_000,
            )
            values.append(outcome.value)
            self.assertGreaterEqual(outcome.queue_ms, 0)
            self.assertGreaterEqual(outcome.execution_ms, 0)

        self.assertEqual([0, 1, 2], [item["sequence"] for item in values])
        self.assertEqual(
            {self.gui.thread_id}, {item["thread_id"] for item in values}
        )
        self.assertNotIn(self.gui.thread_id, self.gui.schedule_callers)

    def test_task_exception_is_marshaled_without_traceback(self) -> None:
        def fail() -> None:
            raise ValueError("safe-probe-error")

        with self.assertRaises(DispatcherTaskError) as captured:
            self.dispatcher.dispatch(fail, deadline_ms=1_000)
        self.assertEqual("ValueError", captured.exception.exception_type)
        self.assertEqual("safe-probe-error", captured.exception.safe_message)
        self.assertNotIn("Traceback", str(captured.exception))

    def test_concurrent_callers_are_serialized(self) -> None:
        active = 0
        maximum_active = 0
        state_lock = threading.Lock()
        results: dict[int, int] = {}

        def make_callback(value: int):
            def callback() -> int:
                nonlocal active, maximum_active
                with state_lock:
                    active += 1
                    maximum_active = max(maximum_active, active)
                time.sleep(0.01)
                with state_lock:
                    active -= 1
                return value

            return callback

        def caller(value: int) -> None:
            outcome = self.dispatcher.dispatch(
                make_callback(value), deadline_ms=2_000
            )
            results[value] = outcome.value

        callers = [threading.Thread(target=caller, args=(value,)) for value in range(5)]
        for item in callers:
            item.start()
        for item in callers:
            item.join(2.0)

        self.assertTrue(all(not item.is_alive() for item in callers))
        self.assertEqual(1, maximum_active)
        self.assertEqual({value: value for value in range(5)}, results)

    def test_blocking_dispatch_from_gui_thread_is_rejected(self) -> None:
        done = threading.Event()
        captured: list[BaseException] = []

        def gui_attempt() -> None:
            try:
                self.dispatcher.dispatch(lambda: None, deadline_ms=1_000)
            except BaseException as exc:
                captured.append(exc)
            finally:
                done.set()

        self.gui.run_on_gui(gui_attempt)
        self.assertTrue(done.wait(1.0))
        self.assertEqual(1, len(captured))
        self.assertIsInstance(captured[0], DispatcherThreadViolationError)

    def test_running_timeout_reports_completion_unknown_and_recovers(self) -> None:
        release = threading.Event()

        def slow() -> str:
            release.wait(1.0)
            return "finished"

        timer = threading.Timer(0.15, release.set)
        timer.start()
        try:
            with self.assertRaises(DispatcherDeadlineExceededError) as captured:
                self.dispatcher.dispatch(slow, deadline_ms=50)
            self.assertEqual("completion_unknown", captured.exception.execution_state)
            release.wait(1.0)
            outcome = self.dispatcher.dispatch(lambda: "next", deadline_ms=1_000)
            self.assertEqual("next", outcome.value)
        finally:
            timer.cancel()
            release.set()

    def test_from_ads_fails_closed_outside_pde(self) -> None:
        with self.assertRaises(DispatcherUnavailableError):
            MainThreadDispatcher.from_ads()


if __name__ == "__main__":
    unittest.main()
