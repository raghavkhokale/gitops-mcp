"""gitops-mcp CLI."""
import json

import click

from gitops_mcp.ssm.commands import ssm
from gitops_mcp.config.cli import config_cli
from gitops_mcp.config.init import init_command


@click.group(context_settings=dict(help_option_names=["-h", "--help"]))
def cli():
    """gitops-mcp — CLI + MCP server for approval-gated GitOps workflows."""


cli.add_command(ssm)
cli.add_command(config_cli)
cli.add_command(init_command)


@cli.group()
def auth():
    """Authentication management for the configured identity provider."""


@auth.command("status")
def auth_status_cmd():
    """Show authentication status for all services."""
    from gitops_mcp.tools.auth import auth_status

    status = auth_status()
    for service, info in status.items():
        is_ok = info.get(
            "authenticated", info.get("configured", info.get("installed", False))
        )
        symbol = click.style("OK", fg="green") if is_ok else click.style("!!", fg="yellow")
        click.echo(f"  {symbol}  {service}: {json.dumps(info)}")


@auth.command("login")
@click.option(
    "--provider",
    "-p",
    multiple=True,
    type=click.Choice(["teleport", "aws"]),
    help="Providers to login to",
)
def auth_login_cmd(provider):
    """Login to services (Teleport, AWS)."""
    from gitops_mcp.tools.auth import auth_login

    providers = list(provider) if provider else None
    result = auth_login(providers)
    for service, info in result.items():
        click.echo(f"  {service}: {json.dumps(info)}")
