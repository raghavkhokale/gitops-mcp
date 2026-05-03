"""CLI entry point for P1AS AI Upgrade Assistant (GitHub Copilot edition).

Workflow:
1. Fetch cluster-state-repo and profile-repo
2. Resolve base/head refs (auto-detects open MR or latest merged upgrade)
3. Pull Helm charts and render full manifests for both refs
4. Generate copilot-prompt.md with all inputs pre-filled
5. Invoke Copilot CLI for the narrative analysis
"""

from __future__ import annotations

import json
import logging
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import click
from dotenv import load_dotenv

load_dotenv()
from rich.console import Console


from .customer_resolution.branch_manager import (
    resolve_mr_ref,
)
from ..llm.copilot_prompt import build_copilot_prompt
from ..llm.copilot_runner import CopilotResult, run_copilot
from ..llm.instructions_prompt import build_instructions_prompt
from ..llm.prompt import load_upgrade_doc
from ..llm.upgrade_script import (
    find_local_p1as_upgrades,
    load_supported_upgrade_versions,
    load_upgrade_script,
    write_script_bundle,
)
from ..manifest.pipeline import PipelineResult, run_manifest_pipeline
from ..manifest.synthetic_target import (
    cleanup_synthetic_target_ref,
    create_synthetic_target_ref,
)
from ..utils.workspace import cleanup_repos, ensure_customer_repos, ensure_referenced_repos

log = logging.getLogger(__name__)
console = Console()

DEFAULT_OUTPUT_DIR = Path("output")

ENV_BRANCH_MAP = {
    "dev": "dev",
    "test": "test",
    "stage": "stage",
    "prod": "master",
    "customer-hub": "customer-hub",
}


@click.command()
@click.option("--customer", "-c", required=True, help="Customer name")
@click.option("--environment", "-e", required=True,
              type=click.Choice(list(ENV_BRANCH_MAP.keys()), case_sensitive=False),
              help="Environment")
@click.option("--csr-mr", type=int, default=None,
              help="cluster-state-repo MR number (optional override).")
@click.option("--pr-mr", type=int, default=None,
              help="profile-repo MR number (optional override).")
@click.option("--csr-base-ref", default=None,
              help="Explicit CSR base ref (overrides automatic resolution).")
@click.option("--csr-head-ref", default=None,
              help="Explicit CSR head ref (overrides automatic resolution).")
@click.option("--pr-base-ref", default=None,
              help="Explicit profile-repo base ref (overrides automatic resolution).")
@click.option("--pr-head-ref", default=None,
              help="Explicit profile-repo head ref (overrides automatic resolution).")
@click.option("--model", default=None,
              help="Model passed to Copilot (default: claude-opus-4.7). "
                   "Other options include claude-sonnet-4.6, gpt-5.2, gpt-5.4, "
                   "gemini-2.5-pro. Availability depends on your Copilot plan. "
                   "Run `copilot` and type /model to see your org's list.")
@click.option("--customer-page", default=None,
              help="Confluence page URL or local file path with customer-specific gotchas. "
                   "If omitted, the tool looks up the customer's page in the bundled "
                   "gotchas JSON via <customer>-<primary-region>.")
@click.option("--findings", is_flag=True,
              help="Enable pre-computed deterministic findings "
                   "(stale patches, missing vars, diffs). Off by default.")
@click.option("--with-instructions", is_flag=True,
              help="Generate a customer-specific upgrade runbook (instructions.md) "
                   "tailored for running 03-upgrade.py. No report is produced in this mode.")
@click.option("--target-version", "-t", default=None,
              help="Target upgrade version (e.g. v2.1.1). Only used with "
                   "--with-instructions; defaults to the latest entry in "
                   "SUPPORTED_UPGRADE_VERSIONS from the beops-scripts repo.")
@click.option("--no-llm", is_flag=True,
              help="Dry run: generate artifacts only, skip Copilot invocation.")
@click.option("--timeout", default=3600, show_default=True,
              help="Copilot analysis timeout in seconds.")
@click.option("--output-dir", default=None, type=click.Path(),
              help=f"Output directory (default: {DEFAULT_OUTPUT_DIR}).")
