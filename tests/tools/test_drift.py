"""Tests for gitops-mcp/tools/drift.py — approval wiring smoke tests."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from gitops_mcp.tools._approval import _store, execute_confirmed


def _clear_store():
    with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
        _store.clear()


class TestDriftReconcileApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    def test_reconcile_missing_csr_returns_error(self):
        from gitops_mcp.tools.drift import drift_reconcile

        # CSR path won't exist for a fake tenant
        result = drift_reconcile("nonexistent-tenant", "dev")
        self.assertIn("error", result)

    def test_reconcile_clean_environment_returns_clean(self):
        from gitops_mcp.tools.drift import drift_reconcile

        # Patch drift_detect to return no findings
        with patch("gitops_mcp.tools.drift.drift_detect", return_value={
            "tenant": "tenant-a", "environment": "dev",
            "findings": [], "finding_count": 0,
            "csr_path": "/tmp/fake-csr",
        }):
            result = drift_reconcile("tenant-a", "dev")
            self.assertEqual(result["status"], "clean")

    def test_reconcile_with_findings_returns_awaiting_approval(self):
        from gitops_mcp.tools.drift import drift_reconcile

        with patch("gitops_mcp.tools.drift.drift_detect", return_value={
            "tenant": "tenant-a", "environment": "dev",
            "finding_count": 1,
            "csr_path": "/tmp/fake-csr",
            "findings": [{
                "category": "stale_file",
                "severity": "warning",
                "description": "Stale file: foo.old",
                "file": "/tmp/foo.old",
            }],
        }):
            result = drift_reconcile("tenant-a", "dev")
            self.assertEqual(result["status"], "awaiting_approval")

    def test_reconcile_registers_in_approval_store(self):
        from gitops_mcp.tools.drift import drift_reconcile

        with patch("gitops_mcp.tools.drift.drift_detect", return_value={
            "tenant": "tenant-a", "environment": "dev",
            "finding_count": 1,
            "csr_path": "/tmp/fake-csr",
            "findings": [{
                "category": "stale_file",
                "severity": "warning",
                "description": "Stale: foo.old",
                "file": "/tmp/foo.old",
            }],
        }):
            result = drift_reconcile("tenant-a", "dev")
            exec_id = result["execution_id"]
            self.assertIn(exec_id, _store)

    def test_reconcile_confirm_unknown_id_raises(self):
        with self.assertRaises(KeyError):
            execute_confirmed("no-such-drift-id")

    def test_reconcile_confirm_runs_actions(self):
        from gitops_mcp.tools.drift import drift_reconcile
        import subprocess

        with patch("gitops_mcp.tools.drift.drift_detect", return_value={
            "tenant": "tenant-a", "environment": "dev",
            "finding_count": 1,
            "csr_path": "/tmp/fake-csr",
            "findings": [{
                "category": "stale_file",
                "severity": "warning",
                "description": "Stale: foo.old",
                "file": "/tmp/foo.old",
            }],
        }):
            result = drift_reconcile("tenant-a", "dev")
            exec_id = result["execution_id"]

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stderr="")
            confirm = execute_confirmed(exec_id)
            self.assertEqual(confirm["status"], "completed")
            self.assertIn("results", confirm)

    def test_reconcile_double_confirm_raises(self):
        from gitops_mcp.tools.drift import drift_reconcile

        with patch("gitops_mcp.tools.drift.drift_detect", return_value={
            "tenant": "tenant-a", "environment": "dev",
            "finding_count": 1,
            "csr_path": "/tmp/fake-csr",
            "findings": [{
                "category": "stale_file",
                "severity": "warning",
                "description": "Stale: foo.old",
                "file": "/tmp/foo.old",
            }],
        }):
            result = drift_reconcile("tenant-a", "dev")
            exec_id = result["execution_id"]

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stderr="")
            execute_confirmed(exec_id)
            with self.assertRaises(KeyError):
                execute_confirmed(exec_id)
