"""Noop CD adapter — for users without a CD system.

Returns ``None`` / empty results everywhere with a clear "no CD
system configured" marker on ``extra``. Tools that need CD-aware
behavior should treat the noop adapter as "always-out-of-sync" and
fall back to plain git-repo reads via the git-host adapter.
"""
from __future__ import annotations

from typing import Any

from ...config.schema import Config
from ..base import CDAdapter, CDApplication


class NoopCDAdapter(CDAdapter):
    provider = "none"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg

    def get_application(self, tenant: str, env: str) -> CDApplication | None:
        return None

    def get_sync_status(self, tenant: str, env: str) -> dict[str, Any]:
        return {
            "in_sync": False,
            "last_revision": None,
            "health": None,
            "extra": {"reason": "no CD system configured"},
        }

    def list_resources(self, tenant: str, env: str) -> list[dict[str, Any]]:
        return []
