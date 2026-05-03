"""Thin CLI wrapper — calls tools/ directly for scripting and CI.

Every MCP tool has a corresponding CLI command here.  The CLI calls the same
Python functions in tools/ that the MCP server exposes — no LLM, no MCP
protocol overhead.

Usage:
    p1as cluster connect -c axa -e dev
    p1as cluster query "kubectl get pods -n ping-cloud"
    p1as secret list -c axa -e dev
    p1as patch list -c axa -e dev
    p1as drift detect -c axa -e dev

Output:
    Default is rich table/panel.  --json flag outputs raw JSON for scripting.
"""

from __future__ import annotations

import json as _json
import sys

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_json_output = False


def _print(data: dict | list, title: str | None = None):
    """Print tool output — JSON if --json flag, otherwise Rich panel."""
    if _json_output:
        click.echo(_json.dumps(data, indent=2, default=str))
        return

    if isinstance(data, list):
        if not data:
            console.print("[dim]No results[/dim]")
            return
        # Render list of dicts as a table
        if isinstance(data[0], dict):
            table = Table(title=title, show_lines=True)
            for key in data[0]:
                table.add_column(key, overflow="fold")
            for row in data:
                table.add_row(*[str(v) for v in row.values()])
            console.print(table)
        else:
            for item in data:
                console.print(item)
        return

    if isinstance(data, dict):
        if "error" in data:
            console.print(f"[red]Error:[/red] {data['error']}")
            sys.exit(1)

        # Render as a panel with key-value pairs
        lines = []
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                v = _json.dumps(v, indent=2, default=str)
            lines.append(f"[bold]{k}:[/bold] {v}")
        console.print(Panel("\n".join(lines), title=title or ""))
        return

    console.print(data)


# ---------------------------------------------------------------------------
# Root group
# ---------------------------------------------------------------------------


@click.group(context_settings=dict(help_option_names=["-h", "--help"]))
@click.option("--json", "use_json", is_flag=True, help="Output raw JSON (for scripting/CI).")
def ops(use_json: bool):
    """P1AS Platform — thin CLI calling the same tools as the MCP server."""
    global _json_output
    _json_output = use_json


@ops.command("shell-completion")
@click.argument("shell", type=click.Choice(["bash", "zsh", "fish"]), default="zsh")
def shell_completion_cmd(shell):
    """Generate shell completion script.

    Install with:
        eval "$(p1as-cli shell-completion zsh)"
    Or add to your shell profile:
        p1as-cli shell-completion zsh >> ~/.zshrc
    """
    import os

    env_var = "_P1AS_CLI_COMPLETE"
    shell_map = {
        "bash": "bash_source",
        "zsh": "zsh_source",
        "fish": "fish_source",
    }
    os.environ[env_var] = shell_map[shell]
    try:
        ops.main(standalone_mode=False)
    except SystemExit:
        pass
    finally:
        os.environ.pop(env_var, None)


# ---------------------------------------------------------------------------
# Cluster
# ---------------------------------------------------------------------------


@ops.group()
def cluster():
    """Kubernetes cluster operations via Teleport.

    Disabled when P1AS_DISABLED_CATEGORIES contains 'cluster' (default).
    """
    from gitops_mcp.server import category_enabled

    if not category_enabled("cluster"):
        click.echo(
            "[cluster] Cluster operations are currently disabled in this tool.\n"
            "  Reason: pending creation of a read-only service account.\n"
            "  To re-enable: remove 'cluster' from P1AS_DISABLED_CATEGORIES env var\n"
            "  (typically set in .mcp.json for Claude Code, or in your shell for CLI use).",
            err=True,
        )
        sys.exit(2)


