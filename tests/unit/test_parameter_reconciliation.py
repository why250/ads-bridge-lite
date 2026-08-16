from __future__ import annotations

import json
import multiprocessing
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.catalog import CatalogReference  # noqa: E402
from ads_bridge.parameter_reconciliation import (  # noqa: E402
    AtomicParameterWriteReconciliationStore,
    ParameterReconciliationStoreError,
)
from ads_bridge.parameter_validation import ParameterTarget  # noqa: E402

REQUEST_ID = "20000000-0000-4000-8000-000000000001"
OTHER_REQUEST_ID = "20000000-0000-4000-8000-000000000002"
REQUEST_SHA256 = "1" * 64
OTHER_REQUEST_SHA256 = "2" * 64
VIEW = CatalogReference("/tmp/M4Fixture_wrk", "M4Fixture_lib", "Top", "schematic")
DEFINITION = CatalogReference("/tmp/M4Fixture_wrk", "ads_simulation", "V_DC", "symbol")
TARGET = ParameterTarget(VIEW, "V1", "Vdc", DEFINITION)
OTHER_TARGET = ParameterTarget(VIEW, "V2", "Vdc", DEFINITION)


def _reserve_in_process(
    state_file: str,
    target: ParameterTarget,
    request_id: str,
    request_sha256: str,
    ready: Any,
    start: Any,
    results: Any,
) -> None:
    ready.set()
    start.wait(10)
    try:
        blocker = AtomicParameterWriteReconciliationStore(state_file).reserve(
            target,
            request_id,
            request_sha256,
        )
        results.put(("ok", blocker))
    except BaseException as exc:
        results.put(("error", type(exc).__name__))


