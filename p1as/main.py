"""p1as CLI"""
import json
import sys

import click
from p1as.ssm.commands import ssm
from p1as.secret.commands import secret
from p1as.artifact.commands import artifact
from p1as.patch.commands import patch
from p1as.misc.commands import misc
from p1as.customer.commands import customer
from p1as.config.cli import config_cli
from p1as.config.init import init_command


@click.group(context_settings=dict(help_option_names=['-h', '--help']))
def cli():
    """p1as CLI"""


# Register existing command groups (from beops-cli)
cli.add_command(ssm)
cli.add_command(secret)
cli.add_command(artifact)
cli.add_command(patch)
cli.add_command(misc)
cli.add_command(customer)
cli.add_command(config_cli)
cli.add_command(init_command)


# --- New commands ---


@cli.command()
@click.option("--check", is_flag=True, default=False,
              help="Verify prerequisites only — do not write any files.")
def setup(check: bool):
    """Write .mcp.json for Claude Code and verify prerequisites.

    Without --check: writes .mcp.json in the current directory (if missing)
    and prints the Claude Code marketplace install command.

    With --check: verifies prerequisites only (SSH git access, pipx, claude,
    tsh, aws) without writing any files.
    """
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    checks: list[tuple[str, str, bool]] = []

    # --- Prerequisite checks (always run) ---

    # 1. Python version
    py_version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    checks.append(("Python", py_version, True))

    # 2. pipx
    pipx_path = shutil.which("pipx")
    checks.append(("pipx", "installed" if pipx_path else "NOT FOUND — install via: brew install pipx", bool(pipx_path)))

    # 3. claude (Claude Code CLI)
    claude_path = shutil.which("claude")
    checks.append(("claude (Claude Code)", "installed" if claude_path else "NOT FOUND — install via: npm install -g @anthropic-ai/claude-code", bool(claude_path)))

    # 4. tsh (Teleport)
    tsh_path = shutil.which("tsh")
    checks.append(("Teleport (tsh)", "installed" if tsh_path else "NOT FOUND — install via: brew install teleport", bool(tsh_path)))

    # 5. AWS CLI
    aws_path = shutil.which("aws")
    checks.append(("AWS CLI", "installed" if aws_path else "NOT FOUND — install via: brew install awscli", bool(aws_path)))

    # 6. SSH key works for git (non-blocking — failure is a warning, not fatal)
    try:
        result = subprocess.run(
            ["ssh", "-T", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=5",
             "git@github.com"],
            capture_output=True, text=True, timeout=10,
        )
        # GitHub returns exit code 1 with "successfully authenticated" in stderr
        ssh_ok = "successfully authenticated" in (result.stderr or "").lower() or result.returncode == 1
    except Exception:
        ssh_ok = False
    checks.append(("SSH key (git@github.com)", "working" if ssh_ok else "not configured or unreachable", ssh_ok))

    if check:
        # --check mode: print results and exit without writing files
        click.echo()
        for name, detail, ok in checks:
            symbol = click.style("OK", fg="green") if ok else click.style("!!", fg="yellow")
            click.echo(f"  {symbol}  {name}: {detail}")
        click.echo()
        all_ok = all(ok for _, _, ok in checks)
        if all_ok:
            click.secho("  All prerequisites satisfied.", fg="green")
        else:
            click.secho("  Some prerequisites are missing — see items marked !! above.", fg="yellow")
        click.echo()
        return

    # --- Write .mcp.json (if missing) ---
    MCP_JSON = Path.cwd() / ".mcp.json"
    MCP_CONTENT = {
        "mcpServers": {
            "p1as": {"command": "p1as-server", "args": []},
            "atlassian": {"type": "http", "url": "https://mcp.atlassian.com/v1/mcp"},
            "glean": {"type": "http", "url": "https://pingidentity-be.glean.com/mcp/default"},
        }
    }

    if MCP_JSON.exists():
        checks.append((".mcp.json", f"already exists at {MCP_JSON} (skipped)", True))
    else:
        with open(MCP_JSON, "w") as f:
            json.dump(MCP_CONTENT, f, indent=2)
            f.write("\n")
        checks.append((".mcp.json", f"written to {MCP_JSON}", True))

    # --- Create p1as config/log directories ---
    P1AS_LOG_DIR = Path.home() / ".config" / "p1as" / "logs"
    P1AS_LOG_DIR.mkdir(parents=True, exist_ok=True)
    checks.append(("Audit log dir", str(P1AS_LOG_DIR), True))

    # --- Print results ---
    click.echo()
    for name, detail, ok in checks:
        symbol = click.style("OK", fg="green") if ok else click.style("!!", fg="yellow")
        click.echo(f"  {symbol}  {name}: {detail}")

    click.echo()
    all_ok = all(ok for _, _, ok in checks)

    if all_ok:
        click.secho("  Setup complete!", fg="green")
    else:
        click.secho("  Setup complete with warnings — see items marked !! above.", fg="yellow")

    click.echo("  Next: inside Claude Code, install the p1as plugin:")
    click.echo("    /plugin marketplace add git@github.com:ping-internal/p1as-claude-plugins.git")
    click.echo("    /plugin install p1as@p1as-claude-plugins")
    click.echo()


