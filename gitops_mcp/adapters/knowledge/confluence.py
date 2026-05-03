"""Confluence docs adapter.

Reads pages via Confluence REST against
``cfg.knowledge.docs.base_url``. Auth: ``CONFLUENCE_TOKEN`` +
``CONFLUENCE_EMAIL`` env vars (Atlassian basic auth with API token).
Search is space-scoped via ``cfg.knowledge.docs.space_keys``.
"""
from __future__ import annotations

import os

import requests

from ...config.schema import Config
from ..base import DocPage, DocsAdapter


class ConfluenceAdapter(DocsAdapter):
    provider = "confluence"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        if not cfg.knowledge.docs.base_url:
            raise ValueError(
                "knowledge.docs.provider=confluence but base_url is empty."
            )
        self._base = cfg.knowledge.docs.base_url.rstrip("/")
        self._spaces = cfg.knowledge.docs.space_keys

    # ------------------------------------------------------------------ ABC
    def get_page(self, page_id_or_path: str) -> DocPage | None:
        # Accept either a numeric content-id or a path; only id is
        # cheap to resolve via REST. For paths, fall back to search.
        if page_id_or_path.isdigit():
            url = f"{self._base}/wiki/rest/api/content/{page_id_or_path}"
            doc = self._get(url, params={"expand": "body.storage,space"})
            if doc is None:
                return None
            return self._to_page(doc)
        results = self.search_docs(page_id_or_path, limit=1)
        return results[0] if results else None

    def search_docs(self, query: str, *, limit: int = 25) -> list[DocPage]:
        # CQL search; scope to configured spaces if any.
        cql_parts = [f'text ~ "{query}"']
        if self._spaces:
            keys = ",".join(self._spaces)
            cql_parts.append(f"space.key in ({keys})")
        cql = " AND ".join(cql_parts)
        url = f"{self._base}/wiki/rest/api/content/search"
        doc = self._get(url, params={"cql": cql, "limit": limit})
        if doc is None:
            return []
        return [self._to_page(p) for p in doc.get("results", [])]

    # ------------------------------------------------------------------ helpers
    def _auth(self) -> tuple[str, str] | None:
        token = os.environ.get("CONFLUENCE_TOKEN")
        user = os.environ.get("CONFLUENCE_EMAIL")
        if token and user:
            return (user, token)
        return None

    def _get(self, url: str, *, params: dict | None = None) -> dict | None:
        resp = requests.get(url, params=params, auth=self._auth(), timeout=15)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    def _to_page(self, doc: dict) -> DocPage:
        page_id = str(doc.get("id", ""))
        space_key = (doc.get("space") or {}).get("key", "")
        title = doc.get("title", "")
        url = f"{self._base}/wiki/spaces/{space_key}/pages/{page_id}" if page_id and space_key else self._base
        excerpt = ((doc.get("body") or {}).get("storage") or {}).get("value", "")[:280]
        return DocPage(
            id=page_id or title,
            url=url,
            title=title,
            body_excerpt=excerpt or None,
            extra={"space": space_key},
        )