class AtomicParameterWriteReconciliationStoreTests(unittest.TestCase):
    def _store(self, root: Path) -> AtomicParameterWriteReconciliationStore:
        private = root / "reconciliation"
        private.mkdir(mode=0o700)
        if os.name == "posix":
            private.chmod(0o700)
        return AtomicParameterWriteReconciliationStore(private / "parameter-write.json")

    def test_reservation_survives_restart_and_binds_request_digest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state_file = Path(directory) / "reconciliation" / "parameter-write.json"
            first = self._store(Path(directory))

            self.assertIsNone(first.reserve(TARGET, REQUEST_ID, REQUEST_SHA256))
            self.assertEqual(first.blocked_by(TARGET), REQUEST_ID)
            restarted = AtomicParameterWriteReconciliationStore(state_file)
            self.assertEqual(restarted.blocked_by(TARGET), REQUEST_ID)
            self.assertEqual(
                restarted.reserve(TARGET, OTHER_REQUEST_ID, OTHER_REQUEST_SHA256),
                REQUEST_ID,
            )
            self.assertEqual(
                restarted.reserve(TARGET, REQUEST_ID, OTHER_REQUEST_SHA256),
                REQUEST_ID,
            )
            with self.assertRaises(ParameterReconciliationStoreError):
                restarted.finalize_succeeded(TARGET, REQUEST_ID, OTHER_REQUEST_SHA256)
            with self.assertRaises(ParameterReconciliationStoreError):
                restarted.finalize_succeeded(TARGET, OTHER_REQUEST_ID, REQUEST_SHA256)
            restarted.finalize_succeeded(TARGET, REQUEST_ID, REQUEST_SHA256)
            self.assertIsNone(AtomicParameterWriteReconciliationStore(state_file).blocked_by(TARGET))

    def test_request_identity_cannot_bind_to_two_targets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            store.reserve(TARGET, REQUEST_ID, REQUEST_SHA256)
            with self.assertRaises(ParameterReconciliationStoreError):
                store.reserve(OTHER_TARGET, REQUEST_ID, REQUEST_SHA256)
            self.assertIsNone(store.blocked_by(OTHER_TARGET))

    def test_no_change_finalize_is_canonical_and_increments_generation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            self.assertFalse(store.state_file.exists())
            self.assertFalse(store.lock_file.exists())
            store.reserve(TARGET, REQUEST_ID, REQUEST_SHA256)
            first = json.loads(store.state_file.read_text(encoding="ascii"))
            store.finalize_no_change(TARGET, REQUEST_ID, REQUEST_SHA256)

            decoded = json.loads(store.state_file.read_text(encoding="ascii"))
            self.assertEqual(decoded["schema"], "ads-bridge-parameter-reconciliation/1")
            self.assertEqual(first["generation"], 1)
            self.assertEqual(decoded["generation"], 2)
            self.assertEqual(decoded["entries"], [])
            expected = json.dumps(decoded, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n"
            self.assertEqual(store.state_file.read_text(encoding="ascii"), expected)

    def test_construction_has_no_side_effect_and_rejects_non_normal_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state_file = Path(directory) / "missing" / "parameter-write.json"
            store = AtomicParameterWriteReconciliationStore(state_file)
            self.assertFalse(state_file.parent.exists())
            self.assertIsNone(store.blocked_by(TARGET))
            self.assertTrue(state_file.parent.exists())
            self.assertTrue(store.lock_file.exists())
        with self.assertRaises(ValueError):
            AtomicParameterWriteReconciliationStore("relative.json")

    def test_corrupt_duplicate_tampered_and_oversize_state_fail_closed(self) -> None:
        cases = (
            b"{}",
            b'{"schema":"ads-bridge-parameter-reconciliation/1","generation":0,"entries":[],"entries":[]}',
            b'{"schema":"ads-bridge-parameter-reconciliation/1","generation":0,"entries":['
            b'{"target_sha256":"' + b"0" * 64 + b'","target":{},'
            b'"request_id":"20000000-0000-4000-8000-000000000001",'
            b'"request_sha256":"' + b"1" * 64 + b'"}]}',
            b"x" * (64 * 1024 + 1),
        )
        for index, content in enumerate(cases):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                store = self._store(Path(directory))
                store.state_file.write_bytes(content)
                if os.name == "posix":
                    store.state_file.chmod(0o600)
                with self.assertRaises(ParameterReconciliationStoreError):
                    store.blocked_by(TARGET)

    @unittest.skipUnless(os.name == "posix", "exact POSIX owner/mode/link checks")
    def test_unsafe_parent_state_and_lock_nodes_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = self._store(root)
            store.state_file.write_text("{}", encoding="ascii")
            store.state_file.chmod(0o644)
            with self.assertRaises(ParameterReconciliationStoreError):
                store.blocked_by(TARGET)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = self._store(root)
            store.state_file.write_text("{}", encoding="ascii")
            store.state_file.chmod(0o600)
            os.link(store.state_file, root / "second-link")
            with self.assertRaises(ParameterReconciliationStoreError):
                store.blocked_by(TARGET)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private = root / "reconciliation"
            private.mkdir(mode=0o700)
            private.chmod(0o700)
            destination = root / "destination.json"
            destination.write_text("{}", encoding="ascii")
            destination.chmod(0o600)
            state_file = private / "parameter-write.json"
            state_file.symlink_to(destination)
            store = AtomicParameterWriteReconciliationStore(state_file)
            with self.assertRaises(ParameterReconciliationStoreError):
                store.blocked_by(TARGET)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = self._store(root)
            store.lock_file.write_text("", encoding="ascii")
            store.lock_file.chmod(0o644)
            with self.assertRaises(ParameterReconciliationStoreError):
                store.blocked_by(TARGET)

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            store.state_file.parent.chmod(0o755)
            with self.assertRaises(ParameterReconciliationStoreError):
                store.blocked_by(TARGET)

    @unittest.skipUnless(os.name == "posix", "symlink-safe directory creation is POSIX production behavior")
    def test_missing_parent_refuses_symlink_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            real = root / "real"
            real.mkdir(mode=0o700)
            real.chmod(0o700)
            alias = root / "alias"
            alias.symlink_to(real, target_is_directory=True)
            store = AtomicParameterWriteReconciliationStore(alias / "state" / "journal.json")
            with self.assertRaises(ParameterReconciliationStoreError):
                store.blocked_by(TARGET)
            self.assertFalse((real / "state").exists())

    def test_atomic_replace_failure_preserves_previous_journal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            store.reserve(TARGET, REQUEST_ID, REQUEST_SHA256)
            previous = store.state_file.read_bytes()
            with (
                mock.patch(
                    "ads_bridge.parameter_reconciliation.os.replace",
                    side_effect=OSError("injected replace failure"),
                ),
                self.assertRaises(ParameterReconciliationStoreError),
            ):
                store.reserve(OTHER_TARGET, OTHER_REQUEST_ID, OTHER_REQUEST_SHA256)
            self.assertEqual(store.state_file.read_bytes(), previous)
            self.assertEqual(store.blocked_by(TARGET), REQUEST_ID)
            self.assertIsNone(store.blocked_by(OTHER_TARGET))
            self.assertEqual(tuple(store.state_file.parent.glob(".reconciliation-*.tmp")), ())

    @unittest.skipUnless(os.name == "posix", "production cross-process locking requires flock")
    def test_concurrent_processes_do_not_lose_distinct_reservations(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            state_file = os.fspath(store.state_file)
            context: Any = multiprocessing.get_context("fork")
            ready = (context.Event(), context.Event())
            start = context.Event()
            results = context.Queue()
            processes = (
                context.Process(
                    target=_reserve_in_process,
                    args=(state_file, TARGET, REQUEST_ID, REQUEST_SHA256, ready[0], start, results),
                ),
                context.Process(
                    target=_reserve_in_process,
                    args=(
                        state_file,
                        OTHER_TARGET,
                        OTHER_REQUEST_ID,
                        OTHER_REQUEST_SHA256,
                        ready[1],
                        start,
                        results,
                    ),
                ),
            )
            for process in processes:
                process.start()
            self.assertTrue(ready[0].wait(10))
            self.assertTrue(ready[1].wait(10))
            start.set()
            outcomes = [results.get(timeout=10), results.get(timeout=10)]
            for process in processes:
                process.join(10)
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(outcomes.count(("ok", None)), 2)
            restarted = AtomicParameterWriteReconciliationStore(state_file)
            self.assertEqual(restarted.blocked_by(TARGET), REQUEST_ID)
            self.assertEqual(restarted.blocked_by(OTHER_TARGET), OTHER_REQUEST_ID)

    @unittest.skipUnless(os.name == "posix", "production cross-process locking requires flock")
    def test_concurrent_same_target_has_one_winner_and_one_blocker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            state_file = os.fspath(store.state_file)
            context: Any = multiprocessing.get_context("fork")
            ready = (context.Event(), context.Event())
            start = context.Event()
            results = context.Queue()
            processes = (
                context.Process(
                    target=_reserve_in_process,
                    args=(state_file, TARGET, REQUEST_ID, REQUEST_SHA256, ready[0], start, results),
                ),
                context.Process(
                    target=_reserve_in_process,
                    args=(
                        state_file,
                        TARGET,
                        OTHER_REQUEST_ID,
                        OTHER_REQUEST_SHA256,
                        ready[1],
                        start,
                        results,
                    ),
                ),
            )
            for process in processes:
                process.start()
            self.assertTrue(ready[0].wait(10))
            self.assertTrue(ready[1].wait(10))
            start.set()
            outcomes = [results.get(timeout=10), results.get(timeout=10)]
            for process in processes:
                process.join(10)
                self.assertEqual(process.exitcode, 0)
            self.assertIn(("ok", None), outcomes)
            blockers = [blocker for status, blocker in outcomes if status == "ok" and blocker is not None]
            self.assertEqual(len(blockers), 1)
            self.assertIn(blockers[0], {REQUEST_ID, OTHER_REQUEST_ID})

    def test_threaded_distinct_reservations_are_serialized_on_all_hosts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            barrier = threading.Barrier(3)
            failures: list[BaseException] = []

            def reserve(target: ParameterTarget, request_id: str, request_sha256: str) -> None:
                barrier.wait()
                try:
                    store.reserve(target, request_id, request_sha256)
                except BaseException as exc:
                    failures.append(exc)

            threads = (
                threading.Thread(target=reserve, args=(TARGET, REQUEST_ID, REQUEST_SHA256)),
                threading.Thread(
                    target=reserve,
                    args=(OTHER_TARGET, OTHER_REQUEST_ID, OTHER_REQUEST_SHA256),
                ),
            )
            for thread in threads:
                thread.start()
            barrier.wait()
            for thread in threads:
                thread.join(10)
                self.assertFalse(thread.is_alive())
            self.assertEqual(failures, [])
            self.assertEqual(store.blocked_by(TARGET), REQUEST_ID)
            self.assertEqual(store.blocked_by(OTHER_TARGET), OTHER_REQUEST_ID)


if __name__ == "__main__":
    unittest.main()
