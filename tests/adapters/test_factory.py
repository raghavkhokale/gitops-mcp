"""Factory routing tests — every provider in the schema must be
constructible from a valid Config and the right concrete class must
come back. No external services are touched.
"""
from __future__ import annotations

import pytest

from gitops_mcp.adapters import (
    get_cd,
    get_docs,
    get_git_host,
    get_identity,
    get_tickets,
    reset_adapters,
)
from gitops_mcp.adapters.base import (
    CDAdapter,
    DocsAdapter,
    GitHostAdapter,
    IdentityAdapter,
    TicketAdapter,
)
from gitops_mcp.config import reset_config
from gitops_mcp.config.schema import Config


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    """Each test gets clean caches and a hermetic HOME so the real
    user config can't leak in."""
    reset_config()
    reset_adapters()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.delenv("GITOPS_MCP_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    # Drop GITOPS_* env that might be set by the host shell.
    import os

    for k in [k for k in os.environ if k.startswith("GITOPS_")]:
        monkeypatch.delenv(k, raising=False)
    yield
    reset_config()
    reset_adapters()


def _write_repo_cfg(tmp_path, body: str) -> None:
    """Drop a gitops.yaml in cwd so load_config picks it up."""
    (tmp_path / "gitops.yaml").write_text(body)


# --- Git host ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "expected_class"),
    [
        ("github", "GitHubAdapter"),
        ("gitlab", "GitLabAdapter"),
        ("bitbucket", "BitbucketAdapter"),
    ],
)
def test_git_host_factory_routes_each_provider(tmp_path, provider, expected_class):
    _write_repo_cfg(
        tmp_path,
        f"git_host:\n  provider: {provider}\n  base_url: https://example.com\n",
    )
    adapter = get_git_host()
    assert isinstance(adapter, GitHostAdapter)
    assert adapter.__class__.__name__ == expected_class
    assert adapter.provider == provider


# --- CD --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "expected_class"),
    [
        ("argocd", "ArgoCDAdapter"),
        ("flux", "FluxAdapter"),
        ("none", "NoopCDAdapter"),
    ],
)
def test_cd_factory_routes_each_provider(tmp_path, provider, expected_class):
    _write_repo_cfg(tmp_path, f"cd_system:\n  provider: {provider}\n")
    adapter = get_cd()
    assert isinstance(adapter, CDAdapter)
    assert adapter.__class__.__name__ == expected_class


# --- Identity --------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "expected_class"),
    [
        ("teleport", "TeleportAdapter"),
        ("none", "NoopIdentityAdapter"),
    ],
)
def test_identity_factory_routes_each_provider(tmp_path, provider, expected_class):
    _write_repo_cfg(
        tmp_path, f"identity:\n  provider: {provider}\n  proxy_host: tele.example.com\n"
    )
    adapter = get_identity()
    assert isinstance(adapter, IdentityAdapter)
    assert adapter.__class__.__name__ == expected_class


# --- Tickets ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "expected_class"),
    [
        ("jira", "JiraAdapter"),
        ("github_issues", "GitHubIssuesAdapter"),
        ("none", "NoopTicketAdapter"),
    ],
)
def test_tickets_factory_routes_each_provider(tmp_path, provider, expected_class):
    body = f"knowledge:\n  tickets:\n    provider: {provider}\n"
    if provider != "none":
        body += (
            "    instances:\n"
            "      - name: dev\n"
            "        base_url: https://example.com/owner/repo\n"
        )
    _write_repo_cfg(tmp_path, body)
    adapter = get_tickets()
    assert isinstance(adapter, TicketAdapter)
    assert adapter.__class__.__name__ == expected_class


# --- Docs ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "expected_class"),
    [
        ("confluence", "ConfluenceAdapter"),
        ("markdown", "MarkdownAdapter"),
        ("none", "NoopDocsAdapter"),
    ],
)
def test_docs_factory_routes_each_provider(tmp_path, provider, expected_class):
    body = f"knowledge:\n  docs:\n    provider: {provider}\n"
    if provider == "confluence":
        body += "    base_url: https://example.atlassian.net\n"
    elif provider == "markdown":
        body += "    local_root: ./docs/runbooks\n"
    _write_repo_cfg(tmp_path, body)
    adapter = get_docs()
    assert isinstance(adapter, DocsAdapter)
    assert adapter.__class__.__name__ == expected_class


# --- Caching ---------------------------------------------------------------


def test_factory_caches_adapter_instance(tmp_path):
    _write_repo_cfg(tmp_path, "git_host:\n  provider: github\n")
    a = get_git_host()
    b = get_git_host()
    assert a is b


def test_reset_adapters_drops_cache(tmp_path):
    _write_repo_cfg(tmp_path, "git_host:\n  provider: github\n")
    a = get_git_host()
    reset_adapters()
    b = get_git_host()
    assert a is not b


# --- Bad config rejected ---------------------------------------------------


def test_unknown_provider_raises_clear_error(tmp_path):
    _write_repo_cfg(tmp_path, "git_host:\n  provider: gerrit\n")
    with pytest.raises(ValueError):
        get_git_host()
