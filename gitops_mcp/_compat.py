"""Backward-compatibility shim for renamed MCP tools.

Phase 3 of the OSS refactor renamed several tools to drop the P1AS
product prefix and the customer/CSR concepts. To keep external skill
files working through one minor release after the cutover, the old
names continue to be registered as MCP tools — they just delegate to
the new names and emit a ``DeprecationWarning`` so the migration is
visible in audit logs.

Aliases (old name -> new name):
    customer_info     -> tenant_info
    customer_list     -> tenant_list
    customer_envs     -> tenant_envs
    customer_gotchas  -> tenant_gotchas
    csr_read          -> config_read
    csr_list          -> config_list
    csr_render        -> config_render
    csr_render_resource -> config_render_resource
    p1as_query        -> org_query
    p1as_references   -> references

This file MUST be imported by ``gitops_mcp.server`` after the new
tools are registered so the aliases see the renamed callables.

Removal: targeted for the next minor (track via ``audit.txt`` reduction
in Phase 9). At removal, delete this module + the import in server.py.
"""
from __future__ import annotations

import warnings
from typing import Any, Callable

from .middleware import log_tool_call

_ALIASES: dict[str, str] = {
    "customer_info": "tenant_info",
    "customer_list": "tenant_list",
    "customer_envs": "tenant_envs",
    "customer_gotchas": "tenant_gotchas",
    "csr_read": "config_read",
    "csr_list": "config_list",
    "csr_render": "config_render",
    "csr_render_resource": "config_render_resource",
    "p1as_query": "org_query",
    "p1as_references": "references",
}


def _make_alias(old_name: str, new_name: str, target: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap ``target`` so calls under the old name emit a deprecation warning.

    The wrapper preserves the target's signature so MCP introspection
    (which builds the tool schema from the function signature) reports
    the same parameter names users would see on the new tool.
    """
    import functools

    @functools.wraps(target)
    def alias(*args, **kwargs):
        warnings.warn(
            f"`{old_name}` is deprecated and will be removed in the next minor "
            f"release. Use `{new_name}` instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return target(*args, **kwargs)

    # Override __name__ so the MCP framework registers the alias under
    # its old name, not the wrapped function's __name__.
    alias.__name__ = old_name
    alias.__qualname__ = old_name
    return alias


def register_aliases(mcp_server, namespace: dict[str, Any]) -> None:
    """Register every alias listed in ``_ALIASES`` against ``mcp_server``.

    ``namespace`` should be the module-level globals of ``gitops_mcp.server``
    (where the new-named functions live). Old names not found in the
    namespace are silently skipped — callers can run this even if some
    new tools are gated off (e.g. cluster category disabled).
    """
    for old_name, new_name in _ALIASES.items():
        target = namespace.get(new_name)
        if target is None:
            continue
        wrapped = _make_alias(old_name, new_name, target)
        mcp_server.tool()(log_tool_call(wrapped))
