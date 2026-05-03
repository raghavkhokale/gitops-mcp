"""Teleport identity adapter.

Wraps the ``tsh`` CLI; everything is read-side except ``login_command``
which produces a paste-ready string the user runs themselves (we never
exec the login automatically — interactive SSO would block the MCP
server).

The proxy host comes from ``cfg.identity.proxy_host``; the auth method
(usually ``"sso"`` or ``"local"``) from ``cfg.identity.auth_method``.
Both are optional — the adapter degrades to "Teleport not configured"
with a clear message.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

from ...config.schema import Config
from ..base import IdentityAdapter


class TeleportAdapter(IdentityAdapter):
    provider = "teleport"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._proxy = cfg.identity.proxy_host
        self._auth = cfg.identity.auth_method or "sso"

    # ------------------------------------------------------------------ ABC
    def is_active(self) -> bool:
        if not shutil.which("tsh") or not self._proxy:
            return False
        completed = subprocess.run(
            ["tsh", "status"], capture_output=True, text=True, timeout=10
        )
        # tsh status returns 0 when logged in; non-zero with "Not logged in".
        return completed.returncode == 0 and "Not logged in" not in completed.stdout

    def whoami(self) -> dict[str, Any]:
        if not self.is_active():
            return {}
        completed = subprocess.run(
            ["tsh", "status", "--format=json"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if completed.returncode != 0 or not completed.stdout.strip():
            return {}
        try:
            doc = json.loads(completed.stdout)
        except json.JSONDecodeError:
            return {}
        active = doc.get("active") or {}
        return {
            "user": active.get("username"),
            "groups": active.get("roles", []),
            "expires": active.get("valid_until"),
        }

    def kube_context(self, tenant: str, env: str) -> str | None:
        # Teleport-managed kube contexts follow ``<proxy>-<cluster>``
        # naming, where cluster is registered separately. We don't try
        # to compute it — the user picks via ``tsh kube login`` whose
        # context name kubectl already knows.
        return None

    def login_command(self, tenant: str, env: str) -> str | None:
        if not self._proxy:
            return None
        return (
            f"tsh login --proxy={self._proxy} --auth={self._auth} && "
            f"tsh kube login {tenant}-{env}"
        )
