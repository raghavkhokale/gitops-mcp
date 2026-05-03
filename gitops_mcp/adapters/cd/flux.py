"""Flux CD adapter (read-only).

Queries Flux's ``Kustomization`` and ``HelmRelease`` CRs via kubectl
rather than the ``flux`` CLI. The "application" abstraction maps to
the Kustomization CR for ``(tenant, env)`` — by convention named
``<tenant>-<env>`` in the ``flux-system`` namespace, overridable
later via additional config keys if the user's layout differs.
"""
from __future__ import annotations

import json
from typing import Any

from ...config.schema import Config
from ..base import CDAdapter, CDApplication
from ..git_host._common import run_cli


class FluxAdapter(CDAdapter):
    provider = "flux"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg

    # ------------------------------------------------------------------ ABC
    def get_application(self, tenant: str, env: str) -> CDApplication | None:
        ks = self._fetch_kustomization(tenant, env)
        if ks is None:
            return None
        spec = ks.get("spec", {})
        status = ks.get("status", {})
        source_ref = spec.get("sourceRef", {})
        source_url, source_branch = self._resolve_source(source_ref)
        ready_cond = self._find_condition(status.get("conditions", []), "Ready")
        return CDApplication(
            tenant=tenant,
            env=env,
            desired_repo=source_url,
            desired_ref=source_branch,
            desired_path=spec.get("path"),
            last_reconciled_revision=status.get("lastAppliedRevision"),
            health="Healthy" if (ready_cond or {}).get("status") == "True" else "Unhealthy",
            extra={
                "ready_message": (ready_cond or {}).get("message"),
                "source_ref": source_ref,
            },
        )

    def get_sync_status(self, tenant: str, env: str) -> dict[str, Any]:
        app = self.get_application(tenant, env)
        if app is None:
            return {"in_sync": False, "last_revision": None, "health": None,
                    "error": "Kustomization not found"}
        return {
            "in_sync": app.health == "Healthy",
            "last_revision": app.last_reconciled_revision,
            "health": app.health,
            "extra": app.extra,
        }

    def list_resources(self, tenant: str, env: str) -> list[dict[str, Any]]:
        ks = self._fetch_kustomization(tenant, env)
        if ks is None:
            return []
        inventory = (ks.get("status", {}).get("inventory") or {}).get("entries", [])
        out = []
        for entry in inventory:
            ident = entry.get("id", "")
            # id format: "<namespace>_<name>_<group>_<kind>"
            parts = ident.split("_", 3)
            if len(parts) == 4:
                ns, name, _, kind = parts
            else:
                ns, name, kind = "", ident, ""
            out.append(
                {
                    "kind": kind,
                    "name": name,
                    "namespace": ns or None,
                    "status": "managed",
                    "health": None,
                }
            )
        return out

    # ------------------------------------------------------------------ helpers
    def _ks_name(self, tenant: str, env: str) -> str:
        return f"{tenant}-{env}"

    def _fetch_kustomization(self, tenant: str, env: str) -> dict | None:
        try:
            raw = run_cli(
                "kubectl",
                "-n",
                "flux-system",
                "get",
                "kustomization",
                self._ks_name(tenant, env),
                "-o",
                "json",
            )
        except RuntimeError:
            return None
        return json.loads(raw)

    def _resolve_source(self, source_ref: dict) -> tuple[str | None, str | None]:
        kind = source_ref.get("kind")
        name = source_ref.get("name")
        namespace = source_ref.get("namespace") or "flux-system"
        if not kind or not name:
            return None, None
        # Look up the GitRepository / OCIRepository to get the URL + ref.
        try:
            raw = run_cli(
                "kubectl",
                "-n",
                namespace,
                "get",
                kind.lower(),
                name,
                "-o",
                "json",
            )
        except RuntimeError:
            return None, None
        doc = json.loads(raw)
        spec = doc.get("spec", {})
        url = spec.get("url")
        ref = (spec.get("ref") or {}).get("branch") or (spec.get("ref") or {}).get("tag")
        return url, ref

    @staticmethod
    def _find_condition(conditions: list[dict], type_: str) -> dict | None:
        for c in conditions or []:
            if c.get("type") == type_:
                return c
        return None
