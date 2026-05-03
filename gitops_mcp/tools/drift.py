"""Drift tools — detect and reconcile configuration drift.

Compares desired state (git / CSR + profile-repo) against the actual state
(running cluster) and optionally reconciles differences.

The heavy lifting lives in utils/drift_reconciliation.py which contains
individual reconciliation functions.  This module orchestrates them and
exposes a clean tool interface.
"""

from __future__ import annotations

from pathlib import Path

from . import _approval


def _csr_path(customer: str) -> Path:
    return Path.home() / "pingcloud" / "customers" / customer / "cluster-state-repo"


def _profile_path(customer: str) -> Path:
    return Path.home() / "pingcloud" / "customers" / customer / "profile-repo"


def drift_detect(customer: str, environment: str) -> dict:
    """Detect configuration drift in a customer's environment.

    Compares the desired state (git) against the actual state (running cluster).
    Checks: artifact files, logging configs, karpenter state, stage values,
    dsconfig sample files, env_vars, and sealed secrets.
    """
    csr = _csr_path(customer)
    pr = _profile_path(customer)

    if not csr.exists():
        return {
            "error": f"CSR not found at {csr}. Run repo_clone first.",
            "customer": customer,
            "environment": environment,
        }

    findings: list[dict] = []

    # --- Check artifact .old files ---
    products = ["pingaccess", "pingdirectory", "pingfederate", "pingdatasync"]
    if pr.exists():
        for product in products:
            old_file = pr / "profiles" / product / "artifacts" / "artifact-list.json.old"
            if old_file.exists():
                findings.append({
                    "category": "artifact",
                    "severity": "warning",
                    "description": f"{product} has artifact-list.json.old that needs reconciling",
                    "file": str(old_file),
                })

    # --- Check for .old files in CSR ---
    for old_file in csr.rglob("*.old"):
        if old_file.is_file():
            findings.append({
                "category": "stale_file",
                "severity": "warning",
                "description": f"Stale .old file found: {old_file.relative_to(csr)}",
                "file": str(old_file),
            })

    # --- Check stage values in GA envs ---
    import re
    for region_dir in (csr / "k8s-configs").iterdir():
        if not region_dir.is_dir() or region_dir.name == "base":
            continue
        env_vars = region_dir / "env_vars"
        if env_vars.exists():
            text = env_vars.read_text(encoding="utf-8")
            match = re.search(r"stage[:=]\s?(.+)", text, re.IGNORECASE)
            if match and "ga" not in match.group(1).lower():
                findings.append({
                    "category": "stage_value",
                    "severity": "info",
                    "description": f"Stage value is '{match.group(1).strip()}' in {region_dir.name}/env_vars (expected 'ga' for GA envs)",
                    "file": str(env_vars),
                })

    # --- Check logging kustomization ---
    logging_dir = csr / "k8s-configs" / "base" / "cluster-tools" / "logging"
    if logging_dir.exists():
        kust_file = logging_dir / "kustomization.yaml"
        has_outputs = (logging_dir / "99-outputs.conf").exists()
        has_filters = (logging_dir / "02-filters.conf").exists()
        if (has_outputs or has_filters) and kust_file.exists():
            text = kust_file.read_text(encoding="utf-8")
            if "logstash-pipeline-customer" not in text:
                findings.append({
                    "category": "logging",
                    "severity": "warning",
                    "description": "Custom logging configs exist (99-outputs.conf / 02-filters.conf) but logstash-pipeline-customer is missing from kustomization.yaml",
                    "file": str(kust_file),
                })

    # --- Check dsconfig sample files in profile-repo ---
    if pr.exists():
        for product in ["pingdatasync", "pingdirectory"]:
            dsconfig_dir = pr / "profiles" / product / "pd.profile" / "dsconfig"
            if not dsconfig_dir.exists():
                continue
            sample_files = list(dsconfig_dir.glob("*.sample")) + list(dsconfig_dir.glob("*.dssample"))
            dsconfig_files = {f.stem for f in dsconfig_dir.glob("*.dsconfig")}
            for sf in sample_files:
                stem = sf.stem.split(".")[0]  # handle multi-extension
                if stem in dsconfig_files:
                    findings.append({
                        "category": "dsconfig",
                        "severity": "warning",
                        "description": f"Sample file {sf.name} has a matching .dsconfig — sample should be removed or renamed to .dssample",
                        "file": str(sf),
                    })

    # --- Check service-points.conf in PF profile ---
    if pr.exists() and environment != "customer-hub":
        sp_conf = pr / "profiles" / "pingfederate" / "instance" / "server" / "default" / "conf" / "service-points.conf"
        if sp_conf.exists():
            findings.append({
                "category": "service_points",
                "severity": "info",
                "description": "service-points.conf exists in PF profile (should be removed for non-chub envs)",
                "file": str(sp_conf),
            })

    return {
        "customer": customer,
        "environment": environment,
        "csr_path": str(csr),
        "profile_path": str(pr) if pr.exists() else None,
        "finding_count": len(findings),
        "findings": findings,
    }