@cluster.command("connect")
@click.option("-c", "--customer", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment (dev/test/stage/prod).")
@click.option("-r", "--region", default=None, help="Region (us1/eu1/...).")
def cluster_connect_cmd(customer, environment, region):
    """Connect to a customer cluster via Teleport."""
    from gitops_mcp.tools.cluster import cluster_connect

    _print(cluster_connect(customer, environment, region), "Cluster Connection")


@cluster.command("query")
@click.argument("command")
def cluster_query_cmd(command):
    """Run a read-only kubectl/tsh/aws command."""
    from gitops_mcp.tools.cluster import cluster_query

    result = cluster_query(command)
    if _json_output:
        click.echo(_json.dumps(result, indent=2, default=str))
    else:
        if "error" in result:
            console.print(f"[red]Error:[/red] {result['error']}")
            sys.exit(1)
        console.print(result.get("output", ""))


@cluster.command("logs")
@click.option("-p", "--pod", required=True, help="Pod name.")
@click.option("-n", "--namespace", default="ping-cloud", help="Namespace.")
@click.option("-s", "--since", default="1h", help="Time window (e.g. 1h, 30m).")
@click.option("--search", default=None, help="Filter log lines by pattern.")
@click.option("--container", default=None, help="Container name.")
def cluster_logs_cmd(pod, namespace, since, search, container):
    """Get pod logs."""
    from gitops_mcp.tools.cluster import cluster_logs

    result = cluster_logs(pod, namespace, since, search, container)
    if _json_output:
        click.echo(_json.dumps(result, indent=2, default=str))
    else:
        if "error" in result:
            console.print(f"[red]Error:[/red] {result['error']}")
            sys.exit(1)
        console.print(result.get("logs", result.get("output", "")))


# ---------------------------------------------------------------------------
# Customer
# ---------------------------------------------------------------------------


@ops.group()
def customer():
    """Customer information and status."""


@customer.command("info")
@click.argument("name")
def customer_info_cmd(name):
    """Get customer details."""
    from gitops_mcp.tools.customer import customer_info

    _print(customer_info(name), f"Customer: {name}")


@customer.command("list")
@click.option("-r", "--region", default=None, help="Filter by region.")
def customer_list_cmd(region):
    """List all P1AS customers."""
    from gitops_mcp.tools.customer import customer_list

    _print(customer_list(region), "Customers")


@customer.command("envs")
@click.argument("name")
def customer_envs_cmd(name):
    """List environments for a customer."""
    from gitops_mcp.tools.customer import customer_envs

    _print(customer_envs(name), f"Environments: {name}")


@customer.command("gotchas")
@click.argument("name")
@click.option("-r", "--region", default=None, help="Region filter.")
def customer_gotchas_cmd(name, region):
    """Get known upgrade gotchas for a customer."""
    from gitops_mcp.tools.customer import customer_gotchas

    _print(customer_gotchas(name, region), f"Gotchas: {name}")


@customer.command("status")
@click.option("-c", "--customer", "name", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment.")
def customer_status_cmd(name, environment):
    """Get aggregated environment status."""
    from gitops_mcp.tools.customer import customer_status

    _print(customer_status(name, environment), f"Status: {name}/{environment}")


# ---------------------------------------------------------------------------
# SSM
# ---------------------------------------------------------------------------


@ops.group()
def ssm():
    """AWS SSM Parameter Store operations."""


@ssm.command("get")
@click.argument("name")
@click.option("--profile", default=None, help="AWS profile.")
def ssm_get_cmd(name, profile):
    """Get an SSM parameter by name."""
    from gitops_mcp.tools.ssm import ssm_get_parameter

    _print(ssm_get_parameter(name, profile), f"SSM: {name}")


@ssm.command("path")
@click.argument("path")
@click.option("--profile", default=None, help="AWS profile.")
def ssm_path_cmd(path, profile):
    """Get all SSM parameters under a path."""
    from gitops_mcp.tools.ssm import ssm_get_by_path

    _print(ssm_get_by_path(path, profile), f"SSM: {path}")


@ssm.command("eks")
@click.option("-e", "--environment", multiple=True, default=None, help="Environment(s).")
@click.option("--profile", default=None, help="AWS profile.")
def ssm_eks_cmd(environment, profile):
    """Get EKS/FluxCD SSM parameters from customer-hub."""
    from gitops_mcp.tools.ssm import ssm_eks_parameters

    envs = list(environment) if environment else None
    _print(ssm_eks_parameters(envs, profile), "EKS Parameters")


# ---------------------------------------------------------------------------
# Repo
# ---------------------------------------------------------------------------


@ops.group()
def repo():
    """Git repository operations."""


@repo.command("clone")
@click.argument("customer")
def repo_clone_cmd(customer):
    """Clone customer repos (CSR + profile-repo)."""
    from gitops_mcp.tools.repo import repo_clone

    _print(repo_clone(customer), f"Clone: {customer}")


@repo.command("diff")
@click.argument("repo_path")
@click.argument("base_ref")
@click.argument("head_ref")
def repo_diff_cmd(repo_path, base_ref, head_ref):
    """Show diff between two git refs."""
    from gitops_mcp.tools.repo import repo_diff

    result = repo_diff(repo_path, base_ref, head_ref)
    if _json_output:
        click.echo(_json.dumps(result, indent=2, default=str))
    else:
        console.print(result.get("diff", ""))


@repo.command("search")
@click.argument("pattern")
@click.option("--repos", multiple=True, default=None, help="Specific repo paths.")
def repo_search_cmd(pattern, repos):
    """Search across customer repos using git grep."""
    from gitops_mcp.tools.repo import repo_search

    paths = list(repos) if repos else None
    _print(repo_search(pattern, paths), f"Search: {pattern}")


@repo.command("changelog")
@click.argument("repo_path")
@click.argument("from_ref")
@click.argument("to_ref")
def repo_changelog_cmd(repo_path, from_ref, to_ref):
    """Generate changelog between two git refs."""
    from gitops_mcp.tools.repo import repo_changelog

    _print(repo_changelog(repo_path, from_ref, to_ref), "Changelog")


# ---------------------------------------------------------------------------
# Artifact
# ---------------------------------------------------------------------------


@ops.group()
def artifact():
    """S3 artifact operations."""


@artifact.command("list")
@click.option("-p", "--product", default=None, help="Product filter.")
@click.option("-n", "--name", default=None, help="Artifact name filter.")
@click.option("--profile", default=None, help="AWS profile.")
def artifact_list_cmd(product, name, profile):
    """List available artifacts in S3."""
    from gitops_mcp.tools.artifact import artifact_list

    _print(artifact_list(product, name, profile), "Artifacts")


@artifact.command("download")
@click.option("-p", "--product", required=True, help="Product name.")
@click.option("-n", "--name", required=True, help="Artifact name.")
@click.option("-v", "--version", required=True, help="Version.")
@click.option("-f", "--filename", required=True, help="Filename to download.")
@click.option("--profile", default=None, help="AWS profile.")
def artifact_download_cmd(product, name, version, filename, profile):
    """Download an artifact from S3."""
    from gitops_mcp.tools.artifact import artifact_download

    _print(artifact_download(product, name, version, filename, profile), "Download")


# ---------------------------------------------------------------------------
# Secret
# ---------------------------------------------------------------------------


@ops.group()
def secret():
    """Sealed secret operations."""


@secret.command("list")
@click.option("-c", "--customer", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment.")
def secret_list_cmd(customer, environment):
    """List sealed secrets for an environment."""
    from gitops_mcp.tools.secret import secret_list

    _print(secret_list(customer, environment), f"Secrets: {customer}/{environment}")


@secret.command("reconcile")
@click.option("-c", "--customer", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment.")
def secret_reconcile_cmd(customer, environment):
    """Compare sealed secrets between git and cluster."""
    from gitops_mcp.tools.secret import secret_reconcile

    _print(secret_reconcile(customer, environment), f"Secret Reconcile: {customer}/{environment}")


# ---------------------------------------------------------------------------
# Patch
# ---------------------------------------------------------------------------


@ops.group()
def patch():
    """Patch operations (kustomization + custom)."""


@patch.command("list")
@click.option("-c", "--customer", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment.")
def patch_list_cmd(customer, environment):
    """List patches applied in an environment."""
    from gitops_mcp.tools.patch import patch_list

    _print(patch_list(customer, environment), f"Patches: {customer}/{environment}")


# ---------------------------------------------------------------------------
# Drift
# ---------------------------------------------------------------------------


@ops.group()
def drift():
    """Drift detection and reconciliation."""


@drift.command("detect")
@click.option("-c", "--customer", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment.")
def drift_detect_cmd(customer, environment):
    """Detect configuration drift."""
    from gitops_mcp.tools.drift import drift_detect

    _print(drift_detect(customer, environment), f"Drift: {customer}/{environment}")


@drift.command("reconcile")
@click.option("-c", "--customer", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment.")
def drift_reconcile_cmd(customer, environment):
    """Reconcile drift (shows plan, requires confirmation)."""
    from gitops_mcp.tools.drift import drift_reconcile

    result = drift_reconcile(customer, environment)
    _print(result, f"Reconcile Plan: {customer}/{environment}")

    if result.get("status") == "awaiting_approval":
        if click.confirm("\nApply these changes?"):
            from gitops_mcp.tools.drift import drift_reconcile_confirm

            confirm_result = drift_reconcile_confirm(result["execution_id"])
            _print(confirm_result, "Reconciliation Result")


# ---------------------------------------------------------------------------
# Upgrade
# ---------------------------------------------------------------------------


@ops.group()
def upgrade():
    """Upgrade analysis and execution."""


@upgrade.command("analyze")
@click.option("-c", "--customer", required=True, help="Customer name.")
@click.option("-e", "--environment", required=True, help="Environment.")
@click.option("--csr-mr", type=int, default=None, help="CSR merge request ID.")
@click.option("--pr-mr", type=int, default=None, help="Profile-repo merge request ID.")
@click.option("--model", default=None, help="LLM model to use.")
def upgrade_analyze_cmd(customer, environment, csr_mr, pr_mr, model):
    """Run upgrade compatibility analysis."""
    from gitops_mcp.tools.upgrade import upgrade_analyze

    _print(upgrade_analyze(customer, environment, csr_mr, pr_mr, model), "Upgrade Analysis")


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


@ops.group()
def auth():
    """Authentication (Teleport, AWS)."""


@auth.command("status")
def auth_status_cmd():
    """Show authentication status."""
    from gitops_mcp.tools.auth import auth_status

    _print(auth_status(), "Auth Status")


@auth.command("login")
@click.option("-p", "--provider", multiple=True, default=None, help="Providers to login to.")
def auth_login_cmd(provider):
    """Login to services."""
    from gitops_mcp.tools.auth import auth_login

    providers = list(provider) if provider else None
    _print(auth_login(providers), "Auth Login")
