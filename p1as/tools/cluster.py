"""Cluster tools — general-purpose Kubernetes operations via Teleport.

Three tools handle all cluster operations:
- cluster_query: any read-only command (kubectl, tsh, aws)
- cluster_exec: any mutating command (preview + approval required)
- cluster_logs: convenience wrapper for pod log queries

The LLM constructs the appropriate command based on the user's question.
ArgoCD resources are queried via kubectl (e.g. kubectl get apps -n argocd),
not the argocd CLI which requires separate auth.
"""

from __future__ import annotations

import shlex

from . import _approval

# Module-level session state — persists across tool calls within a session
_active_session: dict | None = None

# Read-only verbs per binary
_READ_ONLY_VERBS = {
    "kubectl": {
        "get", "describe", "logs", "top", "auth", "api-resources", "api-versions",
        "explain", "diff", "events", "version", "cluster-info", "config",
    },
    "tsh": {"kube", "status", "ls"},
    "aws": {"describe", "list", "get", "s3", "sts", "eks"},
}

# Explicitly blocked — never run these even through cluster_exec without review
_BLOCKED_PATTERNS = [
    "delete namespace",
    "delete ns",
    "--all",
    "--force --grace-period=0",
    "drain --force",
]


def _get_binary_and_verb(command: str) -> tuple[str, str]:
    """Extract the binary name and first verb from a command."""
    parts = shlex.split(command.strip())
    if not parts:
        return "", ""
    binary = parts[0]
    verb = parts[1] if len(parts) > 1 else ""
    return binary, verb


def _is_read_only(command: str) -> bool:
    """Check if a command is read-only based on its binary and verb."""
    binary, verb = _get_binary_and_verb(command)

    if binary not in _READ_ONLY_VERBS:
        return False

    # For AWS, check the subcommand (e.g., "aws eks describe-cluster" → "eks")
    if binary == "aws":
        return verb in _READ_ONLY_VERBS["aws"]

    return verb in _READ_ONLY_VERBS[binary]


def _has_blocked_pattern(command: str) -> str | None:
    """Check if a command contains a blocked pattern. Returns the pattern if found."""
    cmd_lower = command.lower()
    for pattern in _BLOCKED_PATTERNS:
        if pattern in cmd_lower:
            return pattern
    return None


def cluster_connect(customer: str, environment: str, region: str | None = None) -> dict:
    """Connect to a customer's Kubernetes cluster via Teleport.

    Authenticates via Teleport, sets up kubeconfig, and returns connection status.
    Must be called before using cluster_query, cluster_exec, or cluster_logs.

    Requires an active Teleport session. If not logged in, the user must run
    'tsh login' in their terminal first.
    """
    global _active_session

    try:
        from ..utils.common import run_cmd

        # Check for active Teleport session, login if needed
        status_output, status_code = run_cmd(
            "tsh status", include_code=True, abort_on_error=False
        )
        if status_code != 0 or "logged in as" not in status_output.lower():
            run_cmd(
                "tsh login --proxy=teleport.auth.forgeblocks.com:443 teleport.auth.forgeblocks.com --auth=PingOne",
                abort_on_error=False,
            )
            # Verify login succeeded
            status_output, status_code = run_cmd(
                "tsh status", include_code=True, abort_on_error=False
            )
            if status_code != 0 or "logged in as" not in status_output.lower():
                return {
                    "status": "error",
                    "message": "Teleport login failed. Try running 'tsh login' manually in your terminal.",
                }

        # List available clusters and filter by customer + environment
        cluster_output = run_cmd("tsh kube ls --format json", abort_on_error=False)
        import json as _json
        all_clusters = _json.loads(cluster_output)

        # Flatten labels into main dict and extract cluster names
        clusters = []
        for item in all_clusters:
            name = item.get("kube_cluster_name", "")
            labels = item.get("labels", {})
            merged = {**item, **labels}

            # Filter: cluster name starts with customer, contains environment
            if customer.lower() in name.lower() and f"-{environment}-" in name:
                if region and not name.endswith(region):
                    continue
                clusters.append({"name": name, **{k: v for k, v in merged.items() if k != "labels"}})

        if not clusters:
            # Try looser match — just customer name
            for item in all_clusters:
                name = item.get("kube_cluster_name", "")
                if customer.lower() in name.lower():
                    labels = item.get("labels", {})
                    clusters.append({"name": name, **{k: v for k, v in {**item, **labels}.items() if k != "labels"}})

            if not clusters:
                # Return some available cluster names to help the user
                all_names = sorted([c.get("kube_cluster_name", "") for c in all_clusters])
                return {
                    "status": "error",
                    "message": f"No clusters found matching '{customer}' / '{environment}'.",
                    "available_clusters": all_names[:30],
                }

            if len(clusters) > 1:
                return {
                    "status": "multiple_clusters",
                    "message": f"Found {len(clusters)} clusters matching '{customer}'. Specify environment or region to narrow down.",
                    "clusters": [c["name"] for c in clusters],
                }

        if len(clusters) > 1:
            return {
                "status": "multiple_clusters",
                "message": f"Found {len(clusters)} matching clusters. Specify a region to narrow down.",
                "clusters": [c["name"] for c in clusters],
            }

        # Single match — connect
        cluster = clusters[0]
        cluster_name = cluster["name"]

        run_cmd(f"tsh kube login {cluster_name}", abort_on_error=False)

        _active_session = {
            "cluster_name": cluster_name,
            "customer": cluster.get("customer", customer),
            "environment": cluster.get("environment", environment),
            "region": cluster.get("region", region),
        }

        return {
            "status": "connected",
            **_active_session,
        }

    except Exception as e:
        return {"status": "error", "error": str(e)}