@click.option("--verbose", "-v", is_flag=True, help="Enable debug logging.")
def main(
    customer: str,
    environment: str,
    csr_mr: int | None,
    pr_mr: int | None,
    csr_base_ref: str | None,
    csr_head_ref: str | None,
    pr_base_ref: str | None,
    pr_head_ref: str | None,
    model: str | None,
    customer_page: str | None,
    findings: bool,
    with_instructions: bool,
    target_version: str | None,
    no_llm: bool,
    timeout: int,
    output_dir: str | None,
    verbose: bool,
) -> None:
    """P1AS AI upgrade assistant (Copilot CLI edition)."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    # Prompt for model selection first — before any setup or long-running work —
    # so the user picks the model and can walk away while the analysis runs.
    if not no_llm and not model:
        model = _prompt_for_model()

    out_dir = Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_dir = out_dir / f"{customer}-{environment}-{timestamp}"
    run_dir.mkdir(parents=True, exist_ok=True)

    console.print()
    console.rule(f"[bold cyan]P1AS Upgrade Assistant[/bold cyan]")
    console.print(f"  Customer: [bold]{customer}[/bold]  |  Environment: [bold]{environment}[/bold]")
    console.print(f"  Mode:     [bold]auto[/bold]")
    if not no_llm:
        console.print(f"  Model:    [bold]{model}[/bold]")
    console.print(f"  Output:   [dim]{run_dir}[/dim]")
    console.print()

    _run_analyze(
        customer=customer,
        environment=environment,
        csr_mr=csr_mr,
        pr_mr=pr_mr,
        csr_base_ref=csr_base_ref,
        csr_head_ref=csr_head_ref,
        pr_base_ref=pr_base_ref,
        pr_head_ref=pr_head_ref,
        model=model,
        customer_page=customer_page,
        findings=findings,
        with_instructions=with_instructions,
        target_version=target_version,
        no_llm=no_llm,
        timeout=timeout,
        run_dir=run_dir,
    )


def _run_instructions(
    *,
    customer: str,
    environment: str,
    env_branch: str,
    csr_path: Path,
    pr_path: Path | None,
    target_version: str | None,
    customer_page: str | None,
    csr_mr: int | None,
    pr_mr: int | None,
    model: str | None,
    no_llm: bool,
    timeout: int,
    run_dir: Path,
    work_dir: Path,
) -> None:
    """Runbook-generation mode: produce ``instructions.md`` for a pre-upgrade run.

    Unlike the report path, there is no upgrade MR yet, so we:
      - use the env branch tip as the "current" state (base),
      - resolve the target version from CLI arg or ``SUPPORTED_UPGRADE_VERSIONS``
        parsed from the beops-scripts ``repo_operations.py``,
      - skip manifest rendering and referenced-repo cloning (not needed —
        the runbook describes *how* to run the upgrade, not what changed).
    """
    # Env branch tip = current state
    try:
        base_ref = subprocess.check_output(
            ["git", "-C", str(csr_path), "rev-parse", f"origin/{env_branch}"],
            text=True,
        ).strip()
    except subprocess.CalledProcessError as e:
        console.print(f"[red]Could not resolve origin/{env_branch} in {csr_path}: {e}[/red]")
        raise click.Abort()

    pr_base_ref = ""
    if pr_path and pr_path.exists():
        try:
            pr_base_ref = subprocess.check_output(
                ["git", "-C", str(pr_path), "rev-parse", f"origin/{env_branch}"],
                text=True,
            ).strip()
        except subprocess.CalledProcessError:
            pr_base_ref = ""

    current_version = _get_version_from_env_vars(csr_path, base_ref)

    # If we're already running from inside a p1as-upgrades checkout, use it
    # directly — the branch we're on *is* the authoritative source. Otherwise
    # clone it so we can read SUPPORTED_UPGRADE_VERSIONS and the script source.
    local_upgrades = find_local_p1as_upgrades()
    if local_upgrades is not None:
        local_repo, local_branch = local_upgrades
        console.print(
            f"  [dim]Using local p1as-upgrades checkout: {local_repo} "
            f"(branch [bold]{local_branch}[/bold])[/dim]"
        )
    else:
        console.print("[bold]Cloning p1as-upgrades (for script + version list)...[/bold]")
        ensure_referenced_repos(
            csr_path=csr_path,
            refs=[base_ref],
            work_dir=work_dir,
            status_callback=lambda msg: console.print(f"  [dim]{msg}[/dim]"),
        )
    console.print()

    # Resolve target version: CLI arg > SUPPORTED_UPGRADE_VERSIONS[-1] from script source
    supported_versions = load_supported_upgrade_versions(
        work_dir, target_version_hint=target_version,
    )
    if target_version:
        resolved_target = target_version
        if supported_versions and resolved_target not in supported_versions:
            console.print(
                f"  [yellow]Warning: target {resolved_target} not in "
                f"SUPPORTED_UPGRADE_VERSIONS ({supported_versions})[/yellow]"
            )
    elif supported_versions:
        resolved_target = supported_versions[-1]
        console.print(
            f"  [dim]Target version defaulted to {resolved_target} "
            f"(latest in SUPPORTED_UPGRADE_VERSIONS: {supported_versions})[/dim]"
        )
    else:
        console.print(
            "[red]Could not determine target version: no -t/--target-version provided and "
            "SUPPORTED_UPGRADE_VERSIONS could not be parsed from beops-scripts.[/red]"
        )
        raise click.Abort()

    # Build a synthetic target ref by bumping K8S_GIT_BRANCH in env_vars.
    # This is what `03-upgrade.py` does for the purposes of kustomize
    # rendering, so we can preview the post-upgrade manifests and diff
    # against the current state.
    synthetic_head_ref: str | None = None
    if current_version != resolved_target:
        try:
            synthetic_head_ref = create_synthetic_target_ref(
                csr_path, base_ref, resolved_target,
            )
        except FileNotFoundError as e:
            console.print(f"  [yellow]Synthetic target ref failed: {e}[/yellow]")
    else:
        console.print(
            "  [dim]Current version already equals target — skipping synthetic head[/dim]"
        )

    console.print(f"  Version:  [bold]{current_version}[/bold] → [bold]{resolved_target}[/bold]")
    console.print(f"  CSR base: {base_ref[:12]} (origin/{env_branch})")
    if synthetic_head_ref:
        console.print(
            f"  CSR head: {synthetic_head_ref[:12]} "
            f"(synthetic: K8S_GIT_BRANCH={resolved_target})"
        )
    if pr_base_ref:
        console.print(f"  PR ref:   {pr_base_ref[:12]} (origin/{env_branch})")
    console.print()

    (run_dir / "refs.json").write_text(json.dumps({
        "customer": customer,
        "environment": environment,
        "mode": "instructions",
        "current_version": current_version,
        "target_version": resolved_target,
        "cluster_state_repo": {
            "path": str(csr_path),
            "base_ref": base_ref,
            "head_ref": synthetic_head_ref,
            "head_ref_kind": "synthetic-target" if synthetic_head_ref else None,
            "mr": csr_mr,
        },
        "profile_repo": {
            "path": str(pr_path) if pr_path else None,
            "base_ref": pr_base_ref or None,
            "head_ref": pr_base_ref or None,
            "mr": pr_mr,
        },
    }, indent=2))

    # Reference material
    upgrade_guide_path: Path | None = None
    console.print("[bold]Loading reference documentation...[/bold]")
    upgrade_doc = load_upgrade_doc(current_version, resolved_target, work_dir=work_dir)
    if upgrade_doc:
        upgrade_guide_path = run_dir / "upgrade-guide.md"
        upgrade_guide_path.write_text(upgrade_doc)
        console.print(
            f"  [dim]Upgrade guide: {upgrade_guide_path} ({len(upgrade_doc):,} chars)[/dim]"
        )
    else:
        console.print(
            f"  [dim]Upgrade guide: not found for {current_version} → {resolved_target}[/dim]"
        )

    upgrade_script_dir: Path | None = None
    bundle = load_upgrade_script(resolved_target, work_dir=work_dir)
    if bundle:
        upgrade_script_dir = write_script_bundle(bundle, run_dir)
        console.print(
            f"  [dim]Upgrade script: {upgrade_script_dir} "
            f"({len(bundle.files)} files, {bundle.total_chars():,} chars, ref={bundle.ref})[/dim]"
        )
    else:
        console.print(
            f"  [yellow]Upgrade script source not found for target {resolved_target} — "
            f"runbook will be weaker[/yellow]"
        )

    customer_page_path: Path | None = None
    customer_page_url: str | None = None
    resolved_customer_page = customer_page or _lookup_customer_gotcha_url(
        csr_path=csr_path, ref=base_ref,
    )
    if resolved_customer_page:
        if resolved_customer_page.startswith("http"):
            customer_page_url = resolved_customer_page
            source_note = "" if customer_page else " (auto-detected)"
            console.print(
                f"  [dim]Customer gotchas URL{source_note}: {customer_page_url}[/dim]"
            )
        else:
            try:
                content = Path(resolved_customer_page).read_text()
                customer_page_path = run_dir / "customer-page.md"
                customer_page_path.write_text(content)
                console.print(
                    f"  [dim]Customer page (local): {customer_page_path} "
                    f"({len(content):,} chars)[/dim]"
                )
            except Exception as e:
                console.print(f"  [yellow]Customer page load failed: {e}[/yellow]")
    console.print()

    # Render base + synthetic-head manifests so the runbook can cite
    # concrete diffs (stale patches, missing resources, image bumps, etc.).
    manifests_dir: Path | None = None
    build_errors_path: Path | None = None
    pipeline_result: PipelineResult | None = None
    if synthetic_head_ref:
        manifests_dir = run_dir / "manifests"
        console.rule("[bold]Manifest Rendering[/bold]")
        try:
            pipeline_result = run_manifest_pipeline(
                csr_path=csr_path,
                pr_path=pr_path,
                base_ref=base_ref,
                head_ref=synthetic_head_ref,
                base_version=current_version,
                head_version=resolved_target,
                pr_base_ref=pr_base_ref,
                pr_head_ref=pr_base_ref,  # profile-repo doesn't rotate; same ref
                output_dir=manifests_dir,
                status_callback=lambda msg: console.print(f"  [dim]{msg}[/dim]"),
                compute_findings=True,
            )
        finally:
            cleanup_synthetic_target_ref(csr_path)

        build_errors = pipeline_result.format_build_errors()
        if build_errors:
            build_errors_path = run_dir / "build-errors.md"
            build_errors_path.write_text(build_errors)
            console.print(
                f"  [yellow]{len(pipeline_result.base_errors) + len(pipeline_result.head_errors)} "
                f"build error(s) — see {build_errors_path}[/yellow]"
            )
        if pipeline_result.stale_patches_report:
            (run_dir / "stale-patches.md").write_text(pipeline_result.stale_patches_report)
        if pipeline_result.missing_vars_report:
            (run_dir / "missing-vars.md").write_text(pipeline_result.missing_vars_report)
        if pipeline_result.manifest_diff:
            (run_dir / "manifest-diff.md").write_text(pipeline_result.manifest_diff)
        console.print()

    # Build runbook prompt
    prompt = build_instructions_prompt(
        customer=customer,
        environment=environment,
        current_version=current_version,
        target_version=resolved_target,
        csr_path=csr_path,
        pr_path=pr_path,
        csr_base_ref=base_ref,
        csr_head_ref=synthetic_head_ref or "",
        pr_base_ref=pr_base_ref,
        pr_head_ref=pr_base_ref if synthetic_head_ref else "",
        run_dir=run_dir,
        manifests_dir=manifests_dir,
        upgrade_guide_path=upgrade_guide_path,
        upgrade_script_dir=upgrade_script_dir,
        customer_page_path=customer_page_path,
        customer_page_url=customer_page_url,
        report_path=None,
        build_errors_path=build_errors_path,
        csr_mr=csr_mr,
        pr_mr=pr_mr,
    )
    prompt_path = run_dir / "instructions-prompt.md"
    prompt_path.write_text(prompt)
    console.print(f"[bold]Prompt:[/bold] [dim]{prompt_path} ({len(prompt):,} chars)[/dim]")
    console.print()

    if no_llm:
        console.print("[dim]--no-llm: skipping Copilot invocation[/dim]")
        console.print(f"  [dim]Cleaning up work dir...[/dim]")
        cleanup_repos(work_dir)
        work_dir.rmdir()
        return

    console.rule("[bold]Runbook Generation[/bold]")
    console.print(f"  Model: [bold]{model}[/bold]")
    console.print(f"  [dim]Running copilot CLI — this may take several minutes...[/dim]")
    console.print()

    try:
        result: CopilotResult = run_copilot(
            prompt=prompt,
            run_dir=run_dir,
            model=model,
            timeout_sec=timeout,
            report_filename="instructions.md",
            execution_log_filename="instructions-execution-log.md",
            session_filename="instructions-copilot-session.md",
            output_log_filename="instructions-copilot-output.log",
            prompt_filename="instructions-prompt.md",
        )
    except Exception as e:
        console.print(f"[red]Copilot invocation failed: {e}[/red]")
        raise click.Abort()

    console.print()
    console.rule("[bold green]Runbook Generation Complete[/bold green]")
    secs = int(result.duration_sec)
    duration_str = f"{secs}s" if secs < 60 else f"{secs // 60}m {secs % 60}s"
    console.print(f"  Duration: [bold]{duration_str}[/bold]")
    if result.report_path:
        console.print(f"  Runbook:       [green]{result.report_path}[/green]")
    if result.execution_log_path:
        console.print(f"  Execution log: [dim]{result.execution_log_path}[/dim]")
    if result.session_path:
        console.print(f"  Session log:   [dim]{result.session_path}[/dim]")
    if result.output_log_path:
        console.print(f"  Raw output:    [dim]{result.output_log_path}[/dim]")

    (run_dir / "instructions-stats.json").write_text(json.dumps({
        "customer": customer,
        "environment": environment,
        "current_version": current_version,
        "target_version": resolved_target,
        "mode": "instructions",
        "model": model,
        "duration_sec": result.duration_sec,
        "returncode": result.returncode,
        "tokens": {
            "input": result.tokens_in,
            "output": result.tokens_out,
            "cached": result.tokens_cached,
        },
    }, indent=2))

    console.print(f"  [dim]Cleaning up work dir...[/dim]")
    cleanup_repos(work_dir)
    work_dir.rmdir()


def _run_analyze(
    *,
    customer: str,
    environment: str,
    csr_mr: int | None,
    pr_mr: int | None,
    csr_base_ref: str | None,
    csr_head_ref: str | None,
    pr_base_ref: str | None,
    pr_head_ref: str | None,
    model: str | None,
    customer_page: str | None,
    findings: bool,
    with_instructions: bool,
    target_version: str | None,
    no_llm: bool,
    timeout: int,
    run_dir: Path,
) -> None:
    """Run the full analysis pipeline: clone repos, resolve refs, render manifests, and invoke Copilot."""
    env_branch = ENV_BRANCH_MAP[environment.lower()]

    # All repos are cloned fresh into a temp work directory and cleaned up
    # after the run. This avoids depending on any engineer's local workspace.
    import tempfile
    work_dir = Path(tempfile.mkdtemp(prefix="p1as-assistant-"))
    console.print(f"  [dim]Work dir: {work_dir}[/dim]")

    console.print("[bold]Cloning customer repos...[/bold]")
    csr_path, pr_path = ensure_customer_repos(
        customer=customer,
        work_dir=work_dir,
        status_callback=lambda msg: console.print(f"  [dim]{msg}[/dim]"),
    )

    if with_instructions:
        _run_instructions(
            customer=customer,
            environment=environment,
            env_branch=env_branch,
            csr_path=csr_path,
            pr_path=pr_path,
            target_version=target_version,
            customer_page=customer_page,
            csr_mr=csr_mr,
            pr_mr=pr_mr,
            model=model,
            no_llm=no_llm,
            timeout=timeout,
            run_dir=run_dir,
            work_dir=work_dir,
        )
        return

    # Resolve refs
    csr_base_resolved, csr_head_resolved = _resolve_refs(
        repo_path=csr_path,
        env_branch=env_branch,
        mr_number=csr_mr,
        base_override=csr_base_ref,
        head_override=csr_head_ref,
        label="cluster-state-repo",
    )
    pr_base_resolved, pr_head_resolved = (None, None)
    if pr_path and pr_path.exists():
        pr_base_resolved, pr_head_resolved = _resolve_refs(
            repo_path=pr_path,
            env_branch=env_branch,
            mr_number=pr_mr,
            base_override=pr_base_ref,
            head_override=pr_head_ref,
            label="profile-repo",
        )

    current_version = _get_version_from_env_vars(csr_path, csr_base_resolved)
    resolved_target = _get_version_from_env_vars(csr_path, csr_head_resolved)

    console.print(f"  Version:  [bold]{current_version}[/bold] → [bold]{resolved_target}[/bold]")
    console.print(f"  CSR refs: {csr_base_resolved[:12]} → {csr_head_resolved[:12]}")
    if pr_base_resolved and pr_head_resolved:
        console.print(f"  PR refs:  {pr_base_resolved[:12]} → {pr_head_resolved[:12]}")
    console.print()

    # Discover and ensure every repo referenced by the CSR at both refs.
    # This auto-clones any referenced repo (ping-cloud-base, p1as-apps/*,
    # ping-cloud-dashboards, etc.) that the engineer doesn't have locally.
    console.print("[bold]Cloning referenced repos...[/bold]")
    ref_status = ensure_referenced_repos(
        csr_path=csr_path,
        refs=[csr_base_resolved, csr_head_resolved],
        work_dir=work_dir,
        status_callback=lambda msg: console.print(f"  [dim]{msg}[/dim]"),
    )
    ref_failed = [name for name, ok in ref_status.items() if not ok]
    if ref_failed:
        console.print(
            f"  [yellow]Warning: {len(ref_failed)} referenced repo(s) failed: "
            f"{', '.join(ref_failed)}[/yellow]"
        )
    console.print()

    # Write refs.json for auditability
    refs_info = {
        "customer": customer,
        "environment": environment,
        "current_version": current_version,
        "target_version": resolved_target,
        "cluster_state_repo": {
            "path": str(csr_path),
            "base_ref": csr_base_resolved,
            "head_ref": csr_head_resolved,
            "mr": csr_mr,
        },
        "profile_repo": {
            "path": str(pr_path) if pr_path else None,
            "base_ref": pr_base_resolved,
            "head_ref": pr_head_resolved,
            "mr": pr_mr,
        },
    }
    (run_dir / "refs.json").write_text(json.dumps(refs_info, indent=2))

    # Manifest rendering
    manifests_dir = run_dir / "manifests"
    pipeline_result: PipelineResult | None = None
    build_errors_path: Path | None = None
    console.rule("[bold]Manifest Rendering[/bold]")
    pipeline_result = run_manifest_pipeline(
        csr_path=csr_path,
        pr_path=pr_path if pr_path and pr_path.exists() else None,
        base_ref=csr_base_resolved,
        head_ref=csr_head_resolved,
        base_version=current_version,
        head_version=resolved_target,
        pr_base_ref=pr_base_resolved or "",
        pr_head_ref=pr_head_resolved or "",
        output_dir=manifests_dir,
        status_callback=lambda msg: console.print(f"  [dim]{msg}[/dim]"),
        compute_findings=findings,
    )

    # Write build errors (always — CRITICAL signals)
    if pipeline_result.has_build_errors:
        build_errors_path = run_dir / "build-errors.md"
        build_errors_path.write_text(
            "# Build Errors\n\n" + pipeline_result.format_build_errors()
        )
        console.print(f"  [yellow]{len(pipeline_result.head_errors)} head ref build error(s)[/yellow]")

    # Optional pre-computed findings
    if findings:
        findings_dir = run_dir / "findings"
        findings_dir.mkdir(exist_ok=True)
        _write_findings(findings_dir, pipeline_result)
        console.print(f"  [dim]Findings written to: {findings_dir}[/dim]")
    console.print()

    # Upgrade guide
    upgrade_guide_path: Path | None = None
    console.print("[bold]Loading reference documentation...[/bold]")
    upgrade_doc = load_upgrade_doc(current_version, resolved_target, work_dir=work_dir)
    if upgrade_doc:
        upgrade_guide_path = run_dir / "upgrade-guide.md"
        upgrade_guide_path.write_text(upgrade_doc)
        console.print(f"  [dim]Upgrade guide: {upgrade_guide_path} ({len(upgrade_doc):,} chars)[/dim]")
    else:
        console.print(f"  [dim]Upgrade guide: not found for {current_version} → {resolved_target}[/dim]")

    # Upgrade script source is only loaded in runbook mode
    # (see _run_instructions).

    # Customer page — pass URL to Copilot (fetched via Glean during analysis)
    # or read a local file if --customer-page points to one.
    customer_page_path: Path | None = None
    customer_page_url: str | None = None
    resolved_customer_page = customer_page or _lookup_customer_gotcha_url(
        csr_path=csr_path,
        ref=csr_base_resolved,
    )
    if resolved_customer_page:
        if resolved_customer_page.startswith("http"):
            customer_page_url = resolved_customer_page
            source_note = "" if customer_page else " (auto-detected)"
            console.print(
                f"  [dim]Customer gotchas URL{source_note}: {customer_page_url}[/dim]"
            )
            console.print(
                f"  [dim](Copilot will read via Glean during analysis)[/dim]"
            )
        else:
            try:
                content = Path(resolved_customer_page).read_text()
                customer_page_path = run_dir / "customer-page.md"
                customer_page_path.write_text(content)
                console.print(
                    f"  [dim]Customer page (local): {customer_page_path} "
                    f"({len(content):,} chars)[/dim]"
                )
            except Exception as e:
                console.print(f"  [yellow]Customer page load failed: {e}[/yellow]")
    console.print()

    # Generate prompt
    prompt = build_copilot_prompt(
        customer=customer,
        environment=environment,
        current_version=current_version,
        target_version=resolved_target,
        csr_path=csr_path,
        pr_path=pr_path,
        csr_base_ref=csr_base_resolved,
        csr_head_ref=csr_head_resolved,
        pr_base_ref=pr_base_resolved or "",
        pr_head_ref=pr_head_resolved or "",
        run_dir=run_dir,
        manifests_dir=manifests_dir,
        upgrade_guide_path=upgrade_guide_path,
        customer_page_path=customer_page_path,
        customer_page_url=customer_page_url,
        build_errors_path=build_errors_path,
        findings_enabled=findings,
        csr_mr=csr_mr,
        pr_mr=pr_mr,
    )
    prompt_path = run_dir / "copilot-prompt.md"
    prompt_path.write_text(prompt)
    console.print(f"[bold]Prompt:[/bold] [dim]{prompt_path} ({len(prompt):,} chars)[/dim]")
    console.print()

    if no_llm:
        console.print("[dim]--no-llm: skipping Copilot invocation[/dim]")
        console.print(f"  [dim]Cleaning up work dir...[/dim]")
        cleanup_repos(work_dir)
        work_dir.rmdir()
        return

    # Run Copilot
    console.rule("[bold]Copilot Analysis[/bold]")
    console.print(f"  Model: [bold]{model}[/bold]")
    console.print(f"  [dim]Running copilot CLI — this may take several minutes...[/dim]")
    console.print()

    try:
        result: CopilotResult = run_copilot(
            prompt=prompt,
            run_dir=run_dir,
            model=model,
            timeout_sec=timeout,
        )
    except Exception as e:
        console.print(f"[red]Copilot invocation failed: {e}[/red]")
        raise click.Abort()

    console.print()
    console.rule("[bold green]Copilot Analysis Complete[/bold green]")
    secs = int(result.duration_sec)
    duration_str = f"{secs}s" if secs < 60 else f"{secs // 60}m {secs % 60}s"
    console.print(f"  Duration: [bold]{duration_str}[/bold]")
    if result.report_path:
        console.print(f"  Report:        [green]{result.report_path}[/green]")
    if result.execution_log_path:
        console.print(f"  Execution log: [dim]{result.execution_log_path}[/dim]")
    if result.session_path:
        console.print(f"  Session log:   [dim]{result.session_path}[/dim]")
    if result.output_log_path:
        console.print(f"  Raw output:    [dim]{result.output_log_path}[/dim]")

    # Save stats
    (run_dir / "stats.json").write_text(json.dumps({
        "customer": customer,
        "environment": environment,
        "current_version": current_version,
        "target_version": resolved_target,
        "mode": "report",
        "model": model,
        "findings_enabled": findings,
        "duration_sec": result.duration_sec,
        "returncode": result.returncode,
        "tokens": {
            "input": result.tokens_in,
            "output": result.tokens_out,
            "cached": result.tokens_cached,
        },
        "requests": result.requests,
    }, indent=2))

    # Clean up cloned repos
    console.print(f"  [dim]Cleaning up work dir...[/dim]")
    cleanup_repos(work_dir)
    work_dir.rmdir()  # remove the temp dir itself (now empty)


_MODEL_CHOICES = ["claude-opus-4.7", "gpt-5.4"]


def _prompt_for_model() -> str:
    """Ask the user to pick a Copilot model interactively.

    Uses ``questionary`` for arrow-key selection in a TTY. Falls back
    to the first choice (Opus 4.6) if stdin is not a TTY (e.g., CI
    pipelines).
    """
    import sys

    if not sys.stdin.isatty():
        default = _MODEL_CHOICES[0]
        console.print(f"[dim]Non-interactive session; defaulting to {default}.[/dim]")
        return default

    import questionary

    console.print()
    answer = questionary.select(
        "Select a Copilot model:",
        choices=_MODEL_CHOICES,
        default=_MODEL_CHOICES[0],
        use_indicator=True,
    ).ask()

    if answer is None:
        # User pressed Ctrl+C
        raise click.Abort()

    return answer


def _resolve_refs(
    *,
    repo_path: Path,
    env_branch: str,
    mr_number: int | None,
    base_override: str | None,
    head_override: str | None,
    label: str,
) -> tuple[str, str]:
    """Resolve (base_ref_sha, head_ref_sha) for a given repo.

    Resolution order:
      1. Explicit base/head overrides
      2. Explicit MR number
      3. Explicit head-ref override (with env branch as base)
      4. Upgrade branch with an open MR (verified via git ls-remote)
      5. Latest merged upgrade commit on the env branch
    """
    if base_override and head_override:
        return _rev_parse(repo_path, base_override), _rev_parse(repo_path, head_override)

    # 2. Explicit MR number
    if mr_number is not None:
        console.print(f"  [dim]{label}: resolving MR !{mr_number}...[/dim]")
        base_sha, head_sha = resolve_mr_ref(repo_path, f"!{mr_number}", env_branch)
        if base_override:
            base_sha = _rev_parse(repo_path, base_override)
        if head_override:
            head_sha = _rev_parse(repo_path, head_override)
        return base_sha, head_sha

    # 3. Explicit head-ref (no base needed — use env branch)
    if head_override:
        head_sha = _rev_parse(repo_path, head_override)
        base_sha = _rev_parse(repo_path, base_override or env_branch)
        return base_sha, head_sha

    # 4. Auto-detect the upgrade to analyze from `v<version>-<env>` branches.
    #    Pick the most recently touched unmerged upgrade branch, or fall back
    #    to the most recent merged upgrade if none are active.
    picked = _pick_upgrade_refs(repo_path, env_branch)
    if picked is not None:
        state, branch, base_sha, head_sha = picked
        if state == "active":
            console.print(
                f"  [dim]{label}: using open upgrade branch {branch} "
                f"(head={head_sha[:12]})[/dim]"
            )
        else:  # "merged"
            console.print(
                f"  [dim]{label}: using latest merged upgrade {branch} "
                f"(base={base_sha[:12]}, head={head_sha[:12]})[/dim]"
            )
        if base_override:
            base_sha = _rev_parse(repo_path, base_override)
        return base_sha, head_sha

    raise click.UsageError(
        f"{label}: no upgrade branches (v<version>-{env_branch}) or merged "
        f"upgrade commits found on '{env_branch}'. "
        "Provide --csr-head-ref/--pr-head-ref or --csr-mr/--pr-mr."
    )


_UPGRADE_BRANCH_RE_TEMPLATE = r"^v\d+(?:\.\d+)+-{env}$"


def _list_upgrade_branches(repo_path: Path, env_branch: str) -> list[str]:
    """Return all `v<version>-<env>` branch names visible to the repo.

    Looks at both local heads and ``origin`` remote refs, deduplicating
    by branch short-name.
    """
    import re as _re
    pattern = _re.compile(_UPGRADE_BRANCH_RE_TEMPLATE.format(env=_re.escape(env_branch)))
    names: set[str] = set()
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "for-each-ref",
             "--format=%(refname)", "refs/heads/", "refs/remotes/origin/"],
            capture_output=True, text=True, check=True,
        )
    except subprocess.CalledProcessError:
        return []
    for ref in result.stdout.splitlines():
        short = ref.rsplit("/", 1)[-1] if "/" in ref else ref
        # Strip "origin/" prefix for remote refs
        if ref.startswith("refs/remotes/origin/"):
            short = ref[len("refs/remotes/origin/"):]
        elif ref.startswith("refs/heads/"):
            short = ref[len("refs/heads/"):]
        if pattern.match(short):
            names.add(short)
    return sorted(names)


def _pick_upgrade_refs(
    repo_path: Path,
    env_branch: str,
) -> tuple[str, str, str, str] | None:
    """Pick the upgrade to analyze.

    Returns (state, branch_name, base_sha, head_sha) where state is:
      - "active" — the newest `v<version>-<env>` branch has unmerged commits.
      - "merged" — no active branch; fall back to the most recent merged
        upgrade on the env branch.
    Returns None if no upgrade evidence is found at all.

    Approach:
      1. Scan `origin/<env>` history for every merge/squash commit whose
         subject mentions a branch of the form ``v<version>-<env_branch>``.
         These are the merged upgrades (whether or not their source
         branches still exist).
      2. Scan local + remote refs for `v<version>-<env_branch>` branches.
         For each, decide:
            - merged      → matches a name found in step 1.
            - active      → not merged AND tip timestamp ≥ newest merged tip.
            - stale       → not merged AND older than newest merged tip.
      3. Pick newest active if any; otherwise newest merged (falling back
         to env history when no surviving branch represents it).
    """
    merged_on_env = _list_merged_upgrades_on_env(repo_path, env_branch)
    merged_by_name = {m["name"]: m for m in merged_on_env}
    newest_merged_ts = max((m["merge_ts"] for m in merged_on_env), default=0)

    branches = _list_upgrade_branches(repo_path, env_branch)
    active: list[dict] = []
    stale: list[dict] = []

    for b in branches:
        try:
            tip_sha = _rev_parse(repo_path, b)
            tip_ts = int(subprocess.run(
                ["git", "-C", str(repo_path), "show", "-s", "--format=%ct", tip_sha],
                capture_output=True, text=True, check=True,
            ).stdout.strip() or 0)
        except (subprocess.CalledProcessError, ValueError):
            continue
        if b in merged_by_name:
            continue  # already represented in merged_on_env
        if tip_ts >= newest_merged_ts:
            active.append({"name": b, "tip_sha": tip_sha, "tip_ts": tip_ts})
        else:
            stale.append({"name": b, "tip_ts": tip_ts})

    for s in stale:
        console.print(
            f"  [dim]Ignoring stale upgrade branch {s['name']} "
            f"(older than last merged upgrade)[/dim]"
        )

    if active:
        pick = max(active, key=lambda c: c["tip_ts"])
        # Base = current env tip (what's deployed now).
        try:
            env_tip = _rev_parse(repo_path, env_branch)
        except subprocess.CalledProcessError:
            return None
        return "active", pick["name"], env_tip, pick["tip_sha"]

    if merged_on_env:
        pick = max(merged_on_env, key=lambda c: c["merge_ts"])
        return "merged", pick["name"], pick["parent_sha"], pick["merge_sha"]

    return None


def _list_merged_upgrades_on_env(
    repo_path: Path,
    env_branch: str,
) -> list[dict]:
    """Return every merged upgrade commit visible on ``origin/<env_branch>``.

    Matches commit subjects containing ``v<version>-<env_branch>`` — covers
    both regular merges (``Merge branch 'v2.1.1-dev' into 'dev'``) and
    GitLab squash-merges, which include the source branch name in their
    subject. Returns a list of dicts with keys:

        name        — the ``v<version>-<env_branch>`` branch name
        merge_sha   — the commit on env that landed the upgrade
        merge_ts    — committer timestamp of that commit
        parent_sha  — first parent (the base of the upgrade)
    """
    import re as _re
    pattern = _re.compile(
        rf"\b(v\d+(?:\.\d+)+-{_re.escape(env_branch)})\b"
    )

    env_ref = f"origin/{env_branch}"
    try:
        subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", env_ref],
            capture_output=True, check=True,
        )
    except subprocess.CalledProcessError:
        env_ref = env_branch

    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "log", env_ref,
             "-n", "500", "--format=%H%x09%ct%x09%s"],
            capture_output=True, text=True, check=True,
        )
    except subprocess.CalledProcessError:
        return []

    upgrades: list[dict] = []
    for line in result.stdout.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        sha, ts, subject = parts
        m = pattern.search(subject)
        if not m:
            continue
        try:
            parent = subprocess.run(
                ["git", "-C", str(repo_path), "rev-parse", f"{sha}^"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
        except subprocess.CalledProcessError:
            continue
        try:
            merge_ts = int(ts)
        except ValueError:
            merge_ts = 0
        upgrades.append({
            "name": m.group(1),
            "merge_sha": sha,
            "merge_ts": merge_ts,
            "parent_sha": parent,
        })
    return upgrades


def _rev_parse(repo_path: Path, ref: str) -> str:
    """Resolve any ref/branch/tag to a commit SHA.

    Prefers ``origin/<ref>`` when it exists so we never get a stale local
    branch that hasn't been updated since the last fetch. Falls back to
    the bare ``ref`` for SHAs, tags, MR refs, etc. that don't live on origin.
    """
    for candidate in (f"origin/{ref}", ref):
        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", candidate],
            capture_output=True, text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise subprocess.CalledProcessError(
        128, ["git", "rev-parse", ref],
        stderr=f"Could not resolve ref '{ref}' in {repo_path}",
    )


def _get_version_from_env_vars(repo_path: Path, ref: str) -> str:
    """Read K8S_GIT_BRANCH from k8s-configs/base/env_vars at the given ref."""
    return _read_env_var(repo_path, ref, "K8S_GIT_BRANCH") or "unknown"


def _read_env_var(repo_path: Path, ref: str, name: str) -> str | None:
    """Read a variable from k8s-configs/base/env_vars at the given ref."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "show",
             f"{ref}:k8s-configs/base/env_vars"],
            capture_output=True, text=True, check=True,
        )
        for line in result.stdout.splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except subprocess.CalledProcessError:
        pass
    return None


