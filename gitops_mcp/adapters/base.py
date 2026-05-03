"""ABCs for the four pluggable backend categories.

Every method that hits an external system is read-only by design —
mutating actions go through Workflow B (the approval-gated ceremony),
which lives one layer up from these adapters and uses primitives like
``GitHostAdapter.create_pr`` that we DO expose here. The "no live
cluster mutations" rule is enforced by the ``CDAdapter`` shape (no
``sync`` / ``rollback`` methods) and by the absence of mutating
methods on the rest.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Shared value types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TenantRef:
    """A reference to a tenant + (optional) environment.

    Used as the lookup key everywhere — adapters never accept raw
    strings. Forces callers to be explicit about which env they're in.
    """

    name: str
    env: str | None = None


@dataclass(frozen=True)
class PRRef:
    """A pull/merge request reference returned by ``GitHostAdapter.create_pr``."""

    url: str
    id: str | int
    state: str
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CDApplication:
    """A CD-system application's view of a tenant+env.

    Read-only summary: where desired-state lives, what was last
    reconciled, and the health. Provider-specific fields (sync window,
    ApplicationSet membership, etc.) ride on ``extra``.
    """

    tenant: str
    env: str
    desired_repo: str | None
    desired_ref: str | None
    desired_path: str | None
    last_reconciled_revision: str | None
    health: str | None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TicketRef:
    """A ticket (Jira issue, GitHub issue, etc.) summary."""

    id: str
    url: str
    title: str
    status: str
    project: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DocPage:
    """A doc/runbook page summary."""

    id: str
    url: str
    title: str
    body_excerpt: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Git host
# ---------------------------------------------------------------------------


class GitHostAdapter(ABC):
    """Read + PR-creation operations against a git hosting provider."""

    provider: str  # subclasses set this; matches the config provider key

    @abstractmethod
    def config_repo_url(self, tenant: str) -> str:
        """Return the canonical clone URL for ``tenant``'s config repo.

        Falls back to ``cfg.git_host.config_repo.fallbacks`` if the
        primary pattern can't be confirmed (provider-specific check).
        """

    @abstractmethod
    def profile_repo_url(self, tenant: str) -> str | None:
        """Return the profile-repo URL for ``tenant``, or ``None`` if
        ``cfg.git_host.profile_repo.enabled`` is false."""

    @abstractmethod
    def branch_for_env(self, env: str) -> str:
        """Map an env name to a branch via ``cfg.git_host.branch_map``.

        Raises ``KeyError`` if the env isn't mapped.
        """

    @abstractmethod
    def web_url(self, tenant: str, ref: str, path: str) -> str:
        """Build a browseable web URL (e.g. for citation links)."""

    @abstractmethod
    def search(self, tenant: str, pattern: str, *, ref: str | None = None) -> list[dict[str, Any]]:
        """Search across the tenant's config repo for ``pattern``.

        Returns a list of ``{path, line, content}`` dicts. Implementation
        choice (server-side API search vs. local ``git grep``) is up to
        the concrete adapter.
        """

    @abstractmethod
    def create_pr(
        self,
        tenant: str,
        *,
        source_branch: str,
        target_branch: str,
        title: str,
        body: str,
    ) -> PRRef:
        """Open a PR/MR. Caller must already have pushed ``source_branch``.

        Approval-gating happens upstream — by the time this is called,
        the user has explicitly confirmed (Workflow B Phase B4).
        """

    @abstractmethod
    def list_prs(
        self,
        tenant: str,
        *,
        state: str = "open",
        head: str | None = None,
    ) -> list[PRRef]:
        """List PRs/MRs. Read-only."""


# ---------------------------------------------------------------------------
# CD system
# ---------------------------------------------------------------------------


class CDAdapter(ABC):
    """READ-ONLY operations against a continuous-delivery system.

    Deliberately omits ``sync`` / ``rollback`` / ``terminate-op`` —
    cluster mutations are a permanent prohibition (see
    claude-universal-rules.md). The sanctioned mutation path is to
    write to the config repo via ``GitHostAdapter`` and let the CD
    system reconcile on its own.
    """

    provider: str

    @abstractmethod
    def get_application(self, tenant: str, env: str) -> CDApplication | None:
        """Return the CD application for ``(tenant, env)`` or ``None``."""

    @abstractmethod
    def get_sync_status(self, tenant: str, env: str) -> dict[str, Any]:
        """Return a provider-shape dict describing reconciliation status.

        At minimum: ``{"in_sync": bool, "last_revision": str | None,
        "health": str | None}``. Extra fields are passed through.
        """

    @abstractmethod
    def list_resources(self, tenant: str, env: str) -> list[dict[str, Any]]:
        """List the resources the CD system reports as managed for
        ``(tenant, env)``. Each entry: ``{kind, name, namespace, status}``.
        """


# ---------------------------------------------------------------------------
# Identity / cluster access
# ---------------------------------------------------------------------------


class IdentityAdapter(ABC):
    """Identity provider for cluster access (kubectl/tsh).

    The "noop" impl is always-active and returns ``None`` for context
    so kubectl uses whatever's already in the user's kubeconfig — that
    matches the OSS default where users bring their own access.
    """

    provider: str

    @abstractmethod
    def is_active(self) -> bool:
        """Return True if a session/token is currently valid for cluster
        access. The noop impl always returns True (caller's kubeconfig
        is assumed already configured)."""

    @abstractmethod
    def whoami(self) -> dict[str, Any]:
        """Return identity info: ``{user, groups, expires}`` (or empty)."""

    @abstractmethod
    def kube_context(self, tenant: str, env: str) -> str | None:
        """Return the kube-context name for ``(tenant, env)``, or
        ``None`` to mean "use whatever is current."""

    @abstractmethod
    def login_command(self, tenant: str, env: str) -> str | None:
        """Return a paste-ready CLI command the user can run to obtain
        cluster access. ``None`` means no login is needed."""


# ---------------------------------------------------------------------------
# Knowledge — tickets + docs
# ---------------------------------------------------------------------------


class TicketAdapter(ABC):
    """Issue/ticket tracker (Jira, GitHub Issues, ...).

    Mutating methods (``create_ticket``, ``comment_ticket``) require an
    explicit user-approval gate at the caller — these adapters do NOT
    enforce that themselves; Workflow B does.
    """

    provider: str

    @abstractmethod
    def get_ticket(self, ticket_id: str) -> TicketRef | None: ...

    @abstractmethod
    def search_tickets(
        self,
        query: str,
        *,
        instance: str | None = None,
        limit: int = 25,
    ) -> list[TicketRef]: ...

    @abstractmethod
    def create_ticket(
        self,
        *,
        instance: str,
        project: str,
        title: str,
        body: str,
    ) -> TicketRef: ...

    @abstractmethod
    def comment_ticket(self, ticket_id: str, body: str) -> None: ...


class DocsAdapter(ABC):
    """Knowledge-base reader (Confluence, local Markdown, ...).

    Read-only — knowledge bases are authored elsewhere; this adapter is
    just for retrieval and citation.
    """

    provider: str

    @abstractmethod
    def get_page(self, page_id_or_path: str) -> DocPage | None: ...

    @abstractmethod
    def search_docs(self, query: str, *, limit: int = 25) -> list[DocPage]: ...
