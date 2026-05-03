"""Tests for the Phase-3 backward-compat alias layer.

Confirms that the old MCP tool names continue to resolve through the
new implementations and that calling them emits a ``DeprecationWarning``
naming both the old and new tool. When the aliases are removed in the
next minor release, this whole file goes with them.
"""
from __future__ import annotations

import warnings

import pytest

from gitops_mcp import _compat


@pytest.mark.parametrize(
    ("old_name", "new_name"),
    [
        ("customer_info", "tenant_info"),
        ("customer_list", "tenant_list"),
        ("customer_envs", "tenant_envs"),
        ("customer_gotchas", "tenant_gotchas"),
        ("csr_read", "config_read"),
        ("csr_list", "config_list"),
        ("csr_render", "config_render"),
        ("csr_render_resource", "config_render_resource"),
        ("p1as_query", "org_query"),
        ("p1as_references", "references"),
    ],
)
def test_alias_table_round_trips(old_name: str, new_name: str):
    """Every documented alias is in the canonical table."""
    assert _compat._ALIASES[old_name] == new_name


def test_alias_emits_deprecation_warning_naming_both_tools():
    """Calling under the old name surfaces a ``DeprecationWarning``."""
    sentinel = object()
    target = lambda *a, **kw: sentinel  # noqa: E731

    alias = _compat._make_alias("old_tool", "new_tool", target)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = alias()

    assert result is sentinel
    assert len(caught) == 1
    msg = str(caught[0].message)
    assert "old_tool" in msg and "new_tool" in msg
    assert issubclass(caught[0].category, DeprecationWarning)


def test_alias_preserves_name_for_mcp_registration():
    """``__name__`` must report the *old* name so the MCP framework
    registers the wrapper under that name.
    """
    target = lambda: None  # noqa: E731
    alias = _compat._make_alias("old_tool", "new_tool", target)
    assert alias.__name__ == "old_tool"
    assert alias.__qualname__ == "old_tool"


def test_register_aliases_skips_missing_targets():
    """Aliases for new-tools that aren't loaded (e.g. category disabled)
    must be silently skipped, not crash registration.
    """
    registered: list[str] = []

    class _FakeMCP:
        def tool(self):
            def decorator(fn):
                registered.append(fn.__name__)
                return fn
            return decorator

    fake = _FakeMCP()
    # Only one of the ten new tools is in the namespace.
    namespace = {"tenant_info": lambda tenant: {"ok": True}}

    _compat.register_aliases(fake, namespace)

    # Only the one alias whose target exists got registered.
    assert registered == ["customer_info"]


def test_compat_imports_expose_helpers():
    """Ensure the public surface stays small and intentional."""
    assert hasattr(_compat, "register_aliases")
    assert hasattr(_compat, "_ALIASES")
    assert isinstance(_compat._ALIASES, dict)
    assert len(_compat._ALIASES) >= 10