def _lookup_customer_gotcha_url(*, csr_path: Path, ref: str) -> str | None:
    """Look up the customer's Confluence gotcha page URL from the bundled JSON.

    Both the short name and the primary region are derived from
    ``PRIMARY_TENANT_DOMAIN`` in the CSR's k8s-configs/base/env_vars
    (e.g. ``kingfisherplc.eu1.ping.cloud`` → short=``kingfisherplc``,
    region=``eu1``, key=``kingfisherplc-eu1``). The ``-c`` folder name
    is not used here — it often differs from the short name
    (e.g. folder ``kingfisher`` vs. short name ``kingfisherplc``;
    folder ``wu-eu1`` vs. short name ``wu``).
    """
    from importlib.resources import files

    domain = _read_env_var(csr_path, ref, "PRIMARY_TENANT_DOMAIN")
    if not domain:
        return None
    parts = domain.split(".")
    if len(parts) < 2:
        return None
    short_name, region = parts[0], parts[1]
    key = f"{short_name}-{region}"

    try:
        data = json.loads(
            files("p1as_ai_upgrade_assistant.data")
            .joinpath("customer_gotchas.json")
            .read_text()
        )
    except (FileNotFoundError, json.JSONDecodeError) as e:
        log.warning("Could not load customer_gotchas.json: %s", e)
        return None
    return data.get(key)


def _write_findings(findings_dir: Path, r: PipelineResult) -> None:
    """Write pre-computed findings as separate files."""
    if r.manifest_summary:
        (findings_dir / "manifest-summary.md").write_text(r.manifest_summary)
    if r.manifest_diff:
        (findings_dir / "manifest-diff.md").write_text(r.manifest_diff)
    if r.stale_patches_report:
        (findings_dir / "stale-patches.md").write_text(r.stale_patches_report)
    if r.missing_vars_report:
        (findings_dir / "missing-vars.md").write_text(r.missing_vars_report)
    if r.custom_patches:
        (findings_dir / "customer-patches.md").write_text(r.custom_patches)
    if r.profile_diff:
        (findings_dir / "profile-diff.md").write_text(r.profile_diff)


if __name__ == "__main__":
    main()
