"""GitHub Issues ticket adapter.

Wraps the ``gh`` CLI rather than the REST API directly — auth is
already handled by the user's existing ``gh auth login`` session.
The repo (``<owner>/<repo>``) for issue ops comes from the configured
instance's ``base_url`` of the form ``https://github.com/<owner>/<repo>``.
"""
from __future__ import annotations

import json
from urllib.parse import urlparse

from ...config.schema import Config, TicketInstance
from ..base import TicketAdapter, TicketRef
from ..git_host._common import run_cli


class GitHubIssuesAdapter(TicketAdapter):
    provider = "github_issues"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._instances: list[TicketInstance] = list(cfg.knowledge.tickets.instances)
        if not self._instances:
            raise ValueError(
                "knowledge.tickets.provider=github_issues but no instances configured."
            )

    # ------------------------------------------------------------------ ABC
    def get_ticket(self, ticket_id: str) -> TicketRef | None:
        instance, number = self._parse_ticket_id(ticket_id)
        repo = self._repo(instance)
        try:
            raw = run_cli(
                "gh",
                "issue",
                "view",
                str(number),
                "--repo",
                repo,
                "--json",
                "number,url,title,state",
            )
        except RuntimeError:
            return None
        doc = json.loads(raw)
        return TicketRef(
            id=f"{repo}#{doc['number']}",
            url=doc["url"],
            title=doc["title"],
            status=doc["state"].lower(),
            project=repo,
            extra={"instance": instance.name},
        )

    def search_tickets(
        self,
        query: str,
        *,
        instance: str | None = None,
        limit: int = 25,
    ) -> list[TicketRef]:
        inst = self._pick_instance(instance)
        repo = self._repo(inst)
        raw = run_cli(
            "gh",
            "issue",
            "list",
            "--repo",
            repo,
            "--search",
            query,
            "--limit",
            str(limit),
            "--json",
            "number,url,title,state",
        )
        if not raw.strip():
            return []
        return [
            TicketRef(
                id=f"{repo}#{row['number']}",
                url=row["url"],
                title=row["title"],
                status=row["state"].lower(),
                project=repo,
                extra={"instance": inst.name},
            )
            for row in json.loads(raw)
        ]

    def create_ticket(
        self,
        *,
        instance: str,
        project: str,
        title: str,
        body: str,
    ) -> TicketRef:
        # ``project`` is unused for GitHub Issues — left in the signature
        # to keep parity with Jira. Issues live at the repo level.
        inst = self._pick_instance(instance)
        repo = self._repo(inst)
        url = run_cli(
            "gh",
            "issue",
            "create",
            "--repo",
            repo,
            "--title",
            title,
            "--body",
            body,
        )
        number = url.rstrip("/").rsplit("/", 1)[-1]
        return TicketRef(
            id=f"{repo}#{number}",
            url=url,
            title=title,
            status="open",
            project=repo,
            extra={"instance": inst.name},
        )

    def comment_ticket(self, ticket_id: str, body: str) -> None:
        instance, number = self._parse_ticket_id(ticket_id)
        repo = self._repo(instance)
        run_cli(
            "gh",
            "issue",
            "comment",
            str(number),
            "--repo",
            repo,
            "--body",
            body,
        )

    # ------------------------------------------------------------------ helpers
    def _pick_instance(self, name: str | None) -> TicketInstance:
        if name is None:
            return self._instances[0]
        for inst in self._instances:
            if inst.name == name:
                return inst
        valid = ", ".join(i.name for i in self._instances)
        raise ValueError(f"Unknown GitHub Issues instance {name!r}. Valid: {valid}.")

    def _repo(self, instance: TicketInstance) -> str:
        # base_url like "https://github.com/owner/repo" → "owner/repo"
        path = urlparse(instance.base_url).path.strip("/")
        # Drop trailing "/issues" if the user pasted the full issues URL.
        path = path.removesuffix("/issues")
        return path

    def _parse_ticket_id(self, ticket_id: str) -> tuple[TicketInstance, int]:
        # Accepts ``owner/repo#N`` or bare ``N`` (uses first instance).
        if "#" in ticket_id:
            repo, num = ticket_id.split("#", 1)
            for inst in self._instances:
                if self._repo(inst) == repo:
                    return inst, int(num)
            raise ValueError(
                f"Ticket {ticket_id!r} references repo {repo!r} not in configured instances."
            )
        return self._instances[0], int(ticket_id)
