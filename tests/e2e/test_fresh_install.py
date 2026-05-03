"""End-to-end smoke tests for the fork-and-use story.

These run against the in-process scaffold + adapters with no external
network calls. The full "real GitHub / real Gitea container" e2e
matrix is gated behind ``E2E_*`` env vars and lives in a separate
suite — these tests are the cheap path that's safe to run on every
PR.

What this covers:

- ``gitops-mcp init`` with the Acme fixture produces a scaffold whose
  ``gitops.yaml`` round-trips through ``load_config_from`` (i.e. the
  rendered YAML re-parses into the same Config).
- The rendered ``CLAUDE.md`` index + the four ``claude-*.md`` imports
  exist at the project root and contain the substituted org name.
- ``cfg.fixtures.gotchas_file`` flows through to the
  ``tenant_gotchas`` MCP tool — pointing the config at the example
  fixture under ``examples/fixtures/`` returns the right entries.
- The ``no-leaks`` invariant from CI: rendering the Acme scaffold
  produces ZERO P1AS / pingidentity / forgeblocks / beluga / deloitte
  tokens.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from gitops_mcp.config import (
    load_config_from,
    reset_config,
)
from gitops_mcp.config.init import init_command

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "config"
GOTCHAS_EXAMPLE = REPO_ROOT / "examples" / "fixtures" / "tenant_gotchas.example.json"

FORBIDDEN_TOKENS = (
    "P1AS",
    "p1as",
    "PingIdentity",
    "Ping Identity",
    "Beluga",
    "forgeblocks",
    "deloitte",
)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    """Each test gets a clean cache + a hermetic HOME so the real
    user config never leaks in.
    """
    reset_config()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.delenv("GITOPS_MCP_CONFIG", raising=False)
    for k in [k for k in os.environ if k.startswith("GITOPS_")]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(tmp_path)
    yield
    reset_config()


def _scaffold(tmp_path: Path, fixture: str) -> Path:
    """Run ``init`` and return the scaffold root."""
    target = tmp_path / "scaffold"
    runner = CliRunner()
    result = runner.invoke(
        init_command,
        [str(target), "--config-from", str(FIXTURES / fixture)],
    )
    if result.exception and not isinstance(result.exception, SystemExit):
        import traceback

        raise AssertionError(
            f"init failed:\n{result.output}\n"
            + "".join(traceback.format_exception(result.exception))
        )
    assert result.exit_code == 0, result.output
    return target


# --- Acme: fresh-OSS happy path ------------------------------------------


def test_acme_scaffold_round_trips_through_loader(tmp_path):
    target = _scaffold(tmp_path, "acme.yaml")
    cfg = load_config_from(target / "gitops.yaml")
    assert cfg.org.name == "AcmeCorp"
    assert cfg.git_host.provider == "github"
    assert cfg.cd_system.provider == "flux"
    assert cfg.knowledge.tickets.provider == "github_issues"
    # Branch map sanity — Acme uses modern `main` for prod.
    assert cfg.git_host.branch_map["prod"] == "main"


def test_acme_scaffold_writes_all_claude_imports(tmp_path):
    """All five claude-context files exist and were rendered through
    Jinja (not left as raw .j2 markers).
    """
    target = _scaffold(tmp_path, "acme.yaml")
    cases = (
        # CLAUDE.md substitutes both org name and product prefix.
        ("CLAUDE.md", "AcmeCorp"),
        # workflow-a is fully generic by design — no org substitution,
        # just check the section header rendered.
        ("claude-workflow-a.md", "## Workflow A: Information retrieval"),
        # workflow-b doesn't reference org.name directly but does
        # substitute product_prefix into the self-id and tool prefix.
        ("claude-workflow-b.md", "platform-mcp"),
        ("claude-universal-rules.md", "## Universal rules"),
        ("claude-reference.md", "/platform:do"),
    )
    for name, marker in cases:
        path = target / name
        assert path.is_file(), f"{name} missing"
        text = path.read_text()
        assert marker in text, f"{name} missing marker {marker!r}"
        # Sanity: nothing should leave behind raw Jinja placeholders.
        assert "{{" not in text, f"{name} has unrendered Jinja: {text[:200]}"
        assert "{%" not in text, f"{name} has unrendered Jinja control: {text[:200]}"


def test_acme_scaffold_has_zero_p1as_leaks(tmp_path):
    """The whole point of the OSS refactor: rendering with a non-P1AS
    config produces ZERO leaks of the original company's branding.
    This is the same invariant the CI ``templates`` job enforces.
    """
    target = _scaffold(tmp_path, "acme.yaml")
    leaks: list[tuple[str, str]] = []
    for path in target.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for token in FORBIDDEN_TOKENS:
            if token in text:
                leaks.append((str(path.relative_to(target)), token))
    assert leaks == [], f"Forbidden tokens leaked into Acme scaffold: {leaks}"


# --- P1AS: regression fixture still renders correctly --------------------


def test_p1as_scaffold_preserves_org_specific_values(tmp_path):
    """P1AS-flavored config IS supposed to render P1AS-flavored docs —
    that's its job as a regression fixture. Confirm round-trip.
    """
    target = _scaffold(tmp_path, "p1as.yaml")
    cfg = load_config_from(target / "gitops.yaml")
    assert cfg.org.name == "PingIdentity"
    assert cfg.git_host.base_url == "https://gitlab.corp.pingidentity.com"
    assert cfg.identity.proxy_host == "teleport.auth.forgeblocks.com"
    assert len(cfg.knowledge.tickets.instances) == 2


def test_p1as_scaffold_renders_glab_in_workflow_b(tmp_path):
    """Phase-5 conditional: GitLab-based fixture renders ``glab mr
    create`` (not ``gh pr create``) in workflow-b.
    """
    target = _scaffold(tmp_path, "p1as.yaml")
    workflow_b = (target / "claude-workflow-b.md").read_text()
    assert "glab mr create" in workflow_b
    assert "gh pr create" not in workflow_b


# --- Gotchas: cfg.fixtures.gotchas_file flows end-to-end -----------------


def test_tenant_gotchas_reads_from_configured_file(tmp_path, monkeypatch):
    """The whole point of the Phase-6 refactor of tenant_gotchas:
    the tool reads from ``cfg.fixtures.gotchas_file`` instead of a
    hardcoded path inside the package. Wire up the example fixture
    and confirm a configured tenant returns the expected URL.
    """
    target = tmp_path / "scaffold"
    target.mkdir()
    # Drop a minimal gitops.yaml that points at the shipped example.
    (target / "gitops.yaml").write_text(
        "org:\n  name: TestOrg\n"
        "fixtures:\n"
        f"  gotchas_file: {GOTCHAS_EXAMPLE}\n"
    )
    monkeypatch.chdir(target)

    # Import after chdir so load_config picks up the project-local file.
    reset_config()
    from gitops_mcp.tools.customer import tenant_gotchas

    result = tenant_gotchas("tenant-a", region="us1")
    assert "confluence_url" in result
    assert result["confluence_url"].startswith("https://docs.example.com/")
    assert result["tenant"] == "tenant-a"


def test_tenant_gotchas_returns_helpful_message_when_unconfigured(tmp_path):
    """When the user hasn't set fixtures.gotchas_file, the tool
    should return a clear hint rather than erroring — that's the
    fork-friendly behavior baked into Phase 6.
    """
    reset_config()
    from gitops_mcp.tools.customer import tenant_gotchas

    result = tenant_gotchas("tenant-a", region="us1")
    assert "message" in result
    assert "gotchas_file" in result["message"]


# --- mcp.json server name derives from product_prefix --------------------


def test_acme_mcp_json_server_name_derives_from_product_prefix(tmp_path):
    target = _scaffold(tmp_path, "acme.yaml")
    payload = json.loads((target / ".mcp.json").read_text())
    # acme.yaml has product_prefix=platform → mcp server key "platform"
    assert "platform" in payload["mcpServers"]
    assert payload["mcpServers"]["platform"]["command"] == "gitops-mcp-server"
    assert (
        payload["mcpServers"]["platform"]["env"]["GITOPS_DISABLED_CATEGORIES"]
        == "cluster"
    )


def test_p1as_mcp_json_server_name_derives_from_product_prefix(tmp_path):
    target = _scaffold(tmp_path, "p1as.yaml")
    payload = json.loads((target / ".mcp.json").read_text())
    # p1as.yaml has product_prefix=p1as → mcp server key "p1as"
    assert "p1as" in payload["mcpServers"]
    assert payload["mcpServers"]["p1as"]["command"] == "gitops-mcp-server"
    # Atlassian MCP also registered (P1AS uses Jira + Confluence).
    assert "atlassian" in payload["mcpServers"]
