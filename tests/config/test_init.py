"""Tests for ``gitops-mcp init``.

The interactive path is exercised in a separate manual fork drill (Phase
9). Here we cover only the non-interactive ``--config-from`` path, which
is what tests, CI, and "fork-with-same-config-as-colleague" use.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from gitops_mcp.config import load_config_from
from gitops_mcp.config.init import init_command

FIXTURES = Path(__file__).parent.parent / "fixtures" / "config"


def _run_init(args: list[str]) -> tuple[int, str]:
    runner = CliRunner()
    result = runner.invoke(init_command, args)
    if result.exception and not isinstance(result.exception, SystemExit):
        # Surface the traceback in the assertion message.
        import traceback

        tb = "".join(traceback.format_exception(result.exception))
        return result.exit_code, (result.output or "") + "\n" + tb
    return result.exit_code, result.output or ""


def test_init_p1as_fixture_writes_expected_files(tmp_path):
    target = tmp_path / "scaffold"
    code, output = _run_init(
        [str(target), "--config-from", str(FIXTURES / "p1as.yaml")]
    )
    assert code == 0, output

    expected = [
        "gitops.yaml",
        ".gitignore",
        ".mcp.json",
        "README.md",
        "CLAUDE.md",
        "docs/runbooks/example.md",
        "tenants/.keep",
    ]
    for rel in expected:
        path = target / rel
        assert path.is_file(), f"missing {rel}\noutput:\n{output}"

    # Sentinel: tenants/ exists and is empty (other than .keep)
    tenants = target / "tenants"
    assert tenants.is_dir()
    assert {p.name for p in tenants.iterdir()} == {".keep"}


def test_generated_gitops_yaml_round_trips(tmp_path):
    target = tmp_path / "scaffold"
    code, _ = _run_init(
        [str(target), "--config-from", str(FIXTURES / "p1as.yaml")]
    )
    assert code == 0

    # The rendered gitops.yaml must validate against the same schema.
    cfg = load_config_from(target / "gitops.yaml")
    assert cfg.org.name == "PingIdentity"
    assert cfg.git_host.provider == "gitlab"
    assert cfg.git_host.profile_repo.enabled is True
    assert cfg.identity.proxy_host == "teleport.auth.forgeblocks.com"
    assert len(cfg.knowledge.tickets.instances) == 2


def test_acme_fixture_renders_minimal_scaffold(tmp_path):
    target = tmp_path / "tenant-b"
    code, _ = _run_init(
        [str(target), "--config-from", str(FIXTURES / "acme.yaml")]
    )
    assert code == 0

    cfg = load_config_from(target / "gitops.yaml")
    assert cfg.org.name == "AcmeCorp"
    assert cfg.git_host.provider == "github"
    assert cfg.identity.provider == "none"

    # README mentions the chosen providers — sanity check substitution.
    readme = (target / "README.md").read_text()
    assert "AcmeCorp" in readme
    assert "github" in readme
    assert "flux" in readme


def test_mcp_json_is_valid_json_with_renamed_server(tmp_path):
    target = tmp_path / "scaffold"
    code, _ = _run_init(
        [str(target), "--config-from", str(FIXTURES / "p1as.yaml")]
    )
    assert code == 0

    payload = json.loads((target / ".mcp.json").read_text())
    # Server key derives from product_prefix (p1as.yaml fixture → "p1as").
    assert "mcpServers" in payload
    assert "p1as" in payload["mcpServers"]
    server = payload["mcpServers"]["p1as"]
    assert server["command"] == "gitops-mcp-server"
    # Cluster category disabled in fixture → propagated to env var.
    assert server["env"]["GITOPS_DISABLED_CATEGORIES"] == "cluster"


def test_mcp_json_includes_atlassian_when_jira_or_confluence_configured(tmp_path):
    target = tmp_path / "with-atlassian"
    code, _ = _run_init(
        [str(target), "--config-from", str(FIXTURES / "p1as.yaml")]
    )
    assert code == 0
    payload = json.loads((target / ".mcp.json").read_text())
    assert "atlassian" in payload["mcpServers"]


def test_mcp_json_omits_atlassian_when_acme_config(tmp_path):
    target = tmp_path / "no-atlassian"
    code, _ = _run_init(
        [str(target), "--config-from", str(FIXTURES / "acme.yaml")]
    )
    assert code == 0
    payload = json.loads((target / ".mcp.json").read_text())
    assert "atlassian" not in payload["mcpServers"]


def test_init_refuses_non_empty_target_without_force(tmp_path):
    target = tmp_path / "occupied"
    target.mkdir()
    (target / "stray.txt").write_text("don't clobber me")

    code, output = _run_init(
        [str(target), "--config-from", str(FIXTURES / "acme.yaml")]
    )
    assert code != 0
    assert "not empty" in output.lower()
    # The stray file is untouched.
    assert (target / "stray.txt").read_text() == "don't clobber me"


def test_init_overwrites_with_force(tmp_path):
    target = tmp_path / "occupied"
    target.mkdir()
    (target / "stray.txt").write_text("ok to clobber")

    code, _ = _run_init(
        [
            str(target),
            "--config-from",
            str(FIXTURES / "acme.yaml"),
            "--force",
        ]
    )
    assert code == 0
    assert (target / "gitops.yaml").is_file()
    # We don't actively wipe — pre-existing sibling files stay; we just
    # write the templates over whatever was there. Behavior matches the
    # plan: --force unblocks; it doesn't promise a pristine wipe.
    assert (target / "stray.txt").is_file()


def test_github_user_substitution_lands_in_readme(tmp_path):
    target = tmp_path / "with-user"
    code, _ = _run_init(
        [
            str(target),
            "--config-from",
            str(FIXTURES / "acme.yaml"),
            "--github-user",
            "raghav",
        ]
    )
    assert code == 0
    readme = (target / "README.md").read_text()
    assert "github.com/raghav/gitops-mcp" in readme


def test_target_is_a_file_errors_clearly(tmp_path):
    bad = tmp_path / "i-am-a-file"
    bad.write_text("hi")
    code, output = _run_init(
        [str(bad), "--config-from", str(FIXTURES / "acme.yaml")]
    )
    # Click rejects the path before our handler runs (file_okay=False).
    assert code != 0


def test_default_target_is_current_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, _ = _run_init(["--config-from", str(FIXTURES / "acme.yaml")])
    assert code == 0
    assert (tmp_path / "gitops.yaml").is_file()


def test_round_trip_yaml_is_well_formed(tmp_path):
    """Whatever we render must parse as YAML — no trailing-comma traps."""
    target = tmp_path / "scaffold"
    _run_init([str(target), "--config-from", str(FIXTURES / "p1as.yaml")])
    raw = (target / "gitops.yaml").read_text()
    parsed = yaml.safe_load(raw)
    assert isinstance(parsed, dict)
    assert "org" in parsed and parsed["org"]["name"] == "PingIdentity"
