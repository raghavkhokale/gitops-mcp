"""Tests for gitops-mcp/tools/cluster.py — specifically the approval wiring."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from gitops_mcp.tools._approval import _store
from gitops_mcp.tools._approval import execute_confirmed


def _clear_store():
    with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
        _store.clear()


class TestClusterExecRegistersApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    def test_cluster_exec_returns_awaiting_approval(self):
        from gitops_mcp.tools.cluster import cluster_exec

        result = cluster_exec("kubectl delete pod foo -n <namespace>", "Remove stuck pod")
        self.assertEqual(result["status"], "awaiting_approval")

    def test_cluster_exec_returns_execution_id(self):
        from gitops_mcp.tools.cluster import cluster_exec

        result = cluster_exec("kubectl delete pod foo -n <namespace>", "Remove stuck pod")
        self.assertIn("execution_id", result)

    def test_cluster_exec_stores_in_approval(self):
        from gitops_mcp.tools.cluster import cluster_exec

        result = cluster_exec("kubectl delete pod foo -n <namespace>", "Remove stuck pod")
        exec_id = result["execution_id"]
        self.assertIn(exec_id, _store)

    def test_cluster_exec_rejects_read_only_commands(self):
        from gitops_mcp.tools.cluster import cluster_exec

        result = cluster_exec("kubectl get pods -n <namespace>", "List pods")
        self.assertIn("error", result)

    def test_cluster_exec_rejects_blocked_patterns(self):
        from gitops_mcp.tools.cluster import cluster_exec

        result = cluster_exec("kubectl delete namespace <namespace>", "Delete namespace")
        self.assertEqual(result["status"], "blocked")

    def test_cluster_exec_rejects_empty_command(self):
        from gitops_mcp.tools.cluster import cluster_exec

        result = cluster_exec("", "Empty")
        self.assertIn("error", result)

    def test_cluster_exec_rejects_argocd_cli(self):
        from gitops_mcp.tools.cluster import cluster_exec

        result = cluster_exec("argocd app sync foo", "Sync ArgoCD app")
        self.assertIn("error", result)


class TestClusterExecConfirmWiresApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    @patch("gitops_mcp.tools.cluster._active_session", {"cluster_name": "test-cluster"})
    @patch("gitops_mcp.utils.common.run_cmd", return_value="pod deleted")
    def test_confirm_executes_command(self, mock_run):
        from gitops_mcp.tools.cluster import cluster_exec, cluster_exec_confirm

        result = cluster_exec("kubectl delete pod foo -n <namespace>", "Remove stuck pod")
        exec_id = result["execution_id"]

        confirm = cluster_exec_confirm(exec_id)
        self.assertEqual(confirm["status"], "executed")
        self.assertIn("output", confirm)

    def test_confirm_unknown_id_returns_error(self):
        from gitops_mcp.tools.cluster import cluster_exec_confirm

        result = cluster_exec_confirm("bogus-id-xyz")
        self.assertIn("error", result)

    @patch("gitops_mcp.utils.common.run_cmd", return_value="done")
    def test_confirm_removes_from_store(self, mock_run):
        from gitops_mcp.tools.cluster import cluster_exec, cluster_exec_confirm

        result = cluster_exec("kubectl delete pod foo -n <namespace>", "Remove stuck pod")
        exec_id = result["execution_id"]
        cluster_exec_confirm(exec_id)
        self.assertNotIn(exec_id, _store)

    def test_double_confirm_returns_error(self):
        from gitops_mcp.tools.cluster import cluster_exec, cluster_exec_confirm

        with patch("gitops_mcp.utils.common.run_cmd", return_value="ok"):
            result = cluster_exec("kubectl delete pod foo -n <namespace>", "desc")
            exec_id = result["execution_id"]
            cluster_exec_confirm(exec_id)
            second = cluster_exec_confirm(exec_id)
            self.assertIn("error", second)


class TestClusterQuery(unittest.TestCase):
    @patch("gitops_mcp.utils.common.run_cmd", return_value="pod/foo Running")
    def test_query_read_only_succeeds(self, mock_run):
        from gitops_mcp.tools.cluster import cluster_query

        result = cluster_query("kubectl get pods -n <namespace>")
        self.assertIn("output", result)

    def test_query_rejects_mutating_commands(self):
        from gitops_mcp.tools.cluster import cluster_query

        result = cluster_query("kubectl delete pod foo -n <namespace>")
        self.assertIn("error", result)

    def test_query_rejects_argocd_cli(self):
        from gitops_mcp.tools.cluster import cluster_query

        result = cluster_query("argocd app list")
        self.assertIn("error", result)

    def test_query_empty_command(self):
        from gitops_mcp.tools.cluster import cluster_query

        result = cluster_query("")
        self.assertIn("error", result)
