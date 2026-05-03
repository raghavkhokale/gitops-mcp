"""Config-driven adapter factory.

Each ``get_<category>()`` reads ``Config`` once (via
``gitops_mcp.config.load_config``), looks up the configured provider,
instantiates the matching concrete impl, and caches it for the lifetime
of the process. ``reset_adapters()`` drops the cache (used by tests).

The factory functions are the *only* public way to obtain an adapter
instance. Tools and CLI commands MUST go through them rather than
constructing impls directly — that keeps the provider switch in exactly
one place.
"""
from __future__ import annotations

from typing import Any, Callable

from ..config import load_config
from .base import (
    CDAdapter,
    DocsAdapter,
    GitHostAdapter,
    IdentityAdapter,
    TicketAdapter,
)

_CACHE: dict[str, Any] = {}


def reset_adapters() -> None:
    """Drop the cached adapter instances. Used by tests; rarely useful
    in production (config is process-local and immutable in practice)."""
    _CACHE.clear()


# ---------------------------------------------------------------------------
# Internal: provider→class registries (filled lazily to avoid circular imports)
# ---------------------------------------------------------------------------


def _git_host_registry() -> dict[str, Callable[..., GitHostAdapter]]:
    from .git_host import bitbucket as bb, github as gh, gitlab as gl

    return {
        "github": gh.GitHubAdapter,
        "gitlab": gl.GitLabAdapter,
        "bitbucket": bb.BitbucketAdapter,
    }


def _cd_registry() -> dict[str, Callable[..., CDAdapter]]:
    from .cd import argocd, flux, noop

    return {
        "argocd": argocd.ArgoCDAdapter,
        "flux": flux.FluxAdapter,
        "none": noop.NoopCDAdapter,
    }


def _identity_registry() -> dict[str, Callable[..., IdentityAdapter]]:
    from .identity import noop, teleport

    return {
        "teleport": teleport.TeleportAdapter,
        "none": noop.NoopIdentityAdapter,
    }


def _tickets_registry() -> dict[str, Callable[..., TicketAdapter]]:
    from .knowledge import github_issues, jira, noop

    return {
        "jira": jira.JiraAdapter,
        "github_issues": github_issues.GitHubIssuesAdapter,
        "none": noop.NoopTicketAdapter,
    }


def _docs_registry() -> dict[str, Callable[..., DocsAdapter]]:
    from .knowledge import confluence, markdown, noop

    return {
        "confluence": confluence.ConfluenceAdapter,
        "markdown": markdown.MarkdownAdapter,
        "none": noop.NoopDocsAdapter,
    }


# ---------------------------------------------------------------------------
# Public factory functions
# ---------------------------------------------------------------------------


def get_git_host() -> GitHostAdapter:
    if "git_host" in _CACHE:
        return _CACHE["git_host"]
    cfg = load_config()
    cls = _resolve(_git_host_registry(), cfg.git_host.provider, "git_host")
    instance = cls(cfg)
    _CACHE["git_host"] = instance
    return instance


def get_cd() -> CDAdapter:
    if "cd" in _CACHE:
        return _CACHE["cd"]
    cfg = load_config()
    cls = _resolve(_cd_registry(), cfg.cd_system.provider, "cd_system")
    instance = cls(cfg)
    _CACHE["cd"] = instance
    return instance


def get_identity() -> IdentityAdapter:
    if "identity" in _CACHE:
        return _CACHE["identity"]
    cfg = load_config()
    cls = _resolve(_identity_registry(), cfg.identity.provider, "identity")
    instance = cls(cfg)
    _CACHE["identity"] = instance
    return instance


def get_tickets() -> TicketAdapter:
    if "tickets" in _CACHE:
        return _CACHE["tickets"]
    cfg = load_config()
    cls = _resolve(_tickets_registry(), cfg.knowledge.tickets.provider, "tickets")
    instance = cls(cfg)
    _CACHE["tickets"] = instance
    return instance


def get_docs() -> DocsAdapter:
    if "docs" in _CACHE:
        return _CACHE["docs"]
    cfg = load_config()
    cls = _resolve(_docs_registry(), cfg.knowledge.docs.provider, "docs")
    instance = cls(cfg)
    _CACHE["docs"] = instance
    return instance


def _resolve(registry: dict[str, Callable[..., Any]], provider: str, category: str):
    try:
        return registry[provider]
    except KeyError as exc:
        valid = ", ".join(sorted(registry))
        raise ValueError(
            f"Unknown {category} provider {provider!r}. Valid options: {valid}."
        ) from exc
