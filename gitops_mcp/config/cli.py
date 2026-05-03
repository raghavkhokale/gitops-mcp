"""``gitops-mcp config`` CLI subcommands.

Currently exposes:
    - ``config show`` — print the resolved config (YAML or JSON) plus the
      list of files that were consulted.
"""
from __future__ import annotations

import json
import sys

import click
import yaml

from .loader import load_config, resolved_sources


@click.group(name="config")
def config_cli() -> None:
    """Inspect or validate the gitops-mcp config."""


@config_cli.command(name="show")
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["yaml", "json"]),
    default="yaml",
    show_default=True,
    help="Output format.",
)
@click.option(
    "--sources/--no-sources",
    default=True,
    show_default=True,
    help="Include the list of config files that were consulted.",
)
def config_show(fmt: str, sources: bool) -> None:
    """Print the resolved config.

    Useful for debugging fork-time setup and for confirming env-var
    overrides land where you expect.
    """
    cfg = load_config(refresh=True)
    payload = cfg.model_dump(mode="json")
    if fmt == "json":
        click.echo(json.dumps(payload, indent=2))
    else:
        click.echo(yaml.safe_dump(payload, sort_keys=False, default_flow_style=False), nl=False)
    if sources:
        srcs = resolved_sources()
        sys.stderr.write("\n# Config sources consulted (later wins):\n")
        if not srcs:
            sys.stderr.write("#   (none — schema defaults only)\n")
        for path in srcs:
            sys.stderr.write(f"#   {path}\n")
