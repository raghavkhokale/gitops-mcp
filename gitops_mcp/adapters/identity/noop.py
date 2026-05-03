"""Noop identity adapter — caller's kubeconfig is the source of truth.

Reports always-active and returns ``None`` for context so kubectl uses
its current-context. Right default for anyone without an enterprise
identity broker.
"""
from __future__ import annotations

from typing import Any

from ...config.schema import Config
from ..base import IdentityAdapter


class NoopIdentityAdapter(IdentityAdapter):
    provider = "none"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg

    def is_active(self) -> bool:
        return True

    def whoami(self) -> dict[str, Any]:
        return {}

    def kube_context(self, tenant: str, env: str) -> str | None:
        return None

    def login_command(self, tenant: str, env: str) -> str | None:
        return None
