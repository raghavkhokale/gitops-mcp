"""Comprehensive tests for gitops-mcp/tools/_approval.py."""

from __future__ import annotations

import threading
import time
import unittest
from unittest.mock import patch as mock_patch

from gitops_mcp.tools._approval import (
    _evict_expired,
    _store,
    execute_confirmed,
    get_pending,
    register_pending,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _noop() -> dict:
    return {"status": "ok"}


def _raising():
    raise RuntimeError("boom")


# ---------------------------------------------------------------------------
# Test cases
# ---------------------------------------------------------------------------


class TestRegisterAndConfirmHappyPath(unittest.TestCase):
    def setUp(self):
        # Clear the shared store between tests
        with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
            _store.clear()

    def test_register_returns_string_id(self):
        exec_id = register_pending(_noop, {"action": "test"})
        self.assertIsInstance(exec_id, str)
        self.assertGreater(len(exec_id), 10)  # UUID-style

    def test_register_stores_entry(self):
        exec_id = register_pending(_noop, {"action": "test"})
        self.assertIn(exec_id, _store)

    def test_confirm_happy_path(self):
        exec_id = register_pending(_noop, {"action": "test"})
        result = execute_confirmed(exec_id)
        self.assertEqual(result, {"status": "ok"})

    def test_confirm_removes_from_store(self):
        exec_id = register_pending(_noop, {"action": "test"})
        execute_confirmed(exec_id)
        self.assertNotIn(exec_id, _store)

    def test_confirm_runs_the_callable(self):
        call_count = []

        def _fn():
            call_count.append(1)
            return {"called": True}

        exec_id = register_pending(_fn, {"action": "fn"})
        result = execute_confirmed(exec_id)
        self.assertEqual(len(call_count), 1)
        self.assertTrue(result["called"])


class TestDoubleConfirmRaises(unittest.TestCase):
    def setUp(self):
        with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
            _store.clear()

    def test_double_confirm_raises_key_error(self):
        exec_id = register_pending(_noop, {"action": "test"})
        execute_confirmed(exec_id)
        with self.assertRaises(KeyError):
            execute_confirmed(exec_id)

    def test_error_message_contains_execution_id(self):
        exec_id = register_pending(_noop, {"action": "test"})
        execute_confirmed(exec_id)
        try:
            execute_confirmed(exec_id)
            self.fail("Expected KeyError")
        except KeyError as e:
            self.assertIn(exec_id, str(e))


class TestUnknownIdRaises(unittest.TestCase):
    def setUp(self):
        with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
            _store.clear()

    def test_unknown_id_raises(self):
        with self.assertRaises(KeyError):
            execute_confirmed("nonexistent-id-xyz")

    def test_unknown_id_error_mentions_id(self):
        bad_id = "totally-bogus"
        try:
            execute_confirmed(bad_id)
            self.fail("Expected KeyError")
        except KeyError as e:
            self.assertIn(bad_id, str(e))


class TestTTLExpiry(unittest.TestCase):
    def setUp(self):
        with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
            _store.clear()

    def test_expired_entry_raises(self):
        exec_id = register_pending(_noop, {"action": "test"}, ttl_seconds=0)
        # Even 0-second TTL: elapsed will be >= 0 > 0, so it should expire
        # Give a tiny sleep to ensure monotonic clock advances past 0
        time.sleep(0.01)
        with self.assertRaises(KeyError) as ctx:
            execute_confirmed(exec_id)
        self.assertIn("expired", str(ctx.exception))

    def test_expired_entry_removed_from_store(self):
        exec_id = register_pending(_noop, {"action": "test"}, ttl_seconds=0)
        time.sleep(0.01)
        try:
            execute_confirmed(exec_id)
        except KeyError:
            pass
        self.assertNotIn(exec_id, _store)

    def test_non_expired_entry_executes_normally(self):
        exec_id = register_pending(_noop, {"action": "test"}, ttl_seconds=60)
        result = execute_confirmed(exec_id)
        self.assertEqual(result["status"], "ok")

    def test_evict_expired_removes_stale_entries(self):
        id1 = register_pending(_noop, {"a": 1}, ttl_seconds=0)
        id2 = register_pending(_noop, {"b": 2}, ttl_seconds=3600)
        time.sleep(0.01)
        count = _evict_expired()
        self.assertGreaterEqual(count, 1)
        self.assertNotIn(id1, _store)
        self.assertIn(id2, _store)


class TestGetPending(unittest.TestCase):
    def setUp(self):
        with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
            _store.clear()

    def test_get_pending_returns_preview(self):
        preview = {"action": "test", "command": "kubectl delete pod x"}
        exec_id = register_pending(_noop, preview)
        result = get_pending(exec_id)
        self.assertEqual(result, preview)

    def test_get_pending_does_not_remove_entry(self):
        exec_id = register_pending(_noop, {"a": 1})
        get_pending(exec_id)
        self.assertIn(exec_id, _store)

    def test_get_pending_unknown_returns_none(self):
        self.assertIsNone(get_pending("no-such-id"))

    def test_get_pending_expired_returns_none(self):
        exec_id = register_pending(_noop, {"a": 1}, ttl_seconds=0)
        time.sleep(0.01)
        self.assertIsNone(get_pending(exec_id))


class TestAuditLogging(unittest.TestCase):
    def setUp(self):
        with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
            _store.clear()

    def test_confirmed_execution_is_logged(self):
        import gitops_mcp.tools._approval as _approval_mod

        exec_id = register_pending(_noop, {"action": "logged_test"})
        with mock_patch.object(_approval_mod.audit_log, "info") as mock_info:
            execute_confirmed(exec_id)
            mock_info.assert_called_once()
            logged = mock_info.call_args[0][0]
            self.assertIn("confirmed_execution", logged)
            self.assertIn(exec_id, logged)


class TestThreadSafety(unittest.TestCase):
    """Smoke test: concurrent registrations and confirmations don't corrupt state."""

    def setUp(self):
        with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
            _store.clear()

    def test_concurrent_register_and_confirm(self):
        results = []
        errors = []
        ids = []
        lock = threading.Lock()

        def _worker(n: int):
            try:
                val = {"n": n}
                fn = lambda v=n: {"n": v}  # noqa: E731
                exec_id = register_pending(fn, val)
                with lock:
                    ids.append(exec_id)
                result = execute_confirmed(exec_id)
                with lock:
                    results.append(result)
            except Exception as e:
                with lock:
                    errors.append(e)

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Thread errors: {errors}")
        self.assertEqual(len(results), 20)

    def test_concurrent_double_confirm_only_one_succeeds(self):
        """Two threads racing to confirm the same id: exactly one wins."""
        exec_id = register_pending(_noop, {"action": "race"})
        successes = []
        failures = []
        lock = threading.Lock()

        def _try_confirm():
            try:
                result = execute_confirmed(exec_id)
                with lock:
                    successes.append(result)
            except KeyError:
                with lock:
                    failures.append(True)

        t1 = threading.Thread(target=_try_confirm)
        t2 = threading.Thread(target=_try_confirm)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(len(successes), 1, "Exactly one thread should succeed")
        self.assertEqual(len(failures), 1, "Exactly one thread should fail with KeyError")


if __name__ == "__main__":
    unittest.main()
