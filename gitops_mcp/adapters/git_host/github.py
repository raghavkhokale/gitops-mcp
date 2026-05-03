"""GitHub git-host adapter.

Uses ``gh`` for PR ops (auth handled by the user's existing ``gh auth``
session) and local ``git grep`` for searches against the cloned config
repo. URL conventions follow GitHub's standard ``/org/repo/`` form;
``base_url`` defaults to ``https://github.com`` but can be overridden
for GHE.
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


class GitHubAdapter(GitHostAdapter):
    provider = "github"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._cr = cfg.git_host.config_repo
        self._pr = cfg.git_host.profile_repo
        self._base = cfg.git_host.base_url

    # ------------------------------------------------------------------ URLs
    def config_repo_url(self, tenant: str) -> str:
        primary, fallbacks = first_matching_pattern(self._cfg, tenant=tenant)
        org = self._cr.org_or_group
        # GitHub clone URL: git@github.com:<org>/<repo>.git
        if "github.com" in self._base:
            return f"git@github.com:{org}/{primary}.git"
        # GHE
        host = self._base.replace("https://", "").replace("http://", "").rstrip("/")
        return f"git@{host}:{org}/{primary}.git"

    def profile_repo_url(self, tenant: str) -> str | None:
        if not self._pr.enabled or not self._pr.name_pattern:
            return None
        repo = expand_repo_pattern(self._pr.name_pattern, tenant=tenant)
        org = self._cr.org_or_group  # profile repos colocated with config repos by convention
        if "github.com" in self._base:
            return f"git@github.com:{org}/{repo}.git"
        host = self._base.replace("https://", "").replace("http://", "").rstrip("/")
        return f"git@{host}:{org}/{repo}.git"

    def branch_for_env(self, env: str) -> str:
        return self._cfg.git_host.branch_map[env]

    def web_url(self, tenant: str, ref: str, path: str) -> str:
        primary, _ = first_matching_pattern(self._cfg, tenant=tenant)
        org = self._cr.org_or_group
        return join_url(self._base, f"{org}/{primary}/blob/{ref}/{path.lstrip('/')}")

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
        repo_path = self._local_clone_path(tenant)
        url = run_cli(
            "gh",
            "pr",
            "create",
            "--title",
            title,
            "--body",
            body,
            "--base",
            target_branch,
            "--head",
            source_branch,
            cwd=repo_path,
        )
        # gh prints the URL; pull the PR number off the URL tail.
        pr_id = url.rstrip("/").rsplit("/", 1)[-1]
        return PRRef(url=url, id=pr_id, state="open", extra={})

    def list_prs(
        self,
        tenant: str,
        *,
        state: str = "open",
        head: str | None = None,
    ) -> list[PRRef]:
        repo_path = self._local_clone_path(tenant)
        args = ["gh", "pr", "list", "--state", state, "--json", "number,url,title,state,headRefName"]
        if head:
            args += ["--head", head]
        import json

        raw = run_cli(*args, cwd=repo_path)
        if not raw.strip():
            return []
        return [
            PRRef(
                url=row["url"],
                id=row["number"],
                state=row["state"].lower(),
                extra={"title": row["title"], "head": row.get("headRefName")},
            )
            for row in json.loads(raw)
        ]

    # ------------------------------------------------------------------ helpers
    def _local_clone_path(self, tenant: str) -> Path:
        root = Path(self._cfg.cluster_access.workspace_root).expanduser()
        return root / tenant / "config-repo"
