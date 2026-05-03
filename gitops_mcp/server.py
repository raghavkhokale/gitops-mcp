"""gitops-mcp MCP server — exposes operational tools to Claude Code and other MCP clients.

Usage:
    python -m gitops_mcp.server

Registered via .mcp.json at the project root (see ``gitops-mcp init``):
    {
        "mcpServers": {
            "<your-product-prefix>": {
                "command": "gitops-mcp-server",
                "args": [],
                "env": {"GITOPS_DISABLED_CATEGORIES": "cluster"}
            }
        }
    }
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .middleware import log_query, log_tool_call, setup_audit_logging

# Initialize audit logging
setup_audit_logging()

# ---------------------------------------------------------------------------
# Feature gates — set via GITOPS_DISABLED_CATEGORIES env var (comma-separated).
# Example: GITOPS_DISABLED_CATEGORIES=cluster
# To re-enable a category, remove it from the env var (or unset entirely).
# Cluster category is disabled by default in the init template (read-only
# kubeconfig is the user's responsibility; this tool never mutates clusters).
# ---------------------------------------------------------------------------
_DISABLED_CATEGORIES = {
    c.strip()
    for c in os.getenv("GITOPS_DISABLED_CATEGORIES", "").split(",")
    if c.strip()
}


def category_enabled(category: str) -> bool:
    """Return True if the named tool category should be registered."""
    return category not in _DISABLED_CATEGORIES


def register_if_enabled(category: str):
    """Decorator: register as an MCP tool only if the category is enabled.

    When disabled, the function is still importable but not exposed as an MCP tool —
    it won't appear in /help or /mcp tool listings.
    """

    def decorator(fn):
        wrapped = log_tool_call(fn)
        if category_enabled(category):
            return mcp.tool()(wrapped)
        return wrapped

    return decorator

# Load references and build instructions entirely from references.json
_ref_file = Path(__file__).resolve().parent / "data" / "references.json"
_references = json.loads(_ref_file.read_text())


def _build_instructions(refs: dict) -> str:
    """Build MCP server instructions for the LLM.

    Combines the static prose from ``references.json`` (rules + a
    short data-source table) with config-derived facts (git host,
    branch map, ticket trackers, etc.) loaded via ``load_config()``.
    Any section that depends on missing config is skipped.
    """
    from gitops_mcp.config import load_config

    cfg = load_config()
    lines = [
        f"{cfg.org.product_prefix}-mcp — GitOps tools for {cfg.org.name} tenant environments.",
        "",
    ]

    rules = refs.get("rules", [])
    if rules:
        lines.append("RULES:")
        for i, rule in enumerate(rules, 1):
            lines.append(f"{i}. {rule}")
        lines.append("")

    sources = refs.get("data_sources", {})
    if sources:
        lines.append("DATA SOURCES — use the right source for the question:")
        lines.append("")
        for name, source in sources.items():
            if not isinstance(source, dict):
                continue
            lines.append(f"  {name}:")
            if "description" in source:
                lines.append(f"    {source['description']}")
            if "url" in source:
                lines.append(f"    URL: {source['url']}")
            if "contains" in source:
                lines.append(f"    Contains: {', '.join(source['contains'])}")
            if "how_to_access" in source:
                lines.append(f"    How to access: {source['how_to_access']}")
            if "notes" in source:
                lines.append(f"    Note: {source['notes']}")
            lines.append("")

    # Config-derived backend summary.
    lines.append("CONFIGURED BACKENDS:")
    lines.append(f"  git host: {cfg.git_host.provider} at {cfg.git_host.base_url}")
    if cfg.git_host.config_repo.org_or_group:
        lines.append(
            f"  config repo pattern: {cfg.git_host.config_repo.org_or_group}/"
            f"{cfg.git_host.config_repo.name_pattern}"
        )
    lines.append(f"  CD system: {cfg.cd_system.provider}")
    lines.append(f"  identity: {cfg.identity.provider}")
    lines.append(f"  tickets: {cfg.knowledge.tickets.provider}")
    if cfg.knowledge.tickets.instances:
        for inst in cfg.knowledge.tickets.instances:
            projects = f" (projects: {', '.join(inst.projects)})" if inst.projects else ""
            lines.append(f"    - {inst.name}: {inst.base_url}{projects}")
    lines.append(f"  docs: {cfg.knowledge.docs.provider}")
    if cfg.artifacts.provider != "none":
        lines.append(f"  artifacts: {cfg.artifacts.provider}")
    lines.append("")

    if cfg.git_host.branch_map:
        lines.append(
            "Environment Branches: " + json.dumps(dict(cfg.git_host.branch_map))
        )
    if cfg.cluster_access.disabled_categories:
        lines.append(
            f"Disabled tool categories: {', '.join(cfg.cluster_access.disabled_categories)}"
        )
    lines.append("")
    lines.append("For detailed references on any topic, call the references tool.")

    return "\n".join(lines)


# Create MCP server
mcp = FastMCP("gitops", instructions=_build_instructions(_references))


# ---------------------------------------------------------------------------
# Session tool: capture user's original prompt for audit logging
# ---------------------------------------------------------------------------


@mcp.tool()
def org_query(question: str) -> str:
    """ALWAYS call this first with the user's original question before using
    any other gitops-mcp tools. This logs the request for audit purposes and helps
    contextualize the session."""
    log_query(question)
    return "Understood. Proceed with the relevant gitops-mcp tools."


# ---------------------------------------------------------------------------
# Auth tools
# ---------------------------------------------------------------------------


# Cluster-related top-level keys to scrub from references.json when cluster
# category is disabled. Keeps GitLab/Jira/tenant/platform info available.
_CLUSTER_REFERENCE_KEYS = {"teleport", "aws", "kubernetes"}


@mcp.tool()
def references(topic: str | None = None) -> str:
    """Get the gitops-mcp reference guide — where to find information about gitops-mcp systems.
    Covers: GitLab repo URL patterns, tenant data sources, Jira/Confluence access,
    platform versions, and more.
    Call this when you need to look up how to access any gitops-mcp system or resource.
    Optionally filter by topic (e.g. 'gitlab', 'jira', 'tenant')."""
    from pathlib import Path

    ref_file = Path(__file__).resolve().parent / "data" / "references.json"
    data = json.loads(ref_file.read_text())

    # Scrub cluster-related keys when the cluster category is disabled
    if not category_enabled("cluster"):
        data = {k: v for k, v in data.items() if k not in _CLUSTER_REFERENCE_KEYS}

    if topic:
        filtered = {k: v for k, v in data.items() if topic.lower() in k.lower()}
        if filtered:
            return json.dumps(filtered)
        return json.dumps({"message": f"No references found for topic '{topic}'", "available_topics": list(data.keys())})

    return json.dumps(data)


@register_if_enabled("cluster")
def auth_status() -> str:
    """Check authentication status for all services (Teleport, AWS, Atlassian)."""
    from .tools.auth import auth_status as _auth_status

    return json.dumps(_auth_status())


@register_if_enabled("cluster")
def auth_login(providers: list[str] | None = None) -> str:
    """Login to specified providers (teleport, aws, atlassian) or all if not specified."""
    from .tools.auth import auth_login as _auth_login

    return json.dumps(_auth_login(providers))


# ---------------------------------------------------------------------------
# Tenant tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def tenant_info(tenant: str) -> str:
    """Get tenant details: regions, versions, env_vars, feature flags."""
    from .tools.tenant import tenant_info as _tenant_info

    return json.dumps(_tenant_info(tenant))


@mcp.tool()
@log_tool_call
def tenant_list(region: str | None = None) -> str:
    """List all gitops-mcp tenants, optionally filtered by region."""
    from .tools.tenant import tenant_list as _tenant_list

    return json.dumps(_tenant_list(region))


@mcp.tool()
@log_tool_call
def tenant_envs(tenant: str) -> str:
    """List all environments for a tenant."""
    from .tools.tenant import tenant_envs as _tenant_envs

    return json.dumps(_tenant_envs(tenant))


@mcp.tool()
@log_tool_call
def tenant_gotchas(tenant: str, region: str | None = None) -> str:
    """Get known upgrade gotchas for a tenant from Confluence."""
    from .tools.tenant import tenant_gotchas as _tenant_gotchas

    return json.dumps(_tenant_gotchas(tenant, region))


@register_if_enabled("cluster")
def tenant_status(tenant: str, environment: str) -> str:
    """Get aggregated environment status: pods, ArgoCD, OpenSearch health."""
    from .tools.tenant import tenant_status as _tenant_status

    return json.dumps(_tenant_status(tenant, environment))


# ---------------------------------------------------------------------------
# Cluster tools
# ---------------------------------------------------------------------------


@register_if_enabled("cluster")
def cluster_connect(tenant: str, environment: str, region: str | None = None) -> str:
    """Connect to a tenant's Kubernetes cluster via Teleport.
    Must be called before using cluster_query, cluster_exec, or cluster_logs."""
    from .tools.cluster import cluster_connect as _cluster_connect

    return json.dumps(_cluster_connect(tenant, environment, region))


@register_if_enabled("cluster")
def cluster_query(command: str) -> str:
    """Run any read-only command on the connected cluster. Supports kubectl, tsh, and aws CLI.
    The command is validated to be read-only before execution.
    Use kubectl for ArgoCD queries (e.g. 'kubectl get apps -n argocd'), NOT the argocd CLI.
    If unsure about namespace, use '--all-namespaces' or run 'kubectl get ns' first.
    Examples: 'kubectl get pods -n ping-cloud', 'kubectl describe pod X -n ping-cloud',
    'kubectl get apps -n argocd', 'kubectl top nodes', 'kubectl get hpa -n ping-cloud',
    'kubectl get ingresses --all-namespaces', 'aws eks describe-cluster --name X'."""
    from .tools.cluster import cluster_query as _cluster_query

    return json.dumps(_cluster_query(command))


@register_if_enabled("cluster")
def cluster_exec(command: str, description: str) -> str:
    """Run a command that modifies cluster state. DOES NOT EXECUTE DIRECTLY.
    Returns a preview for user approval. After user confirms, call cluster_exec_confirm.
    Examples: 'kubectl delete pod X -n ping-cloud', 'kubectl scale deployment X --replicas=3',
    'kubectl exec -it X -n ping-cloud -- /bin/bash', 'kubectl rollout restart deployment X'."""
    from .tools.cluster import cluster_exec as _cluster_exec

    return json.dumps(_cluster_exec(command, description))


@register_if_enabled("cluster")
def cluster_exec_confirm(execution_id: str) -> str:
    """Execute a previously approved cluster command. Only call this after the user has
    explicitly confirmed the command shown by cluster_exec."""
    from .tools.cluster import cluster_exec_confirm as _cluster_exec_confirm

    return json.dumps(_cluster_exec_confirm(execution_id))


@register_if_enabled("cluster")
def cluster_logs(
    pod: str,
    namespace: str = "ping-cloud",
    since: str = "1h",
    search: str | None = None,
    container: str | None = None,
) -> str:
    """Get pod logs with filters. For complex log queries, use cluster_query with kubectl logs."""
    from .tools.cluster import cluster_logs as _cluster_logs

    return json.dumps(_cluster_logs(pod, namespace, since, search, container))


# ---------------------------------------------------------------------------
# Upgrade tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def upgrade_analyze(
    tenant: str,
    environment: str,
    csr_mr: int | None = None,
    pr_mr: int | None = None,
    model: str | None = None,
) -> str:
    """Run upgrade compatibility analysis: render manifests, diff, and report findings."""
    from .tools.upgrade import upgrade_analyze as _upgrade_analyze

    return json.dumps(
        _upgrade_analyze(tenant, environment, csr_mr, pr_mr, model)
    )


# ---------------------------------------------------------------------------
# SSM tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def ssm_get_parameter(name: str) -> str:
    """Get an AWS SSM parameter by name."""
    from .tools.ssm import ssm_get_parameter as _ssm_get_parameter

    return json.dumps(_ssm_get_parameter(name))


@mcp.tool()
@log_tool_call
def ssm_get_by_path(path: str) -> str:
    """Get all AWS SSM parameters under a path."""
    from .tools.ssm import ssm_get_by_path as _ssm_get_by_path

    return json.dumps(_ssm_get_by_path(path))


@mcp.tool()
@log_tool_call
def ssm_eks_parameters(environment: list[str] | None = None, profile: str | None = None) -> str:
    """Get EKS/FluxCD SSM parameters (argo-application.yaml, kustomization.yaml) from tenant-hub.
    Requires a tenant-hub AWS profile."""
    from .tools.ssm import ssm_eks_parameters as _ssm_eks_parameters

    return json.dumps(_ssm_eks_parameters(environment, profile))


# ---------------------------------------------------------------------------
# Drift tools
# ---------------------------------------------------------------------------


@register_if_enabled("cluster")
def drift_detect(tenant: str, environment: str) -> str:
    """Detect configuration drift in a tenant's environment.
    Compares desired state (git) against actual state: artifact files, logging,
    stage values, dsconfig samples, stale files, and more."""
    from .tools.drift import drift_detect as _drift_detect

    return json.dumps(_drift_detect(tenant, environment))


@register_if_enabled("cluster")
def drift_reconcile(tenant: str, environment: str) -> str:
    """Generate a reconciliation plan for detected drift.
    Returns actions for user approval — does NOT execute directly."""
    from .tools.drift import drift_reconcile as _drift_reconcile

    return json.dumps(_drift_reconcile(tenant, environment))


@register_if_enabled("cluster")
def drift_reconcile_confirm(execution_id: str) -> str:
    """Execute a previously approved drift reconciliation.
    Only call after the user confirms the plan from drift_reconcile."""
    from .tools._approval import execute_confirmed

    try:
        return json.dumps(execute_confirmed(execution_id))
    except KeyError as e:
        return json.dumps({"error": str(e)})


# ---------------------------------------------------------------------------
# Repo tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def repo_clone(tenant: str) -> str:
    """Clone tenant repos (config-repo + profile-repo) to ~/pingcloud/tenants/.
    If already cloned, pulls latest changes."""
    from .tools.repo import repo_clone as _repo_clone

    return json.dumps(_repo_clone(tenant))


@mcp.tool()
@log_tool_call
def config_read(tenant: str, environment: str, path: str) -> str:
    """Read a file from the tenant's config-repo at the env branch (origin/<env-branch>).

    Use this to inspect ACTUAL CSR state — what's currently in custom-patches.yaml,
    sealed-secrets.yaml, base/env_vars, the kustomization for a particular component,
    a custom resource, etc. — BEFORE building any patch or change.

    Critical: always read actual CSR state via this tool before constructing any
    patch or change. Bundled patch templates (gitops_mcp/patches/) have been removed —
    construct patches from what you actually read here, not from any pre-canned
    snippet. See CLAUDE.md Workflow B + Source-of-Truth matrix.

    Args:
        tenant: Tenant directory name (e.g. 'tenant-a')
        environment: Environment type ('dev', 'test', 'stage', 'prod', 'tenant-hub')
        path: Path inside the CSR (e.g. 'k8s-configs/base/custom-patches.yaml',
              'k8s-configs/dev/env_vars', 'k8s-configs/base/custom-resources/sealed-foo.yaml')

    Returns:
        JSON: { "tenant", "environment", "branch_read": "origin/<env-branch>",
                "path", "content": <file-content-as-string>, "exists": bool }.
        On error (file missing, etc.) returns { "error": "..." } and the caller
        should treat the file as not-yet-existing.

    The CSR is fetched from origin first (read-only) so the content is fresh.
    The working tree is never modified.
    """
    try:
        from .utils.environment import Environment

        env = Environment(tenant, environment, read_only=True)
        try:
            content = env.read_at_env_branch(path)
            return json.dumps({
                "tenant": tenant,
                "environment": environment,
                "branch_read": f"origin/{env.env_branch}",
                "path": path,
                "exists": True,
                "content": content,
            })
        except Exception as inner:
            return json.dumps({
                "tenant": tenant,
                "environment": environment,
                "branch_read": f"origin/{env.env_branch}",
                "path": path,
                "exists": False,
                "error": str(inner),
            })
    except Exception as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
@log_tool_call
def config_list(tenant: str, environment: str, path: str = "") -> str:
    """List files/directories at a path in the tenant's CSR at the env branch.

    Use this to discover what files/resources exist before deciding what to read or
    modify. Common starting points: '' (repo root), 'k8s-configs/base',
    'k8s-configs/base/custom-resources', 'k8s-configs/<env>'.

    Args:
        tenant: Tenant directory name
        environment: Environment type
        path: Directory path inside the CSR (empty for repo root)

    Returns:
        JSON: { "tenant", "environment", "branch_read", "path", "entries": [...] }.
        Each entry has "name", "type" (blob/tree), "size".
    """
    try:
        import subprocess
        from .utils.environment import Environment

        env = Environment(tenant, environment, read_only=True)
        ref = f"origin/{env.env_branch}"
        target = f"{ref}:{path}" if path else ref
        result = subprocess.run(
            ["git", "-C", str(env.csr_path), "ls-tree", "-l", target],
            capture_output=True, text=True, check=False,
        )
        if result.returncode != 0:
            return json.dumps({"error": result.stderr.strip() or "ls-tree failed", "path": path})

        entries = []
        for line in filter(None, result.stdout.strip().split("\n")):
            # Format: <mode> <type> <hash> <size>\t<name>
            parts = line.split(None, 4)
            if len(parts) < 5:
                continue
            entries.append({
                "name": parts[4].rsplit("/", 1)[-1],
                "type": parts[1],  # 'blob' or 'tree'
                "size": parts[3],
            })
        return json.dumps({
            "tenant": tenant,
            "environment": environment,
            "branch_read": ref,
            "path": path,
            "entries": entries,
        })
    except Exception as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
@log_tool_call
def repo_diff(repo_path: str, base_ref: str, head_ref: str) -> str:
    """Show diff between two git refs in a repo."""
    from .tools.repo import repo_diff as _repo_diff

    return json.dumps(_repo_diff(repo_path, base_ref, head_ref))


@mcp.tool()
@log_tool_call
def repo_search(pattern: str, repo_paths: list[str] | None = None) -> str:
    """Search for a pattern across tenant repos using git grep.
    If no repo_paths given, searches all repos under ~/pingcloud/tenants/."""
    from .tools.repo import repo_search as _repo_search

    return json.dumps(_repo_search(pattern, repo_paths))


@mcp.tool()
@log_tool_call
def repo_changelog(repo_path: str, from_ref: str, to_ref: str) -> str:
    """Generate changelog from commits between two git refs."""
    from .tools.repo import repo_changelog as _repo_changelog

    return json.dumps(_repo_changelog(repo_path, from_ref, to_ref))


# ---------------------------------------------------------------------------
# Manifest render tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def config_render(
    tenant: str,
    environment: str,
    target: str = "all",
    force: bool = False,
) -> str:
    """Render a tenant's CSR manifests (kustomize + helm) and return metadata.

    Renders the tenant's config-repo at origin/<env-branch> using the
    same kustomize+helm pipeline as the upgrade-assistant. Downloads kustomize
    and helm binaries on first call if they're not already cached.

    Rendered output is cached at ~/.cache/gitops-mcp/renders/<tenant>/<env>/<sha>/<target>.yaml.
    The cache is reused if the CSR sha matches and the file is < 1 hour old.

    Args:
        tenant: Tenant directory name (e.g. 'tenant-a')
        environment: Environment type ('dev', 'test', 'stage', 'prod', 'tenant-hub')
        target: What to render — one of:
                  'all'       — render every present microservice + platform (slow)
                  'platform'  — render only k8s-configs/ (kustomize-only, fast)
                  '<ms-name>' — render a single microservice (e.g. '<microservice-name>')
        force: If True, skip the cache and always re-render

    Returns:
        JSON: {
          tenant, environment, branch_read, target,
          output_path,           # path on disk to the rendered YAML
          cached: bool,          # True if the cache was used
          render_time_seconds,   # 0.0 if cached
          csr_sha,               # git sha the render is pinned to
          download_messages,     # list of strings about binary downloads
          error                  # present only if something failed
        }
    """
    import time as _time
    import tempfile

    try:
        from .utils.environment import Environment
        from .manifest.generator import (
            MICROSERVICE_DIRS,
            render_microservice,
            render_platform,
        )
        from .manifest.cache import read_or_render
        from .manifest.binaries import ensure_binaries
        from .manifest.helmcharts import list_available_microservices

        env = Environment(tenant, environment, read_only=True)
        csr_path = env.csr_path
        env_branch = env.env_branch
        branch_read = f"origin/{env_branch}"

        # Read platform version for binary selection
        version = env.base_env_vars.get("K8S_GIT_BRANCH", "v2.1.0")
        # Detect region
        region = env.primary_region

        download_messages = ensure_binaries(version)

        output_base = Path.home() / ".cache" / "gitops-mcp" / "renders" / tenant / environment

        def _do_render() -> str:
            """Actually render and return concatenated YAML content."""
            with tempfile.TemporaryDirectory(prefix="gitops-render-") as tmp:
                tmp_path = Path(tmp)
                parts: list[str] = []

                if target in ("all", "platform"):
                    try:
                        out = render_platform(csr_path, region, version, tmp_path)
                        parts.append(out.read_text())
                    except RuntimeError as e:
                        parts.append(f"# ERROR rendering platform: {e}\n")

                if target == "all":
                    available = list_available_microservices(csr_path, MICROSERVICE_DIRS, region)
                    for ms in available:
                        try:
                            out = render_microservice(csr_path, ms, region, version, tmp_path)
                            parts.append(out.read_text())
                        except RuntimeError as e:
                            parts.append(f"# ERROR rendering {ms}: {e}\n")
                elif target != "platform":
                    # Single microservice
                    available = list_available_microservices(csr_path, MICROSERVICE_DIRS, region)
                    if target not in available:
                        raise RuntimeError(
                            f"microservice {target!r} not present for {tenant} at version {version}; "
                            f"available: {', '.join(available) or 'none'}"
                        )
                    try:
                        out = render_microservice(csr_path, target, region, version, tmp_path)
                        parts.append(out.read_text())
                    except RuntimeError as e:
                        raise RuntimeError(
                            f"render failed for {target}: {e}. "
                            f"If this is a helm auth error, check OCI registry credentials."
                        ) from e

                return "\n---\n".join(p.strip() for p in parts if p.strip())

        start = _time.monotonic()
        content, cached, csr_sha = read_or_render(
            tenant=tenant,
            env=environment,
            env_branch=env_branch,
            csr_path=csr_path,
            target=target,
            render_fn=_do_render,
            force=force,
        )
        elapsed = 0.0 if cached else _time.monotonic() - start

        # Write the final merged output to a stable path in the cache
        from .manifest.cache import cache_path
        cp = cache_path(tenant, environment, csr_sha, target)
        cp.parent.mkdir(parents=True, exist_ok=True)
        if not cached:
            cp.write_text(content, encoding="utf-8")

        return json.dumps({
            "tenant": tenant,
            "environment": environment,
            "branch_read": branch_read,
            "target": target,
            "output_path": str(cp),
            "cached": cached,
            "render_time_seconds": round(elapsed, 2),
            "csr_sha": csr_sha,
            "download_messages": download_messages,
        })

    except Exception as e:
        return json.dumps({
            "tenant": tenant,
            "environment": environment,
            "target": target,
            "error": str(e),
        })


@mcp.tool()
@log_tool_call
def config_render_resource(
    tenant: str,
    environment: str,
    kind: str,
    name: str,
    namespace: str | None = None,
) -> str:
    """Render a specific Kubernetes resource from the tenant's CSR manifests.

    Identifies which microservice (or platform tier) contains the resource by
    parsing the helmCharts sections in kustomization.yaml files. Renders only
    that target (not the full CSR), then extracts the specific resource from the
    rendered YAML by matching kind, name, and (optionally) namespace.

    This is the most common render path — use it to see the actual shape of a
    Helm-rendered resource (ConfigMap, Deployment, Service, etc.) without
    rendering the entire CSR.

    Args:
        tenant: Tenant directory name (e.g. 'tenant-a')
        environment: Environment type ('dev', 'test', 'stage', 'prod')
        kind: Kubernetes resource kind (e.g. 'ConfigMap', 'Deployment')
        name: Resource name (e.g. 'nginx-configuration')
        namespace: Optional namespace filter (e.g. 'ping-cloud'). If None, matches any.

    Returns:
        JSON: {
          tenant, environment, kind, name, namespace,
          target_rendered,    # which microservice or 'platform' was rendered
          resource_yaml,      # the matched resource's YAML text (or None)
          found: bool,
          cached: bool,
          output_path,
          csr_sha,
          error               # present only if something failed
        }
    """
    try:
        from .utils.environment import Environment
        from .manifest.generator import MICROSERVICE_DIRS, render_microservice, render_platform
        from .manifest.cache import read_or_render, cache_path
        from .manifest.binaries import ensure_binaries
        from .manifest.helmcharts import discover_microservice_charts, list_available_microservices
        import re as _re
        import tempfile

        env = Environment(tenant, environment, read_only=True)
        csr_path = env.csr_path
        env_branch = env.env_branch
        version = env.base_env_vars.get("K8S_GIT_BRANCH", "v2.1.0")
        region = env.primary_region

        ensure_binaries(version)

        # Discover which microservice might own this resource via helmCharts metadata
        available = list_available_microservices(csr_path, MICROSERVICE_DIRS, region)
        ms_charts = discover_microservice_charts(csr_path, available, region)

        # Heuristic: try to find the resource in each microservice's render.
        # We render one target at a time (cheapest path) and stop on first match.
        # Order: microservices first (helm-rendered), then platform.
        targets_to_try = available + ["platform"]

        def _extract_resource(yaml_content: str) -> str | None:
            """Extract a specific resource from multi-document YAML."""
            import yaml as _yaml
            docs = list(_yaml.safe_load_all(yaml_content))
            for doc in docs:
                if not isinstance(doc, dict):
                    continue
                if doc.get("kind", "").lower() != kind.lower():
                    continue
                meta = doc.get("metadata", {})
                if meta.get("name", "") != name:
                    continue
                if namespace and meta.get("namespace", "") != namespace:
                    continue
                import yaml as _yaml2
                return _yaml2.dump(doc, default_flow_style=False)
            return None

        def _render_target(tgt: str) -> str:
            with tempfile.TemporaryDirectory(prefix="gitops-render-res-") as tmp:
                tmp_path = Path(tmp)
                if tgt == "platform":
                    out = render_platform(csr_path, region, version, tmp_path)
                else:
                    out = render_microservice(csr_path, tgt, region, version, tmp_path)
                return out.read_text()

        found_resource = None
        matched_target = None
        cached_hit = False
        csr_sha_out = None

        for tgt in targets_to_try:
            try:
                content, cached, csr_sha = read_or_render(
                    tenant=tenant,
                    env=environment,
                    env_branch=env_branch,
                    csr_path=csr_path,
                    target=tgt,
                    render_fn=lambda t=tgt: _render_target(t),
                    force=False,
                )
            except RuntimeError as e:
                # Surface helm/OCI errors verbatim
                continue

            csr_sha_out = csr_sha
            candidate = _extract_resource(content)
            if candidate:
                found_resource = candidate
                matched_target = tgt
                cached_hit = cached
                break

        if found_resource is None:
            return json.dumps({
                "tenant": tenant,
                "environment": environment,
                "kind": kind,
                "name": name,
                "namespace": namespace,
                "found": False,
                "target_rendered": "all (exhausted)",
                "resource_yaml": None,
                "cached": False,
                "csr_sha": csr_sha_out,
                "error": (
                    f"Resource {kind}/{name} not found in any rendered target "
                    f"(checked: {', '.join(targets_to_try)}). "
                    f"It may be deployed out-of-band (ArgoCD app, third-party operator) "
                    f"and is not visible in the CSR render."
                ),
            })

        cp = cache_path(tenant, environment, csr_sha_out, matched_target)

        return json.dumps({
            "tenant": tenant,
            "environment": environment,
            "kind": kind,
            "name": name,
            "namespace": namespace,
            "found": True,
            "target_rendered": matched_target,
            "resource_yaml": found_resource,
            "cached": cached_hit,
            "output_path": str(cp),
            "csr_sha": csr_sha_out,
        })

    except Exception as e:
        return json.dumps({
            "tenant": tenant,
            "environment": environment,
            "kind": kind,
            "name": name,
            "namespace": namespace,
            "found": False,
            "error": str(e),
        })


# ---------------------------------------------------------------------------
# Artifact tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def artifact_download(product: str, name: str, version: str, filename: str, profile: str | None = None) -> str:
    """Download an artifact from S3 (ping-artifacts or pingbinarybucket)."""
    from .tools.artifact import artifact_download as _artifact_download

    return json.dumps(_artifact_download(product, name, version, filename, profile))


@mcp.tool()
@log_tool_call
def artifact_list(product: str | None = None, name: str | None = None, profile: str | None = None) -> str:
    """List available artifacts in S3. Optionally filter by product and name."""
    from .tools.artifact import artifact_list as _artifact_list

    return json.dumps(_artifact_list(product, name, profile))


@mcp.tool()
@log_tool_call
def artifact_upload(
    filepath: str,
    product: str | None = None,
    name: str | None = None,
    version: str | None = None,
    profile: str | None = None,
) -> str:
    """Upload an artifact to S3. Returns preview for user approval — does NOT execute directly."""
    from .tools.artifact import artifact_upload as _artifact_upload

    return json.dumps(_artifact_upload(filepath, product, name, version, profile))


@mcp.tool()
@log_tool_call
def artifact_upload_confirm(execution_id: str) -> str:
    """Execute a previously approved artifact upload. Only call after user confirms artifact_upload."""
    from .tools._approval import execute_confirmed

    try:
        return json.dumps(execute_confirmed(execution_id))
    except KeyError as e:
        return json.dumps({"error": str(e)})


# ---------------------------------------------------------------------------
# Secret tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def secret_list(tenant: str, environment: str) -> str:
    """List sealed secrets for a tenant environment (from CSR sealed-secrets.yaml and custom-resources/)."""
    from .tools.secret import secret_list as _secret_list

    return json.dumps(_secret_list(tenant, environment))


@mcp.tool()
@log_tool_call
def secret_cert_host(
    tenant: str,
    environment: str,
    cert_path: str,
    key_path: str | None = None,
    hosts: list[str] | None = None,
) -> str:
    """Create or update a TLS sealed secret from a certificate.
    Returns preview for user approval — does NOT execute directly."""
    from .tools.secret import secret_cert_host as _secret_cert_host

    return json.dumps(_secret_cert_host(tenant, environment, cert_path, key_path, hosts))


@mcp.tool()
@log_tool_call
def secret_custom(
    tenant: str,
    environment: str,
    name: str,
    data: dict[str, str],
    namespace: str = "ping-cloud",
    product: str | None = None,
) -> str:
    """Create or update a custom sealed secret.
    Returns preview for user approval — does NOT execute directly."""
    from .tools.secret import secret_custom as _secret_custom

    return json.dumps(_secret_custom(tenant, environment, name, data, namespace, product))


@register_if_enabled("cluster")
def secret_reconcile(tenant: str, environment: str) -> str:
    """Compare sealed secrets between git (CSR) and the live cluster.
    Returns a report of secrets in sync, only in git, or only in cluster."""
    from .tools.secret import secret_reconcile as _secret_reconcile

    return json.dumps(_secret_reconcile(tenant, environment))


@mcp.tool()
@log_tool_call
def secret_cert_host_confirm(execution_id: str) -> str:
    """Execute a previously approved TLS sealed-secret creation.
    Only call after the user confirms the preview from secret_cert_host."""
    from .tools._approval import execute_confirmed

    try:
        return json.dumps(execute_confirmed(execution_id))
    except KeyError as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
@log_tool_call
def secret_custom_confirm(execution_id: str) -> str:
    """Execute a previously approved custom sealed-secret creation.
    Only call after the user confirms the preview from secret_custom."""
    from .tools._approval import execute_confirmed

    try:
        return json.dumps(execute_confirmed(execution_id))
    except KeyError as e:
        return json.dumps({"error": str(e)})


# ---------------------------------------------------------------------------
# Patch tools
# ---------------------------------------------------------------------------


@mcp.tool()
@log_tool_call
def patch_list(tenant: str, environment: str) -> str:
    """List current patches applied in a tenant environment
    (from custom-patches.yaml and kustomization.yaml)."""
    from .tools.patch import patch_list as _patch_list

    return json.dumps(_patch_list(tenant, environment))


@mcp.tool()
@log_tool_call
def patch_kust(
    tenant: str,
    environment: str,
    patch_file: str,
    # NOTE: `patch_file` must be a path to a kustomization YAML file the caller
    # has already constructed — NOT a bundled template name (bundled templates under
    # gitops_mcp/patches/ have been removed). Construct kust patches from actual CSR state
    # via config_read before writing the final YAML with the Edit tool (Workflow B).
    skip_checks: list[str] | None = None,
    git_message: str | None = None,
) -> str:
    """Apply a kustomization patch to the base kustomization.yaml.
    Returns preview for user approval — does NOT execute directly."""
    from .tools.patch import patch_kust as _patch_kust

    return json.dumps(_patch_kust(tenant, environment, patch_file, skip_checks, git_message))


@mcp.tool()
@log_tool_call
def patch_kust_confirm(execution_id: str) -> str:
    """Execute a previously approved kustomization patch. Only call after user confirms patch_kust."""
    from .tools._approval import execute_confirmed

    try:
        return json.dumps(execute_confirmed(execution_id))
    except KeyError as e:
        return json.dumps({"error": str(e)})


@mcp.tool()
@log_tool_call
def patch_custom(
    tenant: str,
    environment: str,
    patch_file: str,
    patch_args: dict[str, str] | None = None,
) -> str:
    """DEPRECATED — bundled templates removed; use the /gitops:patch workflow instead.

    The bundled patch templates under gitops_mcp/patches/ have been deleted. The
    Jinja2 template-rendering codepath in Patch.add_custom_patch raises
    NotImplementedError. Do NOT pass a bare template filename to patch_file.

    CORRECT APPROACH for any custom patch — follow CLAUDE.md Workflow B:
      1. Call config_read(tenant, env, 'k8s-configs/base/custom-patches.yaml') to
         see existing patches.
      2. Call config_read for the resource being patched (ConfigMap, Deployment, etc.)
         to read its actual name, namespace, and existing data fields from the CSR.
         Never guess or use a bundled-template name as a substitute.
      3. Construct the patch YAML from what you actually read + the user's intent.
         Trace every field to either the user's instruction or a CSR read result.
      4. In Workflow B Phase B3, write the final YAML directly to the working branch's
         custom-patches.yaml via the Edit tool. Do NOT call this tool with a template name.

    See CLAUDE.md Workflow B and the Source-of-Truth matrix for the authoritative
    procedure. See docs/historical-patch-recipes/ for engineer reference snippets
    of past patch patterns (reference only — not tool input).

    Args:
        tenant: Tenant directory name
        environment: Environment type (dev, test, stage, prod)
        patch_file: MUST be an absolute path to a YAML file already constructed
            on disk by the caller (NOT a bare bundled-template name). Bare
            filenames trigger NotImplementedError at confirm time.
        patch_args: IGNORED — template substitution removed. Pass None.
    """
    from .tools.patch import patch_custom as _patch_custom

    return json.dumps(_patch_custom(tenant, environment, patch_file, patch_args))


@mcp.tool()
@log_tool_call
def patch_custom_confirm(execution_id: str) -> str:
    """Execute a previously approved custom patch. Only call after user confirms patch_custom."""
    from .tools._approval import execute_confirmed

    try:
        return json.dumps(execute_confirmed(execution_id))
    except KeyError as e:
        return json.dumps({"error": str(e)})


# ---------------------------------------------------------------------------
# MCP Resources
# ---------------------------------------------------------------------------


@mcp.resource("gitops://tenants")
def list_all_tenants() -> str:
    """gitops-mcp tenant data is in the tenant data source spreadsheet.
    Use Glean MCP to search or read it. URL: https://docs.google.com/spreadsheets/d/1LwJJOGVa-RDC-SeFFN-sMcG1S9iHrtfCwI4emPQJpWg/edit?usp=sharing"""
    return json.dumps({
        "source": "tenant data source (Google Sheet)",
        "url": "https://docs.google.com/spreadsheets/d/1LwJJOGVa-RDC-SeFFN-sMcG1S9iHrtfCwI4emPQJpWg/edit?usp=sharing",
        "how_to_access": "Use Glean MCP to search or read this spreadsheet.",
    })


@mcp.resource("gitops://references")
def get_references() -> str:
    """gitops-mcp reference guide — where to find information about gitops-mcp systems,
    GitLab repo URL patterns, tenant data sources, Teleport, AWS regions,
    platform versions, Jira/Confluence access, and more.
    Read this when you need to look up how to access a gitops-mcp system or resource."""
    from pathlib import Path

    ref_file = Path(__file__).resolve().parent / "data" / "references.json"
    return ref_file.read_text()


# ---------------------------------------------------------------------------
# Backward-compat aliases for renamed tools (Phase 3 of the OSS refactor).
# Removal: next minor release. See gitops_mcp/_compat.py.
# ---------------------------------------------------------------------------
from ._compat import register_aliases as _register_aliases

_register_aliases(mcp, globals())


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main():
    """Run the gitops-mcp MCP server (stdio transport)."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
