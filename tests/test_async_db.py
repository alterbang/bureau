import isolated_env
import asyncio
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

from bureau.core.db import (
    close_db, connect_db, get_db, initialize_journal, run_async,
)


class AsyncDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="bureau-async-db-")
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "test.db"
        initialize_journal(self.path)
        with closing(connect_db(self.path)) as db:
            db.execute("CREATE TABLE values_seen (value TEXT NOT NULL)")

    def test_request_connections_are_scoped_and_closed_explicitly(self):
        first_scope = SimpleNamespace()
        second_scope = SimpleNamespace()
        first = get_db(self.path, first_scope)
        self.assertIs(first, get_db(self.path, first_scope))
        second = get_db(self.path, second_scope)
        self.assertIsNot(first, second)

        close_db(first_scope)
        self.assertFalse(hasattr(first_scope, "_db"))
        with self.assertRaisesRegex(sqlite3.ProgrammingError, "closed database"):
            first.execute("SELECT 1")
        self.assertEqual(second.execute("SELECT 1").fetchone()[0], 1)
        close_db(second_scope)

    def test_worker_owns_connection_and_failed_operation_rolls_back(self):
        caller_thread = threading.get_ident()

        def write_and_read(db):
            worker_thread = threading.get_ident()
            db.execute("INSERT INTO values_seen VALUES ('committed')")
            value = db.execute("SELECT value FROM values_seen").fetchone()["value"]
            return worker_thread, value

        worker_thread, value = asyncio.run(run_async(self.path, write_and_read))
        self.assertNotEqual(worker_thread, caller_thread)
        self.assertEqual(value, "committed")

        def fail_after_write(db):
            db.execute("INSERT INTO values_seen VALUES ('rolled back')")
            raise RuntimeError("transaction failure")

        with self.assertRaisesRegex(RuntimeError, "transaction failure"):
            asyncio.run(run_async(self.path, fail_after_write))
        with closing(connect_db(self.path)) as db:
            rows = db.execute("SELECT value FROM values_seen").fetchall()
        self.assertEqual([row["value"] for row in rows], ["committed"])

    def test_loop_advances_while_worker_waits_for_sqlite_lock(self):
        blocker = connect_db(self.path)
        blocker.execute("BEGIN IMMEDIATE")
        ticks = []

        def write(db):
            db.execute("INSERT INTO values_seen VALUES ('after lock')")

        async def run_contended_write():
            operation = asyncio.create_task(run_async(self.path, write))
            for _ in range(5):
                await asyncio.sleep(0.01)
                ticks.append(True)
            self.assertFalse(operation.done())
            blocker.commit()
            await operation

        try:
            asyncio.run(run_contended_write())
        finally:
            blocker.close()
        self.assertEqual(len(ticks), 5)
        with closing(connect_db(self.path)) as db:
            count = db.execute(
                "SELECT COUNT(*) FROM values_seen WHERE value = 'after lock'",
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_concurrent_transactions_commit_once_each(self):
        def insert(value):
            def operation(db):
                db.execute("BEGIN IMMEDIATE")
                db.execute("INSERT INTO values_seen VALUES (?)", (str(value),))
            return operation

        async def run_writes():
            await asyncio.gather(
                *(run_async(self.path, insert(value)) for value in range(12))
            )

        asyncio.run(run_writes())
        with closing(connect_db(self.path)) as db:
            values = db.execute("SELECT value FROM values_seen").fetchall()
        self.assertCountEqual([row["value"] for row in values],
                              [str(value) for value in range(12)])

    def test_cursor_result_is_rejected_and_write_rolled_back(self):
        with self.assertRaisesRegex(TypeError, "connections or cursors"):
            asyncio.run(run_async(
                self.path,
                lambda db: db.execute("INSERT INTO values_seen VALUES ('invalid')"),
            ))
        with closing(connect_db(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM values_seen").fetchone()[0], 0)

    def test_nested_cursor_result_is_rejected_and_write_rolled_back(self):
        def operation(db):
            cursor = db.execute("INSERT INTO values_seen VALUES ('invalid')")
            return {"nested": [cursor]}

        with self.assertRaisesRegex(TypeError, "connections or cursors"):
            asyncio.run(run_async(self.path, operation))
        with closing(connect_db(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM values_seen").fetchone()[0], 0)

    def test_cancelling_wait_does_not_cancel_worker_commit_or_retry(self):
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def write_then_wait(db):
            try:
                db.execute("INSERT INTO values_seen VALUES ('one commit')")
                started.set()
                if not release.wait(5):
                    raise TimeoutError("test release timed out")
            finally:
                finished.set()

        async def cancel_waiter():
            pending = asyncio.create_task(run_async(self.path, write_then_wait))
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
            release.set()
            self.assertTrue(await asyncio.to_thread(finished.wait, 2))
            deadline = asyncio.get_running_loop().time() + 2
            while True:
                count = await asyncio.to_thread(self._count_committed_write)
                if count:
                    break
                if asyncio.get_running_loop().time() >= deadline:
                    self.fail("il worker non ha completato la transazione")
                await asyncio.sleep(0.01)

        asyncio.run(cancel_waiter())
        count = self._count_committed_write()
        self.assertEqual(count, 1)

    def _count_committed_write(self):
        with closing(connect_db(self.path)) as db:
            return db.execute(
                "SELECT COUNT(*) FROM values_seen WHERE value = 'one commit'",
            ).fetchone()[0]

