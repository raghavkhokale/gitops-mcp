"""Tests for ``gitops-mcp.config.loader``.

Covers: schema validation against both reference fixtures, the four-layer
merge order (defaults → user file → repo file → env vars), env-var coercion
and nesting, and the ``load_config_from`` direct-load path.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from gitops_mcp.config import (
    Config,
    load_config,
    load_config_from,
    reset_config,
    resolved_sources,
)

FIXTURES = Path(__file__).parent.parent / "fixtures" / "config"


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    """Each test gets a clean cache + a fake HOME so the real
    ``~/.config/gitops-mcp/config.yaml`` (if any) never leaks in.
    """
    reset_config()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.delenv("GITOPS_MCP_CONFIG", raising=False)
    # Drop any GITOPS_* env from the host shell so test output is deterministic.
    for key in [k for k in os.environ if k.startswith("GITOPS_")]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    yield
    reset_config()


def test_p1as_fixture_validates():
    cfg = load_config_from(FIXTURES / "p1as.yaml")
    assert cfg.org.name == "PingIdentity"
    assert cfg.git_host.provider == "gitlab"
    assert cfg.git_host.base_url == "https://gitlab.corp.pingidentity.com"
    assert cfg.git_host.profile_repo.enabled is True
    assert cfg.git_host.branch_map["prod"] == "master"
    assert cfg.identity.provider == "teleport"
    assert cfg.identity.proxy_host == "teleport.auth.forgeblocks.com"
    assert len(cfg.knowledge.tickets.instances) == 2
    assert cfg.knowledge.tickets.instances[1].projects == ["P1ASSD"]
    assert cfg.knowledge.docs.space_keys == ["ST"]
    assert cfg.artifacts.buckets.primary == "csg-beluga"


def test_acme_fixture_validates_with_minimal_keys():
    cfg = load_config_from(FIXTURES / "acme.yaml")
    assert cfg.org.name == "AcmeCorp"
    assert cfg.git_host.provider == "github"
    assert cfg.git_host.profile_repo.enabled is False
    assert cfg.identity.provider == "none"
    assert cfg.identity.proxy_host is None
    assert cfg.cd_system.provider == "flux"
    assert cfg.knowledge.docs.provider == "markdown"
    assert cfg.knowledge.docs.local_root == "./docs/runbooks"
    assert cfg.artifacts.provider == "none"


def test_unknown_keys_rejected():
    # Baseline: the fixture itself is valid.
    load_config_from(FIXTURES / "p1as.yaml")
    # Adding an unknown top-level key must be rejected.
    data = yaml.safe_load((FIXTURES / "p1as.yaml").read_text())
    data["totally_unknown_top_level_key"] = "boom"
    with pytest.raises(ValueError):
        Config.model_validate(data)


def test_invalid_provider_rejected():
    data = {"git_host": {"provider": "gerrit"}}
    with pytest.raises(ValueError):
        Config.model_validate(data)


def test_defaults_only_loads(tmp_path, monkeypatch):
    """No config files anywhere → schema defaults still validate."""
    cfg = load_config()
    assert isinstance(cfg, Config)
    assert cfg.org.name == "MyOrg"
    assert cfg.git_host.provider == "github"


def test_user_file_overrides_defaults(tmp_path, monkeypatch):
    user_cfg = tmp_path / ".config" / "gitops-mcp" / "config.yaml"
    user_cfg.parent.mkdir(parents=True)
    user_cfg.write_text("org:\n  name: FromUser\n")

    cfg = load_config(refresh=True)
    assert cfg.org.name == "FromUser"


def test_repo_file_overrides_user_file(tmp_path, monkeypatch):
    user_cfg = tmp_path / ".config" / "gitops-mcp" / "config.yaml"
    user_cfg.parent.mkdir(parents=True)
    user_cfg.write_text("org:\n  name: FromUser\n")

    repo_cfg = tmp_path / "gitops.yaml"
    repo_cfg.write_text("org:\n  name: FromRepo\n")

    cfg = load_config(refresh=True)
    assert cfg.org.name == "FromRepo"


def test_env_var_overrides_files(tmp_path, monkeypatch):
    repo_cfg = tmp_path / "gitops.yaml"
    repo_cfg.write_text("git_host:\n  base_url: https://from-file.example\n")
    monkeypatch.setenv("GITOPS_GIT_HOST__BASE_URL", "https://from-env.example")

    cfg = load_config(refresh=True)
    assert cfg.git_host.base_url == "https://from-env.example"


def test_env_var_coerces_bools_and_null(tmp_path, monkeypatch):
    monkeypatch.setenv("GITOPS_GIT_HOST__PROFILE_REPO__ENABLED", "true")
    monkeypatch.setenv("GITOPS_IDENTITY__PROXY_HOST", "null")

    cfg = load_config(refresh=True)
    assert cfg.git_host.profile_repo.enabled is True
    assert cfg.identity.proxy_host is None


def test_gitops_mcp_config_var_redirects_user_path(tmp_path, monkeypatch):
    """``GITOPS_MCP_CONFIG`` overrides where the user-level file is read."""
    custom_path = tmp_path / "custom" / "config.yaml"
    custom_path.parent.mkdir()
    custom_path.write_text("org:\n  name: FromCustomPath\n")
    monkeypatch.setenv("GITOPS_MCP_CONFIG", str(custom_path))

    cfg = load_config(refresh=True)
    assert cfg.org.name == "FromCustomPath"


def test_resolved_sources_lists_files_consulted(tmp_path):
    user_cfg = tmp_path / ".config" / "gitops-mcp" / "config.yaml"
    user_cfg.parent.mkdir(parents=True)
    user_cfg.write_text("org:\n  name: A\n")
    repo_cfg = tmp_path / "gitops.yaml"
    repo_cfg.write_text("org:\n  name: B\n")

    sources = resolved_sources()
    assert user_cfg in sources
    assert repo_cfg in sources


def test_caching_avoids_disk_rereads(tmp_path):
    user_cfg = tmp_path / ".config" / "gitops-mcp" / "config.yaml"
    user_cfg.parent.mkdir(parents=True)
    user_cfg.write_text("org:\n  name: First\n")

    cfg1 = load_config()
    user_cfg.write_text("org:\n  name: Second\n")
    cfg2 = load_config()  # should hit cache, not see "Second"
    assert cfg1.org.name == cfg2.org.name == "First"

    cfg3 = load_config(refresh=True)
    assert cfg3.org.name == "Second"


def test_top_level_must_be_mapping(tmp_path):
    repo_cfg = tmp_path / "gitops.yaml"
    repo_cfg.write_text("- not\n- a\n- mapping\n")
    with pytest.raises(ValueError):
        load_config(refresh=True)


def test_branch_map_default_uses_main_not_master():
    """Public default branch is ``main`` (modern git default), not gitops-mcp's ``master``."""
    cfg = Config()
    assert cfg.git_host.branch_map["prod"] == "main"