@cli.group()
def auth():
    """Authentication management for Teleport, AWS, and Atlassian."""


@auth.command("status")
def auth_status_cmd():
    """Show authentication status for all services."""
    from p1as.tools.auth import auth_status

    status = auth_status()
    for service, info in status.items():
        is_ok = info.get("authenticated", info.get("configured", info.get("installed", False)))
        symbol = click.style("OK", fg="green") if is_ok else click.style("!!", fg="yellow")
        click.echo(f"  {symbol}  {service}: {json.dumps(info)}")


@auth.command("login")
@click.option("--provider", "-p", multiple=True, type=click.Choice(["teleport", "aws"]), help="Providers to login to")
def auth_login_cmd(provider):
    """Login to services (Teleport, AWS)."""
    import json
    from p1as.tools.auth import auth_login

    providers = list(provider) if provider else None
    result = auth_login(providers)
    for service, info in result.items():
        click.echo(f"  {service}: {json.dumps(info)}")


# ---------------------------------------------------------------------------
# Plugin management — bypasses Claude Code's /plugin commands so plugin state
# is managed regardless of cwd. The /plugin uninstall slash command writes a
# project-scoped disable into .claude/settings.local.json when run from a
# project directory, which silently breaks the plugin when re-launching from
# elsewhere. These subcommands operate directly on user-global state.
# ---------------------------------------------------------------------------


PLUGIN_KEY = "p1as@p1as-claude-plugins"


def _plugin_paths():
    """Return paths used for plugin state management."""
    from pathlib import Path

    home = Path.home()
    return {
        "installed": home / ".claude" / "plugins" / "installed_plugins.json",
        "settings": home / ".claude" / "settings.json",
        "cache_base": home / ".claude" / "plugins" / "cache" / "p1as-claude-plugins" / "p1as",
    }


