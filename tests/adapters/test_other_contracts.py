"""Contract tests for the CD, identity, and knowledge adapters.

CD + identity + Confluence + Jira impls all hit external services via
shell-out or HTTP. We exercise only the deterministic surface (init,
provider attribute, no-op behavior, error paths) without touching the
network.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from gitops_mcp.adapters.base import (
    CDApplication,
    DocPage,
    DocsAdapter,
    IdentityAdapter,
    TicketAdapter,
)
from gitops_mcp.adapters.cd import noop as cd_noop
from gitops_mcp.adapters.identity import noop as id_noop
from gitops_mcp.adapters.knowledge import (
    confluence as conf_mod,
    github_issues as gh_issues_mod,
    jira as jira_mod,
    markdown as md_mod,
    noop as kb_noop,
)
from gitops_mcp.config.schema import (
    Config,
    DocsConfig,
    KnowledgeConfig,
    TicketInstance,
    TicketsConfig,
)


def _bare_cfg() -> Config:
    return Config()


# --- CD: noop --------------------------------------------------------------


def test_cd_noop_get_application_returns_none():
    a = cd_noop.NoopCDAdapter(_bare_cfg())
    assert a.get_application("t", "dev") is None


def test_cd_noop_sync_status_reports_no_cd_configured():
    a = cd_noop.NoopCDAdapter(_bare_cfg())
    s = a.get_sync_status("t", "dev")
    assert s["in_sync"] is False
    assert "no CD" in s["extra"]["reason"]


def test_cd_noop_list_resources_empty():
    a = cd_noop.NoopCDAdapter(_bare_cfg())
    assert a.list_resources("t", "dev") == []


# --- Identity: noop --------------------------------------------------------


def test_identity_noop_always_active():
    a = id_noop.NoopIdentityAdapter(_bare_cfg())
    assert a.is_active() is True
    assert a.kube_context("t", "dev") is None
    assert a.login_command("t", "dev") is None
    assert a.whoami() == {}


# --- Tickets: noop ---------------------------------------------------------


def test_tickets_noop_returns_empty_and_raises_on_create():
    a = kb_noop.NoopTicketAdapter(_bare_cfg())
    assert a.get_ticket("X-1") is None
    assert a.search_tickets("anything") == []
    with pytest.raises(RuntimeError):
        a.create_ticket(instance="x", project="p", title="t", body="b")
    with pytest.raises(RuntimeError):
        a.comment_ticket("X-1", "hi")


def test_jira_requires_at_least_one_instance():
    cfg = Config(
        knowledge=KnowledgeConfig(
            tickets=TicketsConfig(provider="jira", instances=[]),
        )
    )
    with pytest.raises(ValueError):
        jira_mod.JiraAdapter(cfg)


def test_github_issues_requires_at_least_one_instance():
    cfg = Config(
        knowledge=KnowledgeConfig(
            tickets=TicketsConfig(provider="github_issues", instances=[]),
        )
    )
    with pytest.raises(ValueError):
        gh_issues_mod.GitHubIssuesAdapter(cfg)


def test_github_issues_repo_extracted_from_base_url():
    cfg = Config(
        knowledge=KnowledgeConfig(
            tickets=TicketsConfig(
                provider="github_issues",
                instances=[
                    TicketInstance(
                        name="default",
                        base_url="https://github.com/tenant-b/platform/issues",
                    )
                ],
            )
        )
    )
    a = gh_issues_mod.GitHubIssuesAdapter(cfg)
    # _repo strips a trailing /issues for the user's convenience
    assert a._repo(cfg.knowledge.tickets.instances[0]) == "tenant-b/platform"


def test_jira_picks_first_instance_when_unspecified():
    cfg = Config(
        knowledge=KnowledgeConfig(
            tickets=TicketsConfig(
                provider="jira",
                instances=[
                    TicketInstance(name="dev", base_url="https://a.example", projects=["A"]),
                    TicketInstance(name="ops", base_url="https://b.example", projects=["B"]),
                ],
            )
        )
    )
    a = jira_mod.JiraAdapter(cfg)
    assert a._pick_instance(None).name == "dev"
    assert a._pick_instance("ops").name == "ops"
    with pytest.raises(ValueError):
        a._pick_instance("does-not-exist")


def test_jira_routes_ticket_to_instance_by_project_prefix():
    cfg = Config(
        knowledge=KnowledgeConfig(
            tickets=TicketsConfig(
                provider="jira",
                instances=[
                    TicketInstance(name="dev", base_url="https://a.example", projects=["DEV"]),
                    TicketInstance(name="ops", base_url="https://b.example", projects=["OPS"]),
                ],
            )
        )
    )
    a = jira_mod.JiraAdapter(cfg)
    assert a._instance_for_ticket("OPS-42").name == "ops"
    assert a._instance_for_ticket("DEV-7").name == "dev"
    # Unknown project prefix falls back to the first instance.
    assert a._instance_for_ticket("UNKNOWN-1").name == "dev"


# --- Docs: noop + markdown -------------------------------------------------


def test_docs_noop_returns_none_and_empty():
    a = kb_noop.NoopDocsAdapter(_bare_cfg())
    assert a.get_page("anything") is None
    assert a.search_docs("anything") == []


def test_markdown_requires_local_root():
    cfg = Config(
        knowledge=KnowledgeConfig(docs=DocsConfig(provider="markdown", local_root=None))
    )
    with pytest.raises(ValueError):
        md_mod.MarkdownAdapter(cfg)


def test_markdown_indexes_files_under_local_root(tmp_path):
    (tmp_path / "rotate-tls.md").write_text("# Rotate TLS Certificates\n\nSteps go here.")
    (tmp_path / "buffers.md").write_text("# Increase nginx buffer size\n\nFor large headers.")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "secrets.md").write_text("# Sealed secret rotation\n\nSee tls runbook.")

    cfg = Config(
        knowledge=KnowledgeConfig(
            docs=DocsConfig(provider="markdown", local_root=str(tmp_path))
        )
    )
    a = md_mod.MarkdownAdapter(cfg)

    pages = a.search_docs("buffer")
    assert len(pages) == 1
    assert pages[0].title == "Increase nginx buffer size"
    # Body excerpt populated, URL points at the file path.
    assert pages[0].body_excerpt is not None
    assert pages[0].url.endswith("buffers.md")


def test_markdown_get_page_resolves_relative_path(tmp_path):
    (tmp_path / "a.md").write_text("# Alpha\n\nbody")
    cfg = Config(
        knowledge=KnowledgeConfig(
            docs=DocsConfig(provider="markdown", local_root=str(tmp_path))
        )
    )
    a = md_mod.MarkdownAdapter(cfg)
    page = a.get_page("a.md")
    assert page is not None and page.title == "Alpha"
    # Path-traversal attempts return None (don't escape local_root).
    assert a.get_page("../escape.md") is None


def test_confluence_requires_base_url():
    cfg = Config(
        knowledge=KnowledgeConfig(docs=DocsConfig(provider="confluence", base_url=None))
    )
    with pytest.raises(ValueError):
        conf_mod.ConfluenceAdapter(cfg)
