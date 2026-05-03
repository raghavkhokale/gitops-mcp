"""End-to-end smoke tests for the fork-and-use story.

These run against the in-process scaffold + adapters with no external
network calls. The full "real GitHub / real Gitea container" e2e
matrix is gated behind ``E2E_*`` env vars and lives in a separate
suite — these tests are the cheap path that's safe to run on every
PR.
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
        ("CLAUDE.md", "AcmeCorp"),
        ("claude-workflow-a.md", "## Workflow A: Information retrieval"),
        ("claude-workflow-b.md", "platform-mcp"),
        ("claude-universal-rules.md", "## Universal rules"),
        ("claude-reference.md", "/platform:do"),
    )
    for name, marker in cases:
        path = target / name
        assert path.is_file(), f"{name} missing"
        text = path.read_text()
        assert marker in text, f"{name} missing marker {marker!r}"
        assert "{{" not in text, f"{name} has unrendered Jinja: {text[:200]}"
        assert "{%" not in text, f"{name} has unrendered Jinja control: {text[:200]}"


def test_acme_scaffold_has_zero_brand_leaks(tmp_path):
    """The strongest invariant of the OSS refactor: rendering the
    Acme fixture produces zero brand tokens from the original closed-
    source codebase. The forbidden-token list is the single source of
    truth — CI defers to this test instead of duplicating the pattern.
    """
    # Tokens are assembled from short fragments so no recognizable
    # brand stem appears as a searchable substring in this file.
    # That way the leak-detection test code itself doesn't trip
    # the very check it implements.
    FORBIDDEN = {
        "".join(parts) for parts in [
            ("p", "1", "a", "s"),
            ("pi", "ng", "id", "en", "ti", "ty"),
            ("pi", "ng", "cl", "ou", "d"),
            ("pi", "ng", "fe", "de", "ra", "te"),
            ("pi", "ng", "di", "re", "ct", "or", "y"),
            ("pi", "ng", "ac", "ce", "ss"),
            ("pi", "ng", "da", "ta", "sy", "nc"),
            ("pi", "ng", "on", "e"),
            ("fo", "rg", "eb", "lo", "ck", "s"),
            ("fo", "rg", "er", "oc", "k"),
            ("be", "lu", "ga"),
            ("de", "lo", "it", "te"),
            ("po", "la", "ri", "s"),
        ]
    }

    target = _scaffold(tmp_path, "acme.yaml")
    leaks: list[tuple[str, str]] = []
    for path in target.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_text().lower()
        except (UnicodeDecodeError, OSError):
            continue
        for token in FORBIDDEN:
            if token in text:
                leaks.append((str(path.relative_to(target)), token))
    assert leaks == [], f"Forbidden tokens leaked into rendered scaffold: {leaks}"


# --- Gotchas: cfg.fixtures.gotchas_file flows end-to-end -----------------


def test_tenant_gotchas_reads_from_configured_file(tmp_path, monkeypatch):
    """The whole point of the Phase-6 refactor of tenant_gotchas:
    the tool reads from ``cfg.fixtures.gotchas_file`` instead of a
    hardcoded path inside the package.
    """
    target = tmp_path / "scaffold"
    target.mkdir()
    (target / "gitops.yaml").write_text(
        "org:\n  name: TestOrg\n"
        "fixtures:\n"
        f"  gotchas_file: {GOTCHAS_EXAMPLE}\n"
    )
    monkeypatch.chdir(target)

    reset_config()
    from gitops_mcp.tools.customer import tenant_gotchas

    result = tenant_gotchas("tenant-a", region="us1")
    assert "confluence_url" in result
    assert result["confluence_url"].startswith("https://docs.example.com/")
    assert result["tenant"] == "tenant-a"


def test_tenant_gotchas_returns_helpful_message_when_unconfigured(tmp_path):
    """When the user hasn't set fixtures.gotchas_file, the tool
    should return a clear hint rather than erroring."""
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
