"""Tests for gitops-mcp/tools/secret.py — approval wiring smoke tests."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from gitops_mcp.tools._approval import _store


def _clear_store():
    with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
        _store.clear()


class TestSecretCertHostApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    @patch("pathlib.Path.is_file", return_value=True)
    @patch("pathlib.Path.read_bytes", return_value=b"fake-cert")
    def test_cert_host_returns_awaiting_approval(self, mock_rb, mock_isfile):
        from gitops_mcp.tools.secret import secret_cert_host

        result = secret_cert_host("tenant-a", "dev", "/tmp/fake.pem")
        self.assertEqual(result["status"], "awaiting_approval")

    @patch("pathlib.Path.is_file", return_value=True)
    @patch("pathlib.Path.read_bytes", return_value=b"fake-cert")
    def test_cert_host_registers_in_approval_store(self, mock_rb, mock_isfile):
        from gitops_mcp.tools.secret import secret_cert_host

        result = secret_cert_host("tenant-a", "dev", "/tmp/fake.pem")
        exec_id = result["execution_id"]
        self.assertIn(exec_id, _store)

    def test_cert_host_missing_cert_returns_error(self):
        from gitops_mcp.tools.secret import secret_cert_host

        result = secret_cert_host("tenant-a", "dev", "/nonexistent/cert.pem")
        self.assertIn("error", result)


class TestSecretCustomApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    def test_custom_returns_awaiting_approval(self):
        from gitops_mcp.tools.secret import secret_custom

        result = secret_custom("tenant-a", "dev", "my-secret", {"key": "val"})
        self.assertEqual(result["status"], "awaiting_approval")

    def test_custom_registers_in_approval_store(self):
        from gitops_mcp.tools.secret import secret_custom

        result = secret_custom("tenant-a", "dev", "my-secret", {"key": "val"})
        exec_id = result["execution_id"]
        self.assertIn(exec_id, _store)

    def test_custom_redacts_values_in_preview(self):
        from gitops_mcp.tools.secret import secret_custom

        result = secret_custom("tenant-a", "dev", "my-secret", {"password": "supersecret"})
        values_preview = result["secret"]["values_preview"]
        self.assertEqual(values_preview["password"], "***")

    def test_custom_confirm_via_approval_unknown_id(self):
        """Confirm with unknown id raises KeyError — server.py catches it."""
        from gitops_mcp.tools._approval import execute_confirmed

        with self.assertRaises(KeyError):
            execute_confirmed("no-such-id")

    def test_custom_double_confirm_raises(self):
        from gitops_mcp.tools._approval import execute_confirmed
        from gitops_mcp.tools.secret import secret_custom

        result = secret_custom("tenant-a", "dev", "my-secret", {"k": "v"})
        exec_id = result["execution_id"]

        # Patch the inner closure to avoid real Environment/kubeseal calls
        _store[exec_id]["callable"] = lambda: {"status": "created"}

        execute_confirmed(exec_id)
        with self.assertRaises(KeyError):
            execute_confirmed(exec_id)
