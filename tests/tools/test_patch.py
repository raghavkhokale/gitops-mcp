"""Tests for gitops-mcp/tools/patch.py — approval wiring smoke tests."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from gitops_mcp.tools._approval import _store, execute_confirmed


def _clear_store():
    with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
        _store.clear()


class TestPatchKustApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    @patch("gitops_mcp.tools.patch._approval.register_pending", wraps=None)
    def test_patch_kust_returns_awaiting_approval(self, _mock):
        from gitops_mcp.tools.patch import patch_kust

        result = patch_kust("tenant-a", "dev", "my-patch.yaml")
        self.assertEqual(result["status"], "awaiting_approval")

    def test_patch_kust_registers_in_approval_store(self):
        from gitops_mcp.tools.patch import patch_kust

        result = patch_kust("tenant-a", "dev", "my-patch.yaml")
        exec_id = result["execution_id"]
        self.assertIn(exec_id, _store)

    def test_patch_kust_includes_warning_in_preview(self):
        from gitops_mcp.tools.patch import patch_kust

        result = patch_kust("tenant-a", "dev", "my-patch.yaml")
        self.assertIn("warning", result)

    def test_patch_kust_confirm_via_approval_unknown_id(self):
        with self.assertRaises(KeyError):
            execute_confirmed("no-such-kust-id")

    def test_patch_kust_confirm_runs_callable(self):
        from gitops_mcp.tools.patch import patch_kust

        result = patch_kust("tenant-a", "dev", "my-patch.yaml")
        exec_id = result["execution_id"]

        # Stub out the callable to avoid real env/patch calls
        _store[exec_id]["callable"] = lambda: {"status": "applied", "patch_file": "my-patch.yaml"}

        confirm = execute_confirmed(exec_id)
        self.assertEqual(confirm["status"], "applied")

    def test_patch_kust_double_confirm_raises(self):
        from gitops_mcp.tools.patch import patch_kust

        result = patch_kust("tenant-a", "dev", "my-patch.yaml")
        exec_id = result["execution_id"]
        _store[exec_id]["callable"] = lambda: {"status": "applied"}

        execute_confirmed(exec_id)
        with self.assertRaises(KeyError):
            execute_confirmed(exec_id)


class TestPatchCustomApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    def test_patch_custom_returns_awaiting_approval(self):
        from gitops_mcp.tools.patch import patch_custom

        result = patch_custom("tenant-a", "dev", "my-custom-patch.yaml", {"KEY": "value"})
        self.assertEqual(result["status"], "awaiting_approval")

    def test_patch_custom_registers_in_approval_store(self):
        from gitops_mcp.tools.patch import patch_custom

        result = patch_custom("tenant-a", "dev", "my-custom-patch.yaml")
        exec_id = result["execution_id"]
        self.assertIn(exec_id, _store)

    def test_patch_custom_template_args_emits_deprecation_warning(self):
        """patch_args is now ignored; passing them should surface a deprecation_warning
        in the preview rather than echoing template_args back.  The old 'template_args'
        key no longer exists in the result — bundled-template variable substitution has
        been removed (Phase 2 refactor)."""
        from gitops_mcp.tools.patch import patch_custom

        result = patch_custom("tenant-a", "dev", "my-patch.yaml", {"REPLICAS": "3"})
        # template_args field has been removed — patch_args are ignored
        self.assertNotIn("template_args", result)
        # A deprecation warning is surfaced when patch_args are passed
        self.assertIn("deprecation_warning", result)

    def test_patch_custom_confirm_runs_callable(self):
        from gitops_mcp.tools.patch import patch_custom

        result = patch_custom("tenant-a", "dev", "my-custom-patch.yaml")
        exec_id = result["execution_id"]
        _store[exec_id]["callable"] = lambda: {"status": "applied"}

        confirm = execute_confirmed(exec_id)
        self.assertEqual(confirm["status"], "applied")

    def test_patch_custom_bare_template_name_raises_not_implemented_at_confirm(self):
        """A bare filename (no path separator) is treated as an old bundled-template
        name. The preview is returned (awaiting_approval) but calling the confirmed
        callable raises NotImplementedError — verifying the template-codepath is gone.
        Phase 2 refactor: bundled templates removed, confirm step rejects template names."""
        from gitops_mcp.tools.patch import patch_custom

        # Bare filename — looks like a bundled template name
        result = patch_custom("tenant-a", "dev", "ingress-public-proxy-buffer-size-custom-patch.yaml")
        self.assertEqual(result["status"], "awaiting_approval")
        # Warning should mention deprecation
        self.assertIn("DEPRECATED", result["warning"])

        # The confirm step (registered callable) must raise NotImplementedError
        exec_id = result["execution_id"]
        with self.assertRaises(NotImplementedError):
            execute_confirmed(exec_id)

    def test_patch_custom_no_template_args_field_in_result(self):
        """The old 'template_args' key is no longer present in patch_custom results.
        Phase 2 refactor removed template-arg echo-back from the preview dict."""
        from gitops_mcp.tools.patch import patch_custom

        result = patch_custom("tenant-a", "dev", "my-custom-patch.yaml")
        self.assertNotIn("template_args", result)
