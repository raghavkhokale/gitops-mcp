"""Build the Copilot prompt for the customer-specific upgrade runbook.

A separate pass from ``build_copilot_prompt`` (which produces the
analysis report). The runbook is a step-by-step operational document
for an engineer about to run ``03-upgrade.py`` — different audience,
different sources, different output.
"""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path

# The automation-script Confluence page is fixed per major.minor series.
# Keyed by the target major.minor; add new entries when later series ship.
_AUTOMATION_SCRIPT_PAGES: dict[str, str] = {
    "2.1": "https://pingidentity.atlassian.net/wiki/spaces/PDA/pages/1668448495/Upgrade+2.1+Automation+Script",
}


def _load_template() -> str:
    """Load the runbook prompt template from the bundled data directory."""
    return (
        files("p1as_ai_upgrade_assistant.data")
        .joinpath("instructions_template.md")
        .read_text()
    )


def _automation_script_url(target_version: str) -> str | None:
    """Return the Confluence URL for the automation-script doc of the target major.minor."""
    tgt = target_version.lstrip("v")
    parts = tgt.split(".")
    if len(parts) < 2:
        return None
    return _AUTOMATION_SCRIPT_PAGES.get(f"{parts[0]}.{parts[1]}")


def build_instructions_prompt(
    *,
    customer: str,
    environment: str,
    current_version: str,
    target_version: str,
    csr_path: Path,
    pr_path: Path | None,
    csr_base_ref: str,
    csr_head_ref: str,
    pr_base_ref: str,
    pr_head_ref: str,
    run_dir: Path,
    manifests_dir: Path | None,
    upgrade_guide_path: Path | None,
    upgrade_script_dir: Path | None,
    customer_page_path: Path | None,
    customer_page_url: str | None,
    report_path: Path | None,  # retained for API stability; not used in runbook mode
    build_errors_path: Path | None,
    csr_mr: int | None = None,
    pr_mr: int | None = None,
) -> str:
    """Build the prompt string for the runbook generation pass."""

    mr_line = ""
    if csr_mr is not None or pr_mr is not None:
        mr_parts = []
        if csr_mr is not None:
            mr_parts.append(f"cluster-state-repo MR !{csr_mr}")
        if pr_mr is not None:
            mr_parts.append(f"profile-repo MR !{pr_mr}")
        mr_line = f"\nMRs: {', '.join(mr_parts)}"

    merge_state = "auto-detected (open MR or latest merged upgrade)"

    if csr_head_ref:
        csr_head_ref_line = (
            f"- cluster-state-repo head-ref: `{csr_head_ref}` "
            "(**synthetic**: base ref + `K8S_GIT_BRANCH` bumped to the target version, "
            "built locally by the tool — simulates the env_vars change `03-upgrade.py` will make)"
        )
    else:
        csr_head_ref_line = "- cluster-state-repo head-ref: (synthetic target not built — current version already equals target or env_vars missing)"
    if pr_head_ref:
        pr_head_ref_line = f"- profile-repo head-ref: `{pr_head_ref}` (same as base — profile-repo does not rotate on upgrade)"
    else:
        pr_head_ref_line = "- profile-repo head-ref: (not applicable)"

    if manifests_dir is not None:
        manifests_section = (
            "### Rendered manifests\n\n"
            f"- Base manifests (current state): `{manifests_dir / 'base'}`\n"
            f"- Head manifests (post-upgrade preview): `{manifests_dir / 'head'}`\n\n"
            "The head manifests are rendered from a **synthetic** CSR commit whose "
            "`env_vars` points `K8S_GIT_BRANCH` at the target version. This is the single "
            "env_vars change `03-upgrade.py` makes that actually affects kustomize output — "
            "everything else (image tags, product versions, base resources) flows from the "
            "`ping-cloud-base` repo at that branch. **Caveat**: the synthetic diff will miss "
            "anything the upgrade script rewrites *inside the CSR itself* (e.g. it does not "
            "re-run script-driven patches to `custom-patches.yaml`). Treat the diff as a "
            "**minimum**, not an exhaustive, preview of CSR changes."
        )
    else:
        manifests_section = (
            "### Rendered manifests\n\n"
            "No manifests rendered (manifest pipeline was skipped). "
            "Use `kubectl` against the live cluster for concrete values."
        )

    if upgrade_guide_path and upgrade_guide_path.exists():
        upgrade_guide_line = f"- Upgrade guide: `{upgrade_guide_path}`"
    else:
        upgrade_guide_line = "- Upgrade guide: not available for this version pair"

    if upgrade_script_dir and upgrade_script_dir.exists():
        upgrade_script_line = (
            f"- Upgrade script source (beops-scripts): `{upgrade_script_dir}` "
            f"— entry point is `{upgrade_script_dir}/03-upgrade.py`, "
            f"helper modules under `{upgrade_script_dir}/modules/`."
        )
    else:
        upgrade_script_line = "- Upgrade script source: not available"

    if customer_page_path and customer_page_path.exists():
        customer_page_line = f"- Customer gotchas page (local): `{customer_page_path}`"
    elif customer_page_url:
        customer_page_line = (
            f"- Customer gotchas page: read via Glean (`mcp__glean__read_document`) — {customer_page_url}"
        )
    else:
        customer_page_line = "- Customer gotchas page: not provided"

    automation_url = _automation_script_url(target_version)
    if automation_url:
        automation_script_page_line = (
            f"- Automation-script Confluence doc: read via Glean (`mcp__glean__read_document`) — {automation_url}"
        )
    else:
        automation_script_page_line = (
            "- Automation-script Confluence doc: no known URL for this target major.minor"
        )

    if report_path and report_path.exists():
        report_line = f"- Analysis report (peer review): `{report_path}`"
    else:
        report_line = ""  # retained for API stability; not used in runbook mode

    if build_errors_path and build_errors_path.exists():
        build_errors_line = f"- Build errors: `{build_errors_path}` (CRITICAL — resolve before running the upgrade)"
    else:
        build_errors_line = "- Build errors: none detected"

    subs = {
        "customer": customer,
        "environment": environment,
        "current_version": current_version,
        "target_version": target_version,
        "merge_state": merge_state,
        "mr_line": mr_line,
        "csr_base_ref": csr_base_ref,
        "csr_head_ref": csr_head_ref,
        "pr_base_ref": pr_base_ref,
        "pr_head_ref": pr_head_ref,
        "csr_path": str(csr_path),
        "pr_path": str(pr_path) if pr_path else "not available",
        "csr_head_ref_line": csr_head_ref_line,
        "pr_head_ref_line": pr_head_ref_line,
        "manifests_section": manifests_section,
        "manifests_base": str(manifests_dir / "base") if manifests_dir else "",
        "manifests_head": str(manifests_dir / "head") if manifests_dir else "",
        "upgrade_guide_line": upgrade_guide_line,
        "upgrade_guide_path": str(upgrade_guide_path) if upgrade_guide_path else "",
        "upgrade_script_line": upgrade_script_line,
        "upgrade_script_dir": str(upgrade_script_dir) if upgrade_script_dir else "",
        "customer_page_line": customer_page_line,
        "automation_script_page_line": automation_script_page_line,
        "report_line": report_line,
        "report_path": str(report_path) if report_path else "",
        "build_errors_line": build_errors_line,
        "run_dir": str(run_dir),
        "instructions_path": str(run_dir / "instructions.md"),
        "execution_log_path": str(run_dir / "instructions-execution-log.md"),
    }

    template = _load_template()
    return re.sub(r"<<(\w+)>>", lambda m: subs.get(m.group(1), m.group(0)), template)