def cluster_query(command: str) -> dict:
    """Run any read-only command on the connected cluster and return the output.

    Supports kubectl, tsh, and aws CLI commands. The command is validated to
    ensure it is read-only before execution.

    Examples:
        kubectl get pods -n ping-cloud
        kubectl get apps -n argocd
        kubectl describe pod pingfederate-admin-0 -n ping-cloud
        kubectl top nodes
        kubectl get ingresses --all-namespaces
        kubectl get hpa -n ping-cloud
        kubectl get configmap <name> -n <ns> -o yaml
        kubectl get events -n ping-cloud --sort-by=.lastTimestamp
        aws eks describe-cluster --name <cluster>
        tsh kube ls
    """
    if not command or not command.strip():
        return {"error": "No command provided."}

    binary, verb = _get_binary_and_verb(command)

    # Reject argocd CLI — must use kubectl instead
    if binary == "argocd":
        return {
            "error": "The argocd CLI requires separate authentication and cannot be used. "
                     "Use kubectl to query ArgoCD resources instead. "
                     "Example: kubectl get apps -n argocd",
        }

    # Validate read-only
    if not _is_read_only(command):
        return {
            "error": f"'{binary} {verb}' is not a read-only operation. "
                     "Use cluster_exec for commands that modify state.",
            "command": command,
        }

    try:
        from ..utils.common import run_cmd

        output = run_cmd(command, abort_on_error=False)
        return {
            "command": command,
            "output": output[:30000] if output else "No output",
            "session": _active_session,
        }
    except Exception as e:
        return {"command": command, "error": str(e)}


def cluster_exec(command: str, description: str) -> dict:
    """Run a command that modifies cluster state. DOES NOT EXECUTE DIRECTLY.

    Returns a preview with the exact command and description for user approval.
    After the user confirms, call cluster_exec_confirm with the execution_id.

    Examples of mutating commands:
        kubectl delete pod <name> -n <ns>
        kubectl scale deployment <name> -n <ns> --replicas=3
        kubectl patch configmap <name> -n <ns> -p '...'
        kubectl exec -it <pod> -n <ns> -- /bin/bash
        kubectl apply -f <file>
        kubectl rollout restart deployment <name> -n <ns>
        kubectl cordon <node>
        kubectl drain <node>
        kubectl label node <node> key=value
    """
    if not command or not command.strip():
        return {"error": "No command provided."}

    binary, verb = _get_binary_and_verb(command)

    # Reject argocd CLI
    if binary == "argocd":
        return {
            "error": "The argocd CLI requires separate authentication. "
                     "Use kubectl commands to manage ArgoCD resources instead.",
        }

    # Check for blocked patterns
    blocked = _has_blocked_pattern(command)
    if blocked:
        return {
            "status": "blocked",
            "command": command,
            "reason": f"This command contains a blocked pattern: '{blocked}'. "
                      "This operation is too dangerous to run via this tool. "
                      "Please execute it manually with extreme caution.",
        }

    # If this is actually a read-only command, redirect
    if _is_read_only(command):
        return {
            "error": f"'{binary} {verb}' is a read-only operation. Use cluster_query instead.",
            "command": command,
        }

    preview = {
        "command": command,
        "description": description,
        "session": _active_session,
    }

    def _do_exec() -> dict:
        try:
            from ..utils.common import run_cmd
            output = run_cmd(command, abort_on_error=False)
            return {
                "status": "executed",
                "command": command,
                "description": description,
                "output": output[:30000] if output else "No output",
                "session": _active_session,
            }
        except Exception as e:
            return {"status": "error", "command": command, "error": str(e)}

    exec_id = _approval.register_pending(_do_exec, preview)

    return {
        "status": "awaiting_approval",
        "execution_id": exec_id,
        "command": command,
        "description": description,
        "warning": "This command will modify the live cluster. "
                   "Present this to the user and ask for explicit confirmation. "
                   "If approved, call cluster_exec_confirm with the execution_id.",
        "session": _active_session,
    }


def cluster_exec_confirm(execution_id: str) -> dict:
    """Execute a previously approved cluster command.

    Only call this after the user has explicitly confirmed the command
    shown by cluster_exec.
    """
    try:
        return _approval.execute_confirmed(execution_id)
    except KeyError as e:
        return {
            "error": str(e),
            "hint": "Use cluster_exec to create a new preview.",
        }


def cluster_logs(
    pod: str,
    namespace: str = "ping-cloud",
    since: str = "1h",
    search: str | None = None,
    container: str | None = None,
) -> dict:
    """Get pod logs with structured filters.

    Convenience tool for log queries. For more complex log operations,
    use cluster_query with a custom kubectl logs command.
    """
    try:
        from ..utils.common import run_cmd

        cmd = f"kubectl logs {pod} -n {namespace} --since={since} --tail=500"
        if container:
            cmd += f" -c {container}"

        output = run_cmd(cmd, abort_on_error=False)

        if search and output:
            lines = output.split("\n")
            output = "\n".join(line for line in lines if search.lower() in line.lower())

        return {
            "pod": pod,
            "namespace": namespace,
            "container": container,
            "since": since,
            "search": search,
            "line_count": len(output.split("\n")) if output else 0,
            "logs": output[:30000] if output else "No logs found",
        }

    except Exception as e:
        return {"pod": pod, "error": str(e)}
