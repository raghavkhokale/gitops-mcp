"""Contract tests parametrized over every git-host adapter.

Tests the deterministic surface — URL building, branch mapping, web
links, profile-repo gating. PR and search ops require external CLIs
or local clones and are covered by integration tests gated behind
``E2E_*`` env vars (out of scope for default test runs).
"""
from __future__ import annotations

import pytest

from gitops_mcp.adapters.git_host import (
    bitbucket as bb_mod,
    github as gh_mod,
    gitlab as gl_mod,
)
from gitops_mcp.config.schema import (
    Config,
    ConfigRepoSpec,
    GitHostConfig,
    OrgConfig,
    ProfileRepoSpec,
)


def _cfg(
    *,
    provider: str,
    base_url: str,
    org: str,
    name_pattern: str = "{tenant}-config",
    fallbacks: list[str] | None = None,
    profile_enabled: bool = False,
    profile_host: str | None = None,
    profile_pattern: str | None = None,
) -> Config:
    return Config(
        org=OrgConfig(name="Test", product_prefix="test"),
        git_host=GitHostConfig(
            provider=provider,
            base_url=base_url,
            config_repo=ConfigRepoSpec(
                org_or_group=org,
                name_pattern=name_pattern,
                fallbacks=fallbacks or [],
            ),
            profile_repo=ProfileRepoSpec(
                enabled=profile_enabled,
                host=profile_host,
                name_pattern=profile_pattern,
            ),
            branch_map={"dev": "dev", "prod": "main"},
        ),
    )


@pytest.fixture(
    params=[
        ("github", gh_mod.GitHubAdapter, "https://github.com"),
        ("gitlab", gl_mod.GitLabAdapter, "https://gitlab.com"),
        ("bitbucket", bb_mod.BitbucketAdapter, "https://bitbucket.org"),
    ],
    ids=["github", "gitlab", "bitbucket"],
)
def adapter_factory(request):
    """Yields ``(provider_name, builder_fn)`` where ``builder_fn(cfg)``
    instantiates the matching concrete adapter."""
    provider, cls, default_base = request.param
    return provider, cls, default_base


# --- Branch map ------------------------------------------------------------


def test_branch_for_env_returns_mapped_branch(adapter_factory):
    provider, cls, base = adapter_factory
    a = cls(_cfg(provider=provider, base_url=base, org="tenant-b"))
    assert a.branch_for_env("dev") == "dev"
    assert a.branch_for_env("prod") == "main"


def test_branch_for_env_unknown_raises(adapter_factory):
    provider, cls, base = adapter_factory
    a = cls(_cfg(provider=provider, base_url=base, org="tenant-b"))
    with pytest.raises(KeyError):
        a.branch_for_env("staging-not-mapped")


# --- Tenant placeholder substitution ---------------------------------------


def test_config_repo_url_substitutes_tenant(adapter_factory):
    provider, cls, base = adapter_factory
    a = cls(_cfg(provider=provider, base_url=base, org="tenant-b"))
    url = a.config_repo_url("foo")
    assert "foo-config" in url
    assert "tenant-b" in url


def test_profile_repo_disabled_returns_none(adapter_factory):
    provider, cls, base = adapter_factory
    a = cls(_cfg(provider=provider, base_url=base, org="tenant-b"))
    assert a.profile_repo_url("foo") is None


def test_profile_repo_enabled_returns_url(adapter_factory):
    provider, cls, base = adapter_factory
    a = cls(
        _cfg(
            provider=provider,
            base_url=base,
            org="tenant-b",
            profile_enabled=True,
            profile_pattern="{tenant}-profile",
        )
    )
    url = a.profile_repo_url("foo")
    assert url is not None and "foo-profile" in url


# --- Web URL ---------------------------------------------------------------


def test_web_url_includes_ref_and_path(adapter_factory):
    provider, cls, base = adapter_factory
    a = cls(_cfg(provider=provider, base_url=base, org="tenant-b"))
    url = a.web_url("foo", "main", "k8s/values.yaml")
    assert "foo-config" in url
    assert "main" in url
    assert "k8s/values.yaml" in url


# --- Provider-specific shape -----------------------------------------------


def test_github_clone_url_uses_ssh_form():
    a = gh_mod.GitHubAdapter(_cfg(provider="github", base_url="https://github.com", org="tenant-b"))
    url = a.config_repo_url("foo")
    assert url.startswith("git@github.com:tenant-b/")
    assert url.endswith(".git")


def test_gitlab_supports_nested_groups():
    a = gl_mod.GitLabAdapter(
        _cfg(provider="gitlab", base_url="https://gitlab.example.com", org="parent/child")
    )
    url = a.config_repo_url("foo")
    assert "parent/child/foo-config.git" in url


def test_gitlab_web_url_uses_dash_blob_segment():
    a = gl_mod.GitLabAdapter(
        _cfg(provider="gitlab", base_url="https://gitlab.example.com", org="tenant-b")
    )
    assert "/-/blob/" in a.web_url("foo", "main", "x.yaml")


def test_bitbucket_server_uses_projects_path():
    a = bb_mod.BitbucketAdapter(
        _cfg(provider="bitbucket", base_url="https://bitbucket.example.com", org="ENG")
    )
    url = a.web_url("foo", "main", "k8s.yaml")
    assert "/projects/ENG/repos/foo-config/browse/" in url


def test_bitbucket_cloud_uses_workspace_src_path():
    a = bb_mod.BitbucketAdapter(
        _cfg(provider="bitbucket", base_url="https://bitbucket.org", org="tenant-b")
    )
    url = a.web_url("foo", "main", "k8s.yaml")
    assert "/tenant-b/foo-config/src/main/" in url


def test_bitbucket_pr_creation_raises_clearly_until_implemented():
    a = bb_mod.BitbucketAdapter(
        _cfg(provider="bitbucket", base_url="https://bitbucket.org", org="tenant-b")
    )
    with pytest.raises(RuntimeError) as exc:
        a.create_pr("foo", source_branch="x", target_branch="y", title="t", body="b")
    assert "not yet implemented" in str(exc.value).lower()
