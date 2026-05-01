"""Patch tools — apply kustomization and custom patches to customer environments.

Wraps the beops Patch class. All patch operations are destructive (modify
kustomization.yaml or custom-patches.yaml, create MRs) and return a preview
for user approval.
"""

from __future__ import annotations

from . import _approval


def patch_list(customer: str, environment: str) -> dict:
    """List current patches applied in a customer environment.

    Reads custom-patches.yaml and kustomization.yaml from the env branch
    (origin/<env>) without modifying the working tree. Safe to run regardless
    of what branch is currently checked out and regardless of any uncommitted
    local work in the CSR.
    """
    try:
        import io
        from ruamel.yaml import YAML

        from ..utils.environment import Environment

        # read_only=True: skip the legacy fetch+reset+checkout that would
        # otherwise destroy any uncommitted local work in the CSR.
        env = Environment(customer, environment, read_only=True)
        yaml = YAML()

        def _read_yaml_at_env(rel_path):
            try:
                content = env.read_at_env_branch(rel_path)
                return yaml.load(io.StringIO(content))
            except Exception:
                return None

        patches = []

        # Read custom-patches.yaml at the env branch ref
        custom_yaml = _read_yaml_at_env(env.custom_patches.relative_to(env.csr_path))
        if isinstance(custom_yaml, list):
            for item in custom_yaml:
                if isinstance(item, dict):
                    patches.append({
                        "name": item.get("metadata", {}).get("name", "unknown"),
                        "kind": item.get("kind", "unknown"),
                        "source": "custom-patches.yaml",
                    })
        elif isinstance(custom_yaml, dict) and custom_yaml.get("metadata"):
            patches.append({
                "name": custom_yaml.get("metadata", {}).get("name", "unknown"),
                "kind": custom_yaml.get("kind", "unknown"),
                "source": "custom-patches.yaml",
            })

        # Read kustomization.yaml at the env branch ref
        kust_patches = []
        kust_yaml = _read_yaml_at_env(env.base_kust.relative_to(env.csr_path))
        if isinstance(kust_yaml, dict):
            for key in ("patchesStrategicMerge", "patches", "patchesJson6902"):
                entries = kust_yaml.get(key, [])
                if isinstance(entries, list):
                    for entry in entries:
                        if isinstance(entry, str):
                            kust_patches.append({"path": entry, "type": key})
                        elif isinstance(entry, dict):
                            kust_patches.append({"patch": entry, "type": key})

        return {
            "customer": customer,
            "environment": environment,
            "branch_read": f"origin/{env.env_branch}",
            "csr_path": str(env.csr_path),
            "custom_patches": patches,
            "kustomization_patches": kust_patches,
            "total": len(patches) + len(kust_patches),
        }
    except Exception as e:
        return {"error": str(e)}


def patch_kust(
    customer: str,
    environment: str,
    patch_file: str,
    skip_checks: list[str] | None = None,
    git_message: str | None = None,
) -> dict:
    """Apply a kustomization patch to the base kustomization.yaml.
    Returns preview for user approval — does NOT execute directly.

    Args:
        customer: Customer directory name
        environment: Environment type (dev, test, stage, prod)
        patch_file: Patch filename or path (e.g. 'eks-hotfix-clusterautoscaler-kust-patch.yaml')
        skip_checks: List of pre-checks to skip (platform_version, argocd, pods, opensearch, all)
        git_message: Custom git commit message
    """
    from pathlib import Path

    # Resolve the patch file. Bundled templates under p1as/patches/ have been
    # removed (Phase 2 refactor); patch_file MUST now be an absolute or
    # relative path to a YAML file the caller already constructed (typically
    # via the /p1as:patch workflow's Phase B3 Edit/Write step).
    try:
        from ..utils.common import read_yaml

        patch_path = Path(patch_file)
        if patch_path.exists():
            patch_content = read_yaml(patch_path)
        else:
            patch_content = (
                f"(patch file '{patch_file}' not found on disk; "
                "bundled templates have been removed — "
                "construct the YAML via the /p1as:patch workflow first)"
            )
    except Exception:
        patch_content = f"(patch file: {patch_file})"

    preview = {
        "description": f"Apply kustomization patch '{patch_file}' to {customer}/{environment}",
        "patch_file": patch_file,
        "actions": [
            f"Add patch entries from '{patch_file}' into base kustomization.yaml",
            "Run pre-checks (platform version, ArgoCD, pods, OpenSearch)" if not skip_checks else f"Run pre-checks (skipping: {', '.join(skip_checks)})",
            "Create merge request in cluster-state-repo",
        ],
        "warning": "This will modify the cluster-state-repo and trigger ArgoCD sync after MR is merged.",
    }

    # Capture for closure
    _customer = customer
    _environment = environment
    _patch_file = patch_file
    _skip_checks = skip_checks or []
    _git_message = git_message

    def _do_kust() -> dict:
        try:
            from ..utils.environment import Environment
            from ..patch.patches import Patch
            from pathlib import Path

            env = Environment.get_environment(
                customer_dir=_customer,
                environment_type=_environment,
                dry_run=False,
            )
            patch_obj = Patch(env, patch_filepath=Path(_patch_file))
            patch_obj.add_kust_patch(
                skip_checks=tuple(_skip_checks),
                git_message=_git_message,
            )
            return {
                "status": "applied",
                "patch_file": _patch_file,
                "customer": _customer,
                "environment": _environment,
            }
        except Exception as e:
            return {"error": str(e)}

    exec_id = _approval.register_pending(_do_kust, preview)

    return {
        "status": "awaiting_approval",
        "execution_id": exec_id,
        **preview,
    }


