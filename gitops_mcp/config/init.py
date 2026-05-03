"""``gitops-mcp init`` — scaffold a new project tree.

Two modes:

- **Interactive** (default): prompts the user through the backend choices,
  then renders the templates under ``templates/init/`` into ``target_dir``.
- **Non-interactive** (``--config-from FILE``): loads a pre-baked Config
  YAML and skips all prompts — used by tests, CI, and "I want to fork
  with the same settings as my colleague" workflows.

The command refuses to overwrite a non-empty target by default. Pass
``--force`` to wipe and regenerate.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .schema import (
    ArtifactBuckets,
    ArtifactsConfig,
    CDConfig,
    ClusterAccessConfig,
    Config,
    ConfigRepoSpec,
    DocsConfig,
    GitHostConfig,
    IdentityConfig,
    KnowledgeConfig,
    LoggingConfig,
    OrgConfig,
    ProfileRepoSpec,
    TicketInstance,
    TicketsConfig,
)
from .loader import load_config_from

_TEMPLATES_ROOT = Path(__file__).parent / "templates"
TEMPLATE_DIR = _TEMPLATES_ROOT / "init"
CLAUDE_TEMPLATE_DIR = _TEMPLATES_ROOT / "claude"

# Files that map 1:1 from <name>.j2 in TEMPLATE_DIR → <name> in target.
# Order is stable for deterministic output reporting.
_TEMPLATES: list[tuple[str, str]] = [
    ("gitops.yaml.j2", "gitops.yaml"),
    (".gitignore.j2", ".gitignore"),
    (".mcp.json.j2", ".mcp.json"),
    ("README.md.j2", "README.md"),
    ("runbook-example.md.j2", "docs/runbooks/example.md"),
]

# Claude-context files (CLAUDE.md + 4 imports). Rendered from a separate
# template dir so Phase 5's templates can evolve without touching the
# init scaffold list.
_CLAUDE_TEMPLATES: list[tuple[str, str]] = [
    ("CLAUDE.md.j2", "CLAUDE.md"),
    ("claude-workflow-a.md.j2", "claude-workflow-a.md"),
    ("claude-workflow-b.md.j2", "claude-workflow-b.md"),
    ("claude-universal-rules.md.j2", "claude-universal-rules.md"),
    ("claude-reference.md.j2", "claude-reference.md"),
]


@click.command(name="init")
@click.argument(
    "target_dir",
    type=click.Path(file_okay=False, resolve_path=True),
    default=".",
)
@click.option(
    "--config-from",
    "config_from",
    type=click.Path(exists=True, dir_okay=False, resolve_path=True),
    default=None,
    help="Non-interactive: load a pre-baked config YAML and skip prompts.",
)
@click.option(
    "--force/--no-force",
    default=False,
    show_default=True,
    help="Overwrite a non-empty target directory.",
)
@click.option(
    "--github-user",
    default=None,
    help="Your personal GitHub username (used in generated README links).",
)
def init_command(
    target_dir: str,
    config_from: str | None,
    force: bool,
    github_user: str | None,
) -> None:
    """Scaffold a new gitops-mcp project at TARGET_DIR.

    With no arguments, scaffolds in the current directory. The MCP
    server itself stays where pipx installed it — this command only
    writes your project-level config + workspace stubs.
    """
    target = Path(target_dir)
    _ensure_target_writable(target, force=force)

    if config_from:
        cfg = load_config_from(config_from)
        click.echo(f"Loaded config from {config_from}")
    else:
        cfg = _interactive_config()

    target.mkdir(parents=True, exist_ok=True)
    (target / "tenants").mkdir(exist_ok=True)
    (target / "docs" / "runbooks").mkdir(parents=True, exist_ok=True)
    (target / "tenants" / ".keep").touch()

    written = _render_all(target, cfg, github_user=github_user)

    click.secho(f"\nScaffold ready at {target}", fg="green", bold=True)
    click.echo("Files written:")
    for path in written:
        click.echo(f"  + {path.relative_to(target)}")
    click.echo()
    click.echo("Next steps:")
    click.echo(f"  cd {target}")
    click.echo("  gitops-mcp config show         # confirm the resolved config")
    click.echo("  git init && git add . && git commit -m 'initial scaffold'")


def _ensure_target_writable(target: Path, *, force: bool) -> None:
    if not target.exists():
        return
    if not target.is_dir():
        raise click.ClickException(f"{target} exists and is not a directory.")
    if any(target.iterdir()) and not force:
        raise click.ClickException(
            f"{target} is not empty. Pass --force to overwrite."
        )


def _render_all(
    target: Path,
    cfg: Config,
    *,
    github_user: str | None,
) -> list[Path]:
    context: dict[str, Any] = {
        "cfg": cfg,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "github_user": github_user,
    }
    written: list[Path] = []
    written.extend(_render_set(_jinja_env(TEMPLATE_DIR), _TEMPLATES, target, context))
    written.extend(
        _render_set(_jinja_env(CLAUDE_TEMPLATE_DIR), _CLAUDE_TEMPLATES, target, context)
    )
    return written


def _render_set(
    env: Environment,
    templates: list[tuple[str, str]],
    target: Path,
    context: dict[str, Any],
) -> list[Path]:
    out: list[Path] = []
    for tmpl_name, dest_rel in templates:
        tmpl = env.get_template(tmpl_name)
        rendered = tmpl.render(**context)
        if not rendered.endswith("\n"):
            rendered += "\n"
        dest = target / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(rendered, encoding="utf-8")
        out.append(dest)
    return out


def _jinja_env(template_dir: Path = TEMPLATE_DIR) -> Environment:
    return Environment(
        loader=FileSystemLoader(str(template_dir)),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        autoescape=False,
    )


# ---------------------------------------------------------------------------
# Interactive prompts
# ---------------------------------------------------------------------------

_GIT_PROVIDERS = ("github", "gitlab", "bitbucket")
_CD_PROVIDERS = ("argocd", "flux", "none")
_IDENTITY_PROVIDERS = ("teleport", "none")
_TICKET_PROVIDERS = ("jira", "github_issues", "none")
_DOCS_PROVIDERS = ("confluence", "markdown", "none")
_ARTIFACT_PROVIDERS = ("s3", "gcs", "none")


def _interactive_config() -> Config:
    """Walk the user through the backend choices and return a Config."""
    click.secho("\ngitops-mcp init — scaffold a new project", bold=True)
    click.echo("Answer a few questions; defaults in []. Press Enter to accept.\n")

    org_name = click.prompt("Organization name", default="MyOrg")
    product_prefix = click.prompt(
        "Product prefix (used in branch slugs / log namespaces)",
        default="platform",
    )

    git_provider = _prompt_choice("Git host provider", _GIT_PROVIDERS, default="github")
    git_base_url = click.prompt(
        "Git host base URL",
        default=_default_git_base_url(git_provider),
    )
    config_repo_org = click.prompt(
        "Config-repo org/group (e.g. 'acme-platform')",
        default=org_name.lower().replace(" ", "-"),
    )
    config_repo_pattern = click.prompt(
        "Config-repo name pattern ({tenant} placeholder allowed)",
        default="{tenant}-config",
    )

    profile_repo_enabled = click.confirm(
        "Use a separate profile-repo per tenant?",
        default=False,
    )
    profile_repo: ProfileRepoSpec
    if profile_repo_enabled:
        profile_repo = ProfileRepoSpec(
            enabled=True,
            host=click.prompt("Profile-repo host", default=git_base_url),
            name_pattern=click.prompt(
                "Profile-repo name pattern", default="{tenant}-profile"
            ),
        )
    else:
        profile_repo = ProfileRepoSpec(enabled=False)

    branch_map = _prompt_branch_map()

    cd_provider = _prompt_choice("CD system", _CD_PROVIDERS, default="none")
    cd_api_url = None
    if cd_provider != "none":
        cd_api_url = click.prompt(
            f"{cd_provider} API URL (optional, blank to skip)",
            default="",
            show_default=False,
        ).strip() or None

    identity_provider = _prompt_choice(
        "Identity / cluster-access provider", _IDENTITY_PROVIDERS, default="none"
    )
    identity = IdentityConfig(provider=identity_provider)
    if identity_provider == "teleport":
        identity = IdentityConfig(
            provider="teleport",
            proxy_host=click.prompt("Teleport proxy host"),
            auth_method=click.prompt("Auth method (sso/local)", default="sso"),
        )

    tickets = _prompt_tickets()
    docs = _prompt_docs()
    artifacts = _prompt_artifacts()

    workspace_root = click.prompt(
        "Where to clone tenant repos locally",
        default=f"~/gitops/{product_prefix}/tenants",
    )

    return Config(
        org=OrgConfig(name=org_name, product_prefix=product_prefix),
        git_host=GitHostConfig(
            provider=git_provider,
            base_url=git_base_url.rstrip("/"),
            config_repo=ConfigRepoSpec(
                org_or_group=config_repo_org,
                name_pattern=config_repo_pattern,
            ),
            profile_repo=profile_repo,
            branch_map=branch_map,
        ),
        cd_system=CDConfig(provider=cd_provider, api_url=cd_api_url),
        identity=identity,
        knowledge=KnowledgeConfig(tickets=tickets, docs=docs),
        artifacts=artifacts,
        cluster_access=ClusterAccessConfig(workspace_root=workspace_root),
        logging=LoggingConfig(),
    )


def _prompt_choice(label: str, options: tuple[str, ...], *, default: str) -> str:
    return click.prompt(
        f"{label} [{'/'.join(options)}]",
        type=click.Choice(options, case_sensitive=False),
        default=default,
        show_choices=False,
    )


def _default_git_base_url(provider: str) -> str:
    return {
        "github": "https://github.com",
        "gitlab": "https://gitlab.com",
        "bitbucket": "https://bitbucket.org",
    }[provider]


def _prompt_branch_map() -> dict[str, str]:
    customize = click.confirm(
        "Customize the env→branch mapping (default: dev/test/stage/prod=main)?",
        default=False,
    )
    if not customize:
        return {"dev": "dev", "test": "test", "stage": "stage", "prod": "main"}

    raw = click.prompt(
        "Provide as 'env=branch' pairs separated by commas "
        "(e.g. 'dev=dev,prod=master')"
    )
    pairs = [p.strip() for p in raw.split(",") if p.strip()]
    return dict(p.split("=", 1) for p in pairs)


def _prompt_tickets() -> TicketsConfig:
    provider = _prompt_choice(
        "Tickets provider", _TICKET_PROVIDERS, default="none"
    )
    if provider == "none":
        return TicketsConfig(provider="none")
    instances: list[TicketInstance] = []
    while True:
        name = click.prompt(
            f"Instance name (e.g. 'dev'). Blank to stop.",
            default="",
            show_default=False,
        ).strip()
        if not name:
            if instances:
                break
            click.echo("  (need at least one instance for non-'none' provider)")
            continue
        base_url = click.prompt(f"  Base URL for '{name}'")
        projects_raw = click.prompt(
            f"  Projects/repos (comma-separated, optional)",
            default="",
            show_default=False,
        ).strip()
        projects = [p.strip() for p in projects_raw.split(",") if p.strip()]
        instances.append(
            TicketInstance(name=name, base_url=base_url, projects=projects)
        )
    return TicketsConfig(provider=provider, instances=instances)


def _prompt_docs() -> DocsConfig:
    provider = _prompt_choice("Docs provider", _DOCS_PROVIDERS, default="none")
    if provider == "none":
        return DocsConfig(provider="none")
    if provider == "markdown":
        return DocsConfig(
            provider="markdown",
            local_root=click.prompt(
                "Path to local docs root", default="./docs/runbooks"
            ),
        )
    base_url = click.prompt("Confluence base URL")
    space_keys_raw = click.prompt(
        "Space keys (comma-separated)", default="", show_default=False
    ).strip()
    return DocsConfig(
        provider="confluence",
        base_url=base_url,
        space_keys=[k.strip() for k in space_keys_raw.split(",") if k.strip()],
    )


def _prompt_artifacts() -> ArtifactsConfig:
    provider = _prompt_choice(
        "Artifacts provider", _ARTIFACT_PROVIDERS, default="none"
    )
    if provider == "none":
        return ArtifactsConfig(provider="none")
    primary = click.prompt(
        "Primary bucket name", default="", show_default=False
    ).strip() or None
    binary = click.prompt(
        "Binary/artifacts bucket name (optional)",
        default="",
        show_default=False,
    ).strip() or None
    return ArtifactsConfig(
        provider=provider,
        buckets=ArtifactBuckets(primary=primary, binary=binary),
    )
