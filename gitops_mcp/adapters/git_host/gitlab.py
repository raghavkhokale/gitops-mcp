"""GitLab git-host adapter.

Uses ``glab`` for MR ops; URL conventions match the canonical
``<base>/<group>/<project>`` shape (and tolerates nested groups, which
the user can encode directly in ``cfg.git_host.config_repo.org_or_group``
as ``"group/subgroup"``).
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


class GitLabAdapter(GitHostAdapter):
    provider = "gitlab"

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
        # P1AS-flavored profile-repos live on a separate hostname
        # (e.g. profiles.devops.ping.cloud); honor that if set.
        if self._pr.host:
            return f"git@{self._pr.host}:{self._cr.org_or_group}/{repo}.git"
        return f"git@{self._host()}:{self._cr.org_or_group}/{repo}.git"

    def branch_for_env(self, env: str) -> str:
        return self._cfg.git_host.branch_map[env]

    def web_url(self, tenant: str, ref: str, path: str) -> str:
        primary, _ = first_matching_pattern(self._cfg, tenant=tenant)
        return join_url(
            self._base,
            f"{self._cr.org_or_group}/{primary}/-/blob/{ref}/{path.lstrip('/')}",
        )

    # ------------------------------------------------------------------ search
    def search(self, tenant: str, pattern: str, *, ref: str | None = None) -> list[dict[str, Any]]:
        repo_path = self._local_clone_path(tenant)
        if not repo_path.is_dir():
            return []
        return local_grep(repo_path, pattern, ref)

    # ------------------------------------------------------------------ MRs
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
        run_cli(
            "glab",
            "mr",
            "create",
            "--title",
            title,
            "--description",
            body,
            "--target-branch",
            target_branch,
            "--source-branch",
            source_branch,
            "--yes",
            cwd=repo_path,
        )
        # glab prints the URL on stdout but mixed with status lines; refetch
        # via list to get the canonical PRRef.
        prs = self.list_prs(tenant, state="opened", head=source_branch)
        return prs[0] if prs else PRRef(
            url="", id="", state="open",
            extra={"warning": "MR created but URL not retrievable"},
        )

    def list_prs(
        self,
        tenant: str,
        *,
        state: str = "open",
        head: str | None = None,
    ) -> list[PRRef]:
        # GitLab's lifecycle uses "opened"/"closed"/"merged"; alias "open"→"opened" for
        # parity with the GitHub adapter.
        gl_state = "opened" if state == "open" else state
        repo_path = self._local_clone_path(tenant)
        args = ["glab", "mr", "list", "--output", "json", "--state", gl_state]
        if head:
            args += ["--source-branch", head]
        import json

        raw = run_cli(*args, cwd=repo_path)
        if not raw.strip():
            return []
        return [
            PRRef(
                url=row["web_url"],
                id=row["iid"],
                state=row["state"].lower(),
                extra={"title": row["title"], "source_branch": row.get("source_branch")},
            )
            for row in json.loads(raw)
        ]

    # ------------------------------------------------------------------ helpers
    def _host(self) -> str:
        return self._base.replace("https://", "").replace("http://", "").rstrip("/")

    def _local_clone_path(self, tenant: str) -> Path:
        root = Path(self._cfg.cluster_access.workspace_root).expanduser()
        return root / tenant / "config-repo"