def _find_heal_script():
    """Locate heal-plugin-install.sh.

    The script is shipped INSIDE the package (p1as/scripts/) so it travels
    with pipx installs — engineers do not need a source clone for `p1as plugin
    install/status/uninstall` to work.

    Lookup order:
      1. p1as/scripts/heal-plugin-install.sh next to this file (the canonical
         in-package location — works for pipx installs AND editable installs)
      2. <repo-root>/scripts/heal-plugin-install.sh (legacy/symlink path for
         backward compat with anyone whose hooks point at the old location)
      3. ~/pingcloud/upgrades/p1as-mcp/p1as/scripts/heal-plugin-install.sh
         (canonical dev clone, in-package path)
      4. ~/pingcloud/upgrades/p1as-mcp/scripts/heal-plugin-install.sh
         (canonical dev clone, legacy path / symlink)
    """
    from pathlib import Path

    here = Path(__file__).resolve()
    candidates = [
        here.parent / "scripts" / "heal-plugin-install.sh",
        here.parent.parent / "scripts" / "heal-plugin-install.sh",
        Path.home() / "pingcloud" / "upgrades" / "p1as-mcp" / "p1as" / "scripts" / "heal-plugin-install.sh",
        Path.home() / "pingcloud" / "upgrades" / "p1as-mcp" / "scripts" / "heal-plugin-install.sh",
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


@cli.group()
def plugin():
    """Manage the p1as Claude Code plugin install state.

    Use these instead of Claude Code's /plugin commands. They operate on
    user-global state regardless of cwd, so plugin management works the same
    from any directory — including project directories.
    """


@plugin.command("status")
def plugin_status_cmd():
    """Show plugin install state, scope, version, and any project-local overrides."""
    import json
    import subprocess
    from pathlib import Path

    paths = _plugin_paths()

    # Install state
    if paths["installed"].exists():
        data = json.loads(paths["installed"].read_text())
        entries = data.get("plugins", {}).get(PLUGIN_KEY, [])
        if entries:
            for e in entries:
                scope = e.get("scope", "?")
                version = e.get("version", "?")
                project = e.get("projectPath", "")
                marker = "✓" if scope == "user" else "⚠"
                click.echo(f"  {marker} install: scope={scope} version={version}{f' projectPath={project}' if project else ''}")
        else:
            click.echo("  ✗ not installed (no entry in installed_plugins.json)")
    else:
        click.echo("  ✗ no installed_plugins.json")

    # User-global enable
    if paths["settings"].exists():
        s = json.loads(paths["settings"].read_text())
        ug = s.get("enabledPlugins", {}).get(PLUGIN_KEY)
        marker = "✓" if ug is True else ("⚠" if ug is False else "✗")
        click.echo(f"  {marker} user-global enabledPlugins: {ug!r}")

    # Project-local overrides
    result = subprocess.run(
        ["find", str(Path.home() / "pingcloud"), "-maxdepth", "5",
         "-name", "settings.local.json", "-path", "*/.claude/*"],
        capture_output=True, text=True
    )
    overrides = []
    for path in filter(None, result.stdout.strip().split("\n")):
        try:
            d = json.loads(Path(path).read_text())
            v = d.get("enabledPlugins", {}).get(PLUGIN_KEY)
            if v is not None:
                overrides.append((path, v))
        except Exception:
            continue
    if overrides:
        click.echo("  ⚠ project-local overrides:")
        for path, v in overrides:
            click.echo(f"      {path}: {v!r}")
    else:
        click.echo("  ✓ no project-local overrides")


@plugin.command("install")
@click.option("--quiet", is_flag=True, default=False,
              help="Suppress per-step output. Healing actions still execute; "
                   "only the chatter is muted. Useful in SessionStart hooks "
                   "where you want self-heal to run silently every session.")
def plugin_install_cmd(quiet):
    """Install (or repair) the plugin at user scope, enabled globally.

    Equivalent to running heal-plugin-install.sh. If state is already healthy
    this is a no-op and exits 0. If broken: bumps the patch version, re-mirrors
    the plugin, populates the cache, writes a user-scoped install entry, and
    clears any project-local override.

    Use this from anywhere — cwd does NOT matter.

    For use in a SessionStart hook (portable across machines):
        bash -c 'p1as plugin install --quiet || true'
    """
    import subprocess

    heal = _find_heal_script()
    if not heal:
        click.echo(
            click.style("[plugin install] could not locate heal-plugin-install.sh", fg="red"),
            err=True,
        )
        click.echo(
            "  Checked: in-package scripts/, repo-root scripts/ symlink, and "
            "~/pingcloud/upgrades/p1as-mcp/p1as/scripts/heal-plugin-install.sh",
            err=True,
        )
        sys.exit(1)
    if not quiet:
        click.echo(f"[plugin install] running {heal} ...")
    cmd = ["bash", str(heal)]
    if quiet:
        cmd.append("--quiet")
    result = subprocess.run(cmd, cwd=str(heal.parent.parent))
    sys.exit(result.returncode)


@plugin.command("uninstall")
@click.option("--keep-cache", is_flag=True, help="Don't delete the plugin cache (rare).")
def plugin_uninstall_cmd(keep_cache):
    """Uninstall the plugin cleanly — at user scope, no project-local leakage.

    Removes the user-scoped install entry, sets enabledPlugins to false at
    user scope, scrubs any project-local override, and clears the cache.
    Safe to run from any directory.

    To re-install: run `p1as plugin install`.
    """
    import json
    import shutil
    import subprocess
    from pathlib import Path

    paths = _plugin_paths()

    # 1. Remove install entry
    if paths["installed"].exists():
        data = json.loads(paths["installed"].read_text())
        if PLUGIN_KEY in data.get("plugins", {}):
            del data["plugins"][PLUGIN_KEY]
            paths["installed"].write_text(json.dumps(data, indent=2) + "\n")
            click.echo(f"  ✓ removed install entry from {paths['installed']}")

    # 2. Set enabledPlugins to false at user scope (explicit disable)
    if paths["settings"].exists():
        s = json.loads(paths["settings"].read_text())
        s.setdefault("enabledPlugins", {})[PLUGIN_KEY] = False
        paths["settings"].write_text(json.dumps(s, indent=2) + "\n")
        click.echo(f"  ✓ set enabledPlugins[{PLUGIN_KEY}] = false in user-global settings")

    # 3. Scrub project-local overrides (clean state across the board)
    result = subprocess.run(
        ["find", str(Path.home() / "pingcloud"), "-maxdepth", "5",
         "-name", "settings.local.json", "-path", "*/.claude/*"],
        capture_output=True, text=True
    )
    swept = 0
    for path in filter(None, result.stdout.strip().split("\n")):
        try:
            p = Path(path)
            d = json.loads(p.read_text())
            ep = d.get("enabledPlugins", {})
            if PLUGIN_KEY in ep:
                del ep[PLUGIN_KEY]
                if ep:
                    d["enabledPlugins"] = ep
                else:
                    d.pop("enabledPlugins", None)
                p.write_text(json.dumps(d, indent=2) + "\n")
                swept += 1
        except Exception:
            continue
    click.echo(f"  ✓ scrubbed {swept} project-local override(s)")

    # 4. Clear cache (unless --keep-cache)
    if not keep_cache and paths["cache_base"].parent.exists():
        target = paths["cache_base"].parent
        if target.exists():
            shutil.rmtree(target)
            click.echo(f"  ✓ removed cache at {target}")

    click.echo("")
    click.echo("Plugin uninstalled. Restart Claude Code (CLI) or reload the VS Code window.")
    click.echo("To reinstall: p1as plugin install")