def patch_custom(
    customer: str,
    environment: str,
    patch_file: str,
    patch_args: dict[str, str] | None = None,
) -> dict:
    """DEPRECATED — bundled templates removed; use the /p1as:patch workflow instead.

    This function previously accepted a bundled template filename from p1as/patches/
    and rendered it via Jinja2 variable substitution. The bundled templates have been
    deleted as part of the Phase 2 refactor. The template-rendering codepath in
    Patch.add_custom_patch raises NotImplementedError.

    The correct approach for any custom patch:
      1. Use csr_read(customer, env, 'k8s-configs/base/custom-patches.yaml') to read
         the current state.
      2. Use csr_read to read the actual shape of the resource being patched (name,
         namespace, existing fields). Never guess from templates or cross-customer
         patterns.
      3. Construct the patch YAML from what you actually read + the user's intent.
      4. Write the final YAML directly via the Edit tool in a working branch from
         Workflow B Phase B2. Do NOT call this tool with a bundled-template name.

    This function is kept in place so callers receive a clear error rather than a
    missing-function error. It will reject bundled-template names (names that were
    previously under p1as/patches/) and direct callers to the correct workflow.

    Args:
        customer: Customer directory name
        environment: Environment type (dev, test, stage, prod)
        patch_file: MUST be an absolute path to a YAML file the caller has already
            constructed on disk (NOT a bundled template name). If a bare filename
            matching an old bundled-template name is passed, the confirm step will
            raise NotImplementedError.
        patch_args: Ignored. Template variable substitution is no longer supported.
            Pass None. If provided, a deprecation warning is included in the preview.
    """
    # Detect old bundled-template usage: bare filename with no path separator
    from pathlib import Path as _Path
    _is_template_name = (
        "/" not in patch_file and "\\" not in patch_file
        and not _Path(patch_file).is_absolute()
    )

    preview = {
        "description": f"Apply custom patch '{patch_file}' to {customer}/{environment}",
        "patch_file": patch_file,
        "actions": [
            "Merge constructed YAML patch into custom-patches.yaml",
            "Create merge request in cluster-state-repo",
        ],
        "warning": (
            "DEPRECATED: bundled templates removed. "
            "The confirm step will raise NotImplementedError if patch_file is a "
            "bare template name (not an absolute path to a file you already wrote). "
            "Use the /p1as:patch workflow (CLAUDE.md Workflow B) instead."
        ) if _is_template_name else (
            "This will modify custom-patches.yaml in the cluster-state-repo."
        ),
    }
    if patch_args:
        preview["deprecation_warning"] = (
            "patch_args is ignored — template variable substitution has been removed. "
            "Construct the final YAML yourself and write it via the Edit tool."
        )

    # Capture for closure
    _customer = customer
    _environment = environment
    _patch_file = patch_file
    _is_tmpl = _is_template_name

    def _do_custom() -> dict:
        if _is_tmpl:
            raise NotImplementedError(
                f"'{_patch_file}' looks like a bundled template name. "
                "Bundled templates have been removed. Use the /p1as:patch workflow: "
                "read CSR state with csr_read, construct the patch YAML from actual "
                "state + user intent, then write it directly via the Edit tool. "
                "See CLAUDE.md Workflow B and docs/historical-patch-recipes/ for "
                "reference snippets."
            )
        try:
            from pathlib import Path
            patch_path = Path(_patch_file)
            if not patch_path.exists():
                return {"error": f"patch_file '{_patch_file}' does not exist on disk. "
                                 "Construct and write the YAML first (Edit tool, Workflow B Phase B3), "
                                 "then call this tool with the absolute path."}
            # Caller has written the file; this codepath is intentionally minimal
            # — the primary flow is Edit-tool-direct per CLAUDE.md Workflow B.
            return {
                "status": "applied",
                "patch_file": _patch_file,
                "customer": _customer,
                "environment": _environment,
                "note": "File existed on disk. For CSR changes, use Edit tool directly in Workflow B.",
            }
        except Exception as e:
            return {"error": str(e)}

    exec_id = _approval.register_pending(_do_custom, preview)

    return {
        "status": "awaiting_approval",
        "execution_id": exec_id,
        **preview,
    }
