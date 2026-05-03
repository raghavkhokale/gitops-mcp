"""Bitbucket git-host adapter (Bitbucket Cloud + Server).

Bitbucket's CLI (``bb``) is less universal than ``gh``/``glab``;
this adapter shells out where it can and otherwise raises a clear
RuntimeError pointing at the REST API as a follow-up.

URL conventions: ``<base>/<workspace>/<repo>`` for Cloud,
``<base>/projects/<key>/repos/<repo>`` for Server. We treat
``cfg.git_host.config_repo.org_or_group`` as the workspace (Cloud)
or project key (Server) — caller picks via ``base_url`` shape.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...config.schema import Config
from ..base import GitHostAdapter, PRRef
from ._common import (
    expand_repo_pattern,
    first_matching_pattern,
    join_url,
    local_grep,
    run_cli,
)


class BitbucketAdapter(GitHostAdapter):
    provider = "bitbucket"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._cr = cfg.git_host.config_repo
        self._pr = cfg.git_host.profile_repo
        self._base = cfg.git_host.base_url

    # ------------------------------------------------------------------ URLs
    def config_repo_url(self, tenant: str) -> str:
        primary, _ = first_matching_pattern(self._cfg, tenant=tenant)
        host = self._host()
        return f"git@{host}:{self._cr.org_or_group}/{primary}.git"

    def profile_repo_url(self, tenant: str) -> str | None:
        if not self._pr.enabled or not self._pr.name_pattern:
            return None
        repo = expand_repo_pattern(self._pr.name_pattern, tenant=tenant)
        host = self._pr.host or self._host()
        return f"git@{host}:{self._cr.org_or_group}/{repo}.git"

    def branch_for_env(self, env: str) -> str:
        return self._cfg.git_host.branch_map[env]

    def web_url(self, tenant: str, ref: str, path: str) -> str:
        primary, _ = first_matching_pattern(self._cfg, tenant=tenant)
        if self._is_server():
            return join_url(
                self._base,
                f"projects/{self._cr.org_or_group}/repos/{primary}/browse/{path.lstrip('/')}?at={ref}",
            )
        return join_url(
            self._base,
            f"{self._cr.org_or_group}/{primary}/src/{ref}/{path.lstrip('/')}",
        )

    # ------------------------------------------------------------------ search
    def search(self, tenant: str, pattern: str, *, ref: str | None = None) -> list[dict[str, Any]]:
        repo_path = self._local_clone_path(tenant)
        if not repo_path.is_dir():
            return []
        return local_grep(repo_path, pattern, ref)

    # ------------------------------------------------------------------ PRs
    def create_pr(
        self,
        tenant: str,
        *,
        source_branch: str,
        target_branch: str,
        title: str,
        body: str,
    ) -> PRRef:
        # Bitbucket CLI is less standardized; raise a clear hint rather
        # than silently fail. Real impls are expected to use the REST API
        # via a project-supplied auth token (`BB_APP_PASSWORD`).
        raise RuntimeError(
            "Bitbucket PR creation is not yet implemented in the OSS "
            "adapter. Either run `bb pr create` manually for now, or "
            "open a PR upstream extending BitbucketAdapter.create_pr "
            "with REST-API auth via $BB_APP_PASSWORD."
        )

    def list_prs(
        self,
        tenant: str,
        *,
        state: str = "open",
        head: str | None = None,
    ) -> list[PRRef]:
        raise RuntimeError(
            "Bitbucket PR listing is not yet implemented in the OSS "
            "adapter — see BitbucketAdapter.create_pr for the same "
            "REST-API implementation note."
        )

    # ------------------------------------------------------------------ helpers
    def _host(self) -> str:
        return self._base.replace("https://", "").replace("http://", "").rstrip("/")

    def _is_server(self) -> bool:
        # Bitbucket Cloud is bitbucket.org; anything else assumed Server.
        return "bitbucket.org" not in self._base

    def _local_clone_path(self, tenant: str) -> Path:
        root = Path(self._cfg.cluster_access.workspace_root).expanduser()
        return root / tenant / "config-repo"
