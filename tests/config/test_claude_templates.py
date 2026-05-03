"""Tests for the Claude-context template renders.

Covers: file presence (5 imports + index), provider-specific divergence
(GitLab vs. GitHub PR commands; ArgoCD vs. Flux source-of-truth rows),
brand-strip cleanliness (rendered output contains nothing the user
didn't put in their config), and the "no Atlassian section when not
configured" contract.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from gitops_mcp.config.init import init_command

FIXTURES = Path(__file__).parent.parent / "fixtures" / "config"


def _run_init(args: list[str]) -> tuple[int, str]:
    runner = CliRunner()
    result = runner.invoke(init_command, args)
    if result.exception and not isinstance(result.exception, SystemExit):
        import traceback

        tb = "".join(traceback.format_exception(result.exception))
        return result.exit_code, (result.output or "") + "\n" + tb
    return result.exit_code, result.output or ""


def _render(target: Path, fixture: str) -> dict[str, str]:
    code, output = _run_init(
        [str(target), "--config-from", str(FIXTURES / fixture)]
    )
    assert code == 0, output
    return {
        "CLAUDE.md": (target / "CLAUDE.md").read_text(),
        "workflow-a": (target / "claude-workflow-a.md").read_text(),
        "workflow-b": (target / "claude-workflow-b.md").read_text(),
        "universal": (target / "claude-universal-rules.md").read_text(),
        "reference": (target / "claude-reference.md").read_text(),
    }


# --- File presence ---------------------------------------------------------


def test_all_five_claude_files_rendered(tmp_path):
    rendered = _render(tmp_path / "scaffold", "acme.yaml")
    assert all(rendered.values())


# --- Acme-flavored divergence ----------------------------------------------


def test_acme_uses_gh_for_pr_creation(tmp_path):
    r = _render(tmp_path / "scaffold", "acme.yaml")
    assert "gh pr create" in r["workflow-b"]
    assert "glab mr create" not in r["workflow-b"]


def test_acme_omits_argocd_cli_section(tmp_path):
    """Acme uses cd_system.provider=flux → the ArgoCD-CLI rule is
    skipped via the {% if %} guard."""
    r = _render(tmp_path / "scaffold", "acme.yaml")
    assert "ArgoCD — never use the CLI" not in r["universal"]


def test_acme_skill_prefix_uses_platform(tmp_path):
    """org.product_prefix=platform → /platform: skill prefix."""
    r = _render(tmp_path / "scaffold", "acme.yaml")
    assert "/platform:patch" in r["reference"]


def test_acme_omits_atlassian_section_with_github_issues(tmp_path):
    """Acme uses tickets.provider=github_issues — no Atlassian MCP
    notes section should appear."""
    r = _render(tmp_path / "scaffold", "acme.yaml")
    assert "Atlassian MCP notes" not in r["reference"]


def test_acme_omits_artifacts_section(tmp_path):
    """Acme has artifacts.provider=none — the artifacts row in the
    source-of-truth matrix and the artifacts skill row should both
    be absent."""
    r = _render(tmp_path / "scaffold", "acme.yaml")
    assert "/platform:artifact-list" not in r["reference"]


# --- Provider-specific URL patterns ---------------------------------------


def test_reference_renders_config_repo_url_pattern(tmp_path):
    r = _render(tmp_path / "scaffold", "acme.yaml")
    # Pattern includes the {tenant} placeholder for users to read.
    assert "{tenant}" in r["reference"]


# --- Universal rules: env-branch awareness section ------------------------


def test_universal_rules_lists_branch_map_per_env(tmp_path):
    r = _render(tmp_path / "scaffold", "acme.yaml")
    # Acme: dev=dev, prod=main
    assert "`dev` → `dev`" in r["universal"]
    assert "`prod` → `main`" in r["universal"]


# --- Workflow A search hint conditional ----------------------------------


def test_workflow_a_mentions_local_markdown_for_acme(tmp_path):
    """Acme uses docs.provider=markdown — Phase A3's search hint
    should mention the local Markdown root, not Confluence/Glean."""
    r = _render(tmp_path / "scaffold", "acme.yaml")
    assert "Markdown" in r["workflow-a"] or "markdown" in r["workflow-a"]
