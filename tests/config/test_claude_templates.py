"""Tests for the Claude-context template renders.

Covers: file presence (5 imports + index), provider-specific divergence
(GitLab vs. GitHub PR commands; ArgoCD vs. Flux source-of-truth rows),
brand-strip cleanliness (no leftover ``p1as`` / ``P1AS`` outside legitimate
config-driven values), and the "no Atlassian section when not configured"
contract.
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


def test_all_five_claude_files_rendered_for_p1as(tmp_path):
    rendered = _render(tmp_path / "scaffold", "p1as.yaml")
    assert all(rendered.values())  # non-empty


def test_all_five_claude_files_rendered_for_acme(tmp_path):
    rendered = _render(tmp_path / "scaffold", "acme.yaml")
    assert all(rendered.values())


# --- P1AS-flavored content -------------------------------------------------


def test_p1as_render_includes_org_name_and_provider_strings(tmp_path):
    r = _render(tmp_path / "scaffold", "p1as.yaml")
    assert "PingIdentity" in r["CLAUDE.md"]
    assert "p1as-mcp" in r["CLAUDE.md"]
    assert "gitlab.corp.pingidentity.com" in r["reference"]
    assert "teleport.auth.forgeblocks.com" not in r["workflow-b"]
    # Both Jira instances rendered as separate matrix rows.
    assert "PDO" in r["universal"]
    assert "P1ASSD" in r["universal"]


def test_p1as_uses_glab_for_pr_creation(tmp_path):
    r = _render(tmp_path / "scaffold", "p1as.yaml")
    assert "glab mr create" in r["workflow-b"]
    assert "gh pr create" not in r["workflow-b"]


def test_p1as_argocd_cli_warning_present(tmp_path):
    """P1AS fixture sets cd_system.provider=argocd → the
    'never use the argocd CLI' rule should render."""
    r = _render(tmp_path / "scaffold", "p1as.yaml")
    assert "ArgoCD — never use the CLI" in r["universal"]


def test_p1as_protected_branches_listed(tmp_path):
    r = _render(tmp_path / "scaffold", "p1as.yaml")
    # P1AS fixture lists: dev, test, stage, master, customer-hub, main
    text = r["universal"]
    for branch in ("dev", "test", "stage", "master", "customer-hub"):
        assert f"`{branch}`" in text, f"protected branch {branch!r} missing"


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
    assert "/p1as:" not in r["reference"]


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


# --- Brand-strip cleanliness -----------------------------------------------


@pytest.mark.parametrize("fixture", ["acme.yaml"])
def test_acme_render_has_no_leftover_p1as_strings(tmp_path, fixture):
    """Rendering with a non-P1AS config must not leak any P1AS
    branding through hardcoded template strings."""
    r = _render(tmp_path / "scaffold", fixture)
    combined = "\n".join(r.values())
    # Note: don't put "platform" in here — Acme's product_prefix is "platform"
    # so it legitimately appears throughout the rendered docs. Same for
    # "tenant", "main", etc.
    forbidden = ["P1AS", "p1as", "PingIdentity", "Ping Identity", "Beluga", "forgeblocks"]
    leaks = [tok for tok in forbidden if tok in combined]
    assert leaks == [], f"Acme render leaked: {leaks}"


# --- Provider-specific URL patterns ---------------------------------------


def test_reference_renders_config_repo_url_pattern(tmp_path):
    r = _render(tmp_path / "scaffold", "p1as.yaml")
    # Pattern includes the {tenant} placeholder for users to read.
    assert "{tenant}" in r["reference"]


def test_workflow_b_uses_workspace_root_from_config(tmp_path):
    """``workspace_root`` from the P1AS fixture (~/pingcloud/customers)
    should appear in the B1a "tenant task targets" section."""
    r = _render(tmp_path / "scaffold", "p1as.yaml")
    # P1AS fixture sets workspace_root: ~/pingcloud/customers
    assert "~/pingcloud/customers" in r["workflow-b"]


def test_workflow_b_branch_map_pretty_listed(tmp_path):
    r = _render(tmp_path / "scaffold", "p1as.yaml")
    # Pretty list rendered in the "Signs you may be following the wrong workflow" section.
    text = r["workflow-b"]
    assert "`dev=dev`" in text
    assert "`prod=master`" in text


# --- Universal rules: env-branch awareness section ------------------------


def test_universal_rules_lists_branch_map_per_env(tmp_path):
    r = _render(tmp_path / "scaffold", "acme.yaml")
    # Acme: dev=dev, prod=main
    assert "`dev` → `dev`" in r["universal"]
    assert "`prod` → `main`" in r["universal"]


# --- Workflow A search hint conditional ----------------------------------


def test_workflow_a_mentions_local_markdown_for_acme(tmp_path):
    """Acme uses docs.provider=markdown — Phase A3's search hint
    should mention the local Markdown root, not Glean/Polaris."""
    r = _render(tmp_path / "scaffold", "acme.yaml")
    assert "Markdown" in r["workflow-a"] or "markdown" in r["workflow-a"]
    assert "Glean" not in r["workflow-a"]
