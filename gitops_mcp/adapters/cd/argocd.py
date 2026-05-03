"""ArgoCD CD adapter (read-only).

Queries ArgoCD via ``kubectl get applications.argoproj.io`` rather
than the ``argocd`` CLI — the latter requires its own auth flow that
the user already solved when they configured kubectl. Reading the CR
shape directly is provider-stable and avoids a second auth dance.

If ``cfg.cd_system.api_url`` is set we still defer to kubectl; the
URL is reserved for future direct-API support but we don't rely on it.
"""
from __future__ import annotations

import json
from typing import Any

from ...config.schema import Config
from ..base import CDAdapter, CDApplication
from ..git_host._common import run_cli


class ArgoCDAdapter(CDAdapter):
    provider = "argocd"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg

    # ------------------------------------------------------------------ ABC
    def get_application(self, tenant: str, env: str) -> CDApplication | None:
        app_name = self._app_name(tenant, env)
        try:
            raw = run_cli(
                "kubectl",
                "-n",
                "argocd",
                "get",
                "application",
                app_name,
                "-o",
                "json",
            )
        except RuntimeError:
            return None
        doc = json.loads(raw)
        spec = doc.get("spec", {})
        source = spec.get("source", {}) or {}
        status = doc.get("status", {})
        sync = status.get("sync", {})
        health = status.get("health", {})
        return CDApplication(
            tenant=tenant,
            env=env,
            desired_repo=source.get("repoURL"),
            desired_ref=source.get("targetRevision"),
            desired_path=source.get("path"),
            last_reconciled_revision=status.get("operationState", {})
            .get("syncResult", {})
            .get("revision"),
            health=health.get("status"),
            extra={
                "sync_status": sync.get("status"),
                "operation_phase": status.get("operationState", {}).get("phase"),
            },
        )

    def get_sync_status(self, tenant: str, env: str) -> dict[str, Any]:
        app = self.get_application(tenant, env)
        if app is None:
            return {"in_sync": False, "last_revision": None, "health": None,
                    "error": "application not found"}
        return {
            "in_sync": app.extra.get("sync_status") == "Synced",
            "last_revision": app.last_reconciled_revision,
            "health": app.health,
            "extra": app.extra,
        }

    def list_resources(self, tenant: str, env: str) -> list[dict[str, Any]]:
        app_name = self._app_name(tenant, env)
        try:
            raw = run_cli(
                "kubectl",
                "-n",
                "argocd",
                "get",
                "application",
                app_name,
                "-o",
                "json",
            )
        except RuntimeError:
            return []
        doc = json.loads(raw)
        resources = doc.get("status", {}).get("resources", []) or []
        return [
            {
                "kind": r.get("kind"),
                "name": r.get("name"),
                "namespace": r.get("namespace"),
                "status": r.get("status"),
                "health": (r.get("health") or {}).get("status"),
            }
            for r in resources
        ]

    # ------------------------------------------------------------------ helpers
    def _app_name(self, tenant: str, env: str) -> str:
        return f"{tenant}-{env}"
