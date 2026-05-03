"""Local-Markdown docs adapter.

Walks ``cfg.knowledge.docs.local_root`` and indexes ``.md`` files by
filename + first heading. Search is a substring match over the title
and body — no fancy ranking. Right default for orgs that keep runbooks
in a git repo (alongside the gitops-mcp scaffold or in a sibling
``docs/`` repo).
"""
from __future__ import annotations

from pathlib import Path

from ...config.schema import Config
from ..base import DocPage, DocsAdapter


class MarkdownAdapter(DocsAdapter):
    provider = "markdown"

    def __init__(self, cfg: Config) -> None:
        self._cfg = cfg
        if not cfg.knowledge.docs.local_root:
            raise ValueError(
                "knowledge.docs.provider=markdown but local_root is empty."
            )
        self._root = Path(cfg.knowledge.docs.local_root).expanduser().resolve()

    # ------------------------------------------------------------------ ABC
    def get_page(self, page_id_or_path: str) -> DocPage | None:
        # Treat ``page_id_or_path`` as a path relative to local_root.
        path = (self._root / page_id_or_path).resolve()
        if not path.is_file() or not str(path).startswith(str(self._root)):
            return None
        return self._to_page(path)

    def search_docs(self, query: str, *, limit: int = 25) -> list[DocPage]:
        if not self._root.is_dir():
            return []
        q = query.lower()
        results: list[DocPage] = []
        for path in sorted(self._root.rglob("*.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            haystack = f"{path.name}\n{text}".lower()
            if q in haystack:
                results.append(self._to_page(path, body_text=text))
                if len(results) >= limit:
                    break
        return results

    # ------------------------------------------------------------------ helpers
    def _to_page(self, path: Path, body_text: str | None = None) -> DocPage:
        if body_text is None:
            body_text = path.read_text(encoding="utf-8", errors="replace")
        title = self._first_heading(body_text) or path.stem
        rel = path.relative_to(self._root)
        excerpt = body_text[:280] if body_text else None
        return DocPage(
            id=str(rel),
            url=str(path),
            title=title,
            body_excerpt=excerpt,
            extra={"absolute_path": str(path)},
        )

    @staticmethod
    def _first_heading(text: str) -> str | None:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                return stripped.lstrip("#").strip()
        return None
