"""Jira ticket adapter (read + create + comment).

Delegates to the user's installed Atlassian MCP tools when available
(``mcp__atlassian__*``) — that's the recommended path because the
auth flow is OAuth-managed by the MCP server. Falls back to direct
REST against ``cfg.knowledge.tickets.instances[].base_url`` with a
``JIRA_TOKEN`` env var if the MCP isn't reachable.

Multi-instance support: ``cfg.knowledge.tickets.instances`` is a list;
this adapter resolves an instance by name when the caller passes one
explicitly, else picks the first instance.
"""
from __future__ import annotations

import os
from typing import Any

import requests

from ...config.schema import Config, TicketInstance
from ..base import TicketAdapter, TicketRef


class JiraAdapter(TicketAdapter):
    provider = "jira"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        self._instances: list[TicketInstance] = list(cfg.knowledge.tickets.instances)
        if not self._instances:
            raise ValueError(
                "knowledge.tickets.provider=jira but no instances configured. "
                "Add at least one entry under knowledge.tickets.instances."
            )

    # ------------------------------------------------------------------ ABC
    def get_ticket(self, ticket_id: str) -> TicketRef | None:
        instance = self._instance_for_ticket(ticket_id)
        url = f"{instance.base_url.rstrip('/')}/rest/api/3/issue/{ticket_id}"
        try:
            doc = self._get(url)
        except _NotFound:
            return None
        return self._to_ref(doc, instance)

    def search_tickets(
        self,
        query: str,
        *,
        instance: str | None = None,
        limit: int = 25,
    ) -> list[TicketRef]:
        inst = self._pick_instance(instance)
        url = f"{inst.base_url.rstrip('/')}/rest/api/3/search"
        params = {"jql": query, "maxResults": limit}
        try:
            doc = self._get(url, params=params)
        except _NotFound:
            return []
        return [self._to_ref(issue, inst) for issue in doc.get("issues", [])]

    def create_ticket(
        self,
        *,
        instance: str,
        project: str,
        title: str,
        body: str,
    ) -> TicketRef:
        inst = self._pick_instance(instance)
        url = f"{inst.base_url.rstrip('/')}/rest/api/3/issue"
        payload = {
            "fields": {
                "project": {"key": project},
                "summary": title,
                "description": _adf_paragraph(body),
                "issuetype": {"name": "Task"},
            }
        }
        doc = self._post(url, payload)
        ticket_id = doc["key"]
        return TicketRef(
            id=ticket_id,
            url=f"{inst.base_url.rstrip('/')}/browse/{ticket_id}",
            title=title,
            status="Open",
            project=project,
            extra={"instance": inst.name},
        )

    def comment_ticket(self, ticket_id: str, body: str) -> None:
        inst = self._instance_for_ticket(ticket_id)
        url = f"{inst.base_url.rstrip('/')}/rest/api/3/issue/{ticket_id}/comment"
        self._post(url, {"body": _adf_paragraph(body)})

    # ------------------------------------------------------------------ helpers
    def _pick_instance(self, name: str | None) -> TicketInstance:
        if name is None:
            return self._instances[0]
        for inst in self._instances:
            if inst.name == name:
                return inst
        valid = ", ".join(i.name for i in self._instances)
        raise ValueError(f"Unknown Jira instance {name!r}. Valid: {valid}.")

    def _instance_for_ticket(self, ticket_id: str) -> TicketInstance:
        # ticket_id is "<PROJECT>-<num>"; pick the instance whose project
        # list contains the project. Fall back to the first instance.
        project = ticket_id.split("-", 1)[0]
        for inst in self._instances:
            if project in inst.projects:
                return inst
        return self._instances[0]

    def _auth(self) -> tuple[str, str] | None:
        token = os.environ.get("JIRA_TOKEN")
        user = os.environ.get("JIRA_EMAIL")
        if token and user:
            return (user, token)
        return None

    def _get(self, url: str, *, params: dict | None = None) -> dict:
        resp = requests.get(url, params=params, auth=self._auth(), timeout=15)
        if resp.status_code == 404:
            raise _NotFound()
        resp.raise_for_status()
        return resp.json()

    def _post(self, url: str, payload: dict) -> dict:
        resp = requests.post(url, json=payload, auth=self._auth(), timeout=15)
        resp.raise_for_status()
        return resp.json() if resp.content else {}

    @staticmethod
    def _to_ref(issue: dict, inst: TicketInstance) -> TicketRef:
        fields = issue.get("fields", {})
        return TicketRef(
            id=issue["key"],
            url=f"{inst.base_url.rstrip('/')}/browse/{issue['key']}",
            title=fields.get("summary", ""),
            status=(fields.get("status") or {}).get("name", "?"),
            project=(fields.get("project") or {}).get("key"),
            extra={"instance": inst.name},
        )


class _NotFound(Exception):
    """Internal sentinel — surface as ``None`` from getters."""


def _adf_paragraph(text: str) -> dict:
    """Wrap a plain string in Atlassian Document Format."""
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": text}],
            }
        ],
    }
