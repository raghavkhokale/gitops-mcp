"""Noop knowledge adapters — for users without a tracker / KB."""
from __future__ import annotations

from ...config.schema import Config
from ..base import DocPage, DocsAdapter, TicketAdapter, TicketRef


class NoopTicketAdapter(TicketAdapter):
    provider = "none"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg

    def get_ticket(self, ticket_id: str) -> TicketRef | None:
        return None

    def search_tickets(self, query, *, instance=None, limit=25):
        return []

    def create_ticket(self, *, instance, project, title, body):
        raise RuntimeError(
            "knowledge.tickets.provider is 'none' — no ticket tracker is configured. "
            "Set knowledge.tickets.provider in your gitops.yaml to create tickets."
        )

    def comment_ticket(self, ticket_id: str, body: str) -> None:
        raise RuntimeError(
            "knowledge.tickets.provider is 'none' — no ticket tracker is configured."
        )


class NoopDocsAdapter(DocsAdapter):
    provider = "none"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg

    def get_page(self, page_id_or_path: str) -> DocPage | None:
        return None

    def search_docs(self, query: str, *, limit: int = 25) -> list[DocPage]:
        return []
