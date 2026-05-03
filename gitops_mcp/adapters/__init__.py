"""Pluggable backend adapters.

The four backend categories — git host, CD system, identity, and
knowledge (tickets + docs) — are exposed through narrow ABCs in this
package. Concrete impls live in submodules per category. The factory
helpers ``get_git_host()``, ``get_cd()``, ``get_identity()``,
``get_tickets()``, and ``get_docs()`` resolve the right impl from
``Config`` and cache the instance.

Tools and CLI commands consume *only* the ABC; provider-specific
behavior (GitLab REST quirks, ArgoCD ApplicationSet variants, etc.)
stays inside the concrete adapter and is passed through opaquely via
each method's ``extra: dict`` return field where unavoidable.

Public surface intentionally tiny — see ``base.py`` for the ABCs,
each ``<category>/`` package for impls, and ``factory.py`` for the
config-driven selection.
"""
from __future__ import annotations

from .factory import (
    get_cd,
    get_docs,
    get_git_host,
    get_identity,
    get_tickets,
    reset_adapters,
)

__all__ = [
    "get_cd",
    "get_docs",
    "get_git_host",
    "get_identity",
    "get_tickets",
    "reset_adapters",
]