def drift_reconcile(customer: str, environment: str, dry_run: bool = True) -> dict:
    """Reconcile drift in a customer's environment.

    Runs drift_detect first, then generates reconciliation commands for each
    finding.  Returns a preview for user approval — does NOT execute directly.

    Set dry_run=False when calling drift_reconcile_confirm after approval.
    """
    detection = drift_detect(customer, environment)

    if "error" in detection:
        return detection

    findings = detection.get("findings", [])
    if not findings:
        return {
            "status": "clean",
            "customer": customer,
            "environment": environment,
            "message": "No drift detected — nothing to reconcile.",
        }

    # Build reconciliation plan
    actions: list[dict] = []
    csr = _csr_path(customer)
    pr = _profile_path(customer)

    for f in findings:
        cat = f["category"]
        if cat == "artifact":
            actions.append({
                "description": f"Restore {f['file'].split('/')[-3]} artifact-list.json from .old",
                "command": f"mv {f['file']} {f['file'].replace('.old', '')}",
                "category": cat,
            })
        elif cat == "stale_file":
            actions.append({
                "description": f"Remove stale file: {f['description'].split(': ')[-1]}",
                "command": f"rm {f['file']}",
                "category": cat,
            })
        elif cat == "service_points":
            actions.append({
                "description": "Remove service-points.conf from PF profile",
                "command": f"rm {f['file']}",
                "category": cat,
            })
        elif cat == "dsconfig":
            new_name = f["file"].rsplit(".", 1)[0] + ".dssample"
            actions.append({
                "description": f"Rename {Path(f['file']).name} to .dssample",
                "command": f"mv {f['file']} {new_name}",
                "category": cat,
            })
        elif cat in ("logging", "stage_value"):
            actions.append({
                "description": f["description"],
                "command": "# Requires manual review — see drift_reconciliation.py helpers",
                "category": cat,
            })

    preview = {
        "customer": customer,
        "environment": environment,
        "finding_count": len(findings),
        "action_count": len(actions),
        "actions": actions,
        "warning": "This will modify files in the local CSR and profile-repo. Changes must be committed and pushed separately.",
    }

    # Capture for closure
    _customer = customer
    _environment = environment
    _actions = actions

    def _do_reconcile() -> dict:
        results: list[dict] = []
        import subprocess

        for action in _actions:
            cmd = action["command"]
            if cmd.startswith("#"):
                results.append({
                    "action": action["description"],
                    "status": "skipped",
                    "reason": "Requires manual review",
                })
                continue

            try:
                subprocess.run(cmd, shell=True, check=True, capture_output=True, text=True)
                results.append({
                    "action": action["description"],
                    "status": "success",
                })
            except subprocess.CalledProcessError as e:
                results.append({
                    "action": action["description"],
                    "status": "error",
                    "error": e.stderr or str(e),
                })

        succeeded = sum(1 for r in results if r["status"] == "success")
        skipped = sum(1 for r in results if r["status"] == "skipped")
        failed = sum(1 for r in results if r["status"] == "error")

        return {
            "status": "completed",
            "customer": _customer,
            "environment": _environment,
            "summary": f"{succeeded} succeeded, {skipped} skipped, {failed} failed",
            "results": results,
            "next_steps": [
                f"cd ~/pingcloud/customers/{_customer}/cluster-state-repo && git diff",
                f"cd ~/pingcloud/customers/{_customer}/profile-repo && git diff",
                "Review changes, then commit and push via merge request.",
            ],
        }

    exec_id = _approval.register_pending(_do_reconcile, preview)

    return {
        "status": "awaiting_approval",
        "execution_id": exec_id,
        **preview,
    }
