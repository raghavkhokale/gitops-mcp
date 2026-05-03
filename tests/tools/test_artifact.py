"""Tests for gitops-mcp/tools/artifact.py — approval wiring smoke tests."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from gitops_mcp.tools._approval import _store, execute_confirmed


def _clear_store():
    with __import__("gitops_mcp.tools._approval", fromlist=["_lock", "_store"])._lock:
        _store.clear()


class TestArtifactUploadApproval(unittest.TestCase):
    def setUp(self):
        _clear_store()

    def test_upload_missing_file_returns_error(self):
        from gitops_mcp.tools.artifact import artifact_upload

        result = artifact_upload("/nonexistent/file.zip", "pf", "config", "1.0")
        self.assertIn("error", result)

    @patch("pathlib.Path.is_file", return_value=True)
    @patch("pathlib.Path.name", new_callable=lambda: property(lambda self: "config.zip"))
    def test_upload_with_all_params_registers_approval(self, mock_name, mock_isfile):
        from gitops_mcp.tools.artifact import artifact_upload
        from pathlib import Path

        with patch.object(Path, "is_file", return_value=True), \
             patch.object(Path, "expanduser", return_value=Path("/tmp/config.zip")), \
             patch.object(Path, "name", new="config.zip", create=True):

            # Create a temp file that actually exists for this test
            import tempfile
            import os
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
                tmp_path = f.name

            try:
                result = artifact_upload(tmp_path, "pingfederate", "config", "11.3.0")
                self.assertEqual(result["status"], "awaiting_approval")
                self.assertIn("execution_id", result)
                self.assertIn(result["execution_id"], _store)
            finally:
                os.unlink(tmp_path)

    def test_upload_confirm_unknown_id_raises(self):
        with self.assertRaises(KeyError):
            execute_confirmed("no-such-upload-id")

    def test_upload_confirm_runs_callable(self):
        import tempfile
        import os

        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
            tmp_path = f.name
        try:
            from gitops_mcp.tools.artifact import artifact_upload

            result = artifact_upload(tmp_path, "pingfederate", "config", "11.3.0")
            exec_id = result["execution_id"]

            # Stub out the callable
            _store[exec_id]["callable"] = lambda: {"status": "uploaded", "key": "pf/config/11.3.0/x.zip"}

            confirm = execute_confirmed(exec_id)
            self.assertEqual(confirm["status"], "uploaded")
        finally:
            os.unlink(tmp_path)

    def test_upload_double_confirm_raises(self):
        import tempfile
        import os

        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as f:
            tmp_path = f.name
        try:
            from gitops_mcp.tools.artifact import artifact_upload

            result = artifact_upload(tmp_path, "pingfederate", "config", "11.3.0")
            exec_id = result["execution_id"]
            _store[exec_id]["callable"] = lambda: {"status": "uploaded"}

            execute_confirmed(exec_id)
            with self.assertRaises(KeyError):
                execute_confirmed(exec_id)
        finally:
            os.unlink(tmp_path)
