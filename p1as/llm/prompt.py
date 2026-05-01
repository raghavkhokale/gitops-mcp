"""Helpers for loading the official P1AS upgrade guide.

The upgrade guide lives in the ``p1as-upgrades`` repo and provides
expected behavior, required manual steps, and version-specific
guidance that the Copilot analysis cross-references against its
findings.

Per the tool's design, everything except the customer's cluster-state-repo
and profile-repo must be sourced directly from the remote. The
``p1as-upgrades`` repo is cloned fresh into the per-run work directory
(see :mod:`p1as_ai_upgrade_assistant.workspace`), and this module reads
the guide straight out of that clone's git object database using
``git show <ref>:<path>`` — no checkout, so no engineer's local
working tree is ever mutated.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)

_UPGRADES_REPO_NAME = "p1as-upgrades"


def _find_upgrades_clone(work_dir: Path) -> Path | None:
    """Locate the p1as-upgrades clone under ``work_dir/repos/``.

    ``workspace._repo_dir_name`` derives the clone directory from the full
    remote path (e.g. ``ping-cloud-private-tenant_p1as-upgrades``), so we
    can't hard-code a directory name. Instead, find the clone whose
    ``origin`` URL ends with ``/p1as-upgrades(.git)``.
    """
    repos_dir = work_dir / "repos"
    if not repos_dir.exists():
        return None
    for child in repos_dir.iterdir():
        if not (child / ".git").exists():
            continue
        url = _run_git(child, "remote", "get-url", "origin")
        if url is None:
            continue
        url = url.strip().rstrip("/")
        if url.endswith(f"/{_UPGRADES_REPO_NAME}.git") or url.endswith(f"/{_UPGRADES_REPO_NAME}"):
            return child
    return None


def _run_git(repo: Path, *args: str, timeout: int = 30) -> str | None:
    """Run a git command in ``repo`` and return stdout, or None on failure."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, check=True, timeout=timeout,
        )
        return result.stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None


def _resolve_branch_ref(repo: Path, target_version: str) -> str | None:
    """Resolve the best remote ref for the target version.

    Prefers ``origin/vX.Y-release-branch``, falls back to
    ``origin/vX.Y-dev-branch``, then ``origin/master``.
    """
    tgt = target_version.lstrip("v")
    tgt_parts = tgt.split(".")
    if len(tgt_parts) >= 2:
        major_minor = f"v{tgt_parts[0]}.{tgt_parts[1]}"
    else:
        major_minor = f"v{tgt}"

    for candidate in (
        f"origin/{major_minor}-release-branch",
        f"origin/{major_minor}-dev-branch",
        "origin/master",
        "origin/main",
    ):
        if _run_git(repo, "rev-parse", "--verify", "--quiet", candidate) is not None:
            return candidate
    return None


def _list_tree(repo: Path, ref: str, subdir: str) -> list[str]:
    """Return file paths under ``subdir`` at ``ref`` (no leading dir)."""
    out = _run_git(repo, "ls-tree", "-r", "--name-only", ref, "--", f"{subdir}/")
    if out is None:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def load_upgrade_doc(
    current_version: str,
    target_version: str,
    work_dir: Path | None = None,
) -> str | None:
    """Load the official upgrade guide for the given version pair.

    Reads the guide from the freshly-cloned ``p1as-upgrades`` repo in the
    per-run work directory. Uses ``git show`` to read file contents at the
    appropriate remote branch ref without performing a checkout.

    Args:
        current_version: e.g. ``"2.1"`` or ``"v2.1.1"`` (source version).
        target_version: e.g. ``"2.1.1"`` or ``"v2.2.0"`` (target version).
        work_dir: per-run work directory. The cloned repo is expected at
            ``work_dir/repos/p1as-upgrades``. If ``None``, returns ``None``.

    Returns:
        Markdown content of the upgrade guide, or ``None`` if not found.
    """
    if work_dir is None:
        log.debug("load_upgrade_doc called without work_dir; skipping")
        return None

    repo = _find_upgrades_clone(work_dir)
    if repo is None:
        log.debug("p1as-upgrades clone not found under %s/repos", work_dir)
        return None

    ref = _resolve_branch_ref(repo, target_version)
    if ref is None:
        log.debug("No remote ref resolved for target %s in %s", target_version, repo)
        return None
    log.info("Reading upgrade guide from %s in %s", ref, repo)

    src = current_version.lstrip("v")
    tgt = target_version.lstrip("v")
    tgt_parts = tgt.split(".")

    # Try version-specific directory first (e.g. v2.1.1/), then major.minor (v2.1/).
    subdirs: list[str] = [f"v{tgt}"]
    if len(tgt_parts) >= 2:
        subdirs.append(f"v{tgt_parts[0]}.{tgt_parts[1]}")

    candidates = [
        f"{src}To{tgt}Upgrade.md",
        f"{src}To{tgt} Upgrade.md",
        f"{src}to{tgt}Upgrade.md",
        f"{src}to{tgt} Upgrade.md",
    ]
    src_short = ".".join(src.split(".")[:3])
    if src_short != src:
        candidates.extend([
            f"{src_short}To{tgt}Upgrade.md",
            f"{src_short}To{tgt} Upgrade.md",
        ])

    for subdir in subdirs:
        files_in_subdir = _list_tree(repo, ref, subdir)
        if not files_in_subdir:
            continue

        # Exact-name matches first
        for candidate in candidates:
            path = f"{subdir}/{candidate}"
            if path in files_in_subdir:
                content = _run_git(repo, "show", f"{ref}:{path}")
                if content is not None:
                    log.info("Loaded upgrade doc: %s@%s (%d chars)", path, ref, len(content))
                    return content

        # Fallback: any *To*Upgrade*.md containing the short source version in its name
        for path in files_in_subdir:
            name = path.rsplit("/", 1)[-1]
            if (
                name.endswith(".md")
                and "To" in name
                and "Upgrade" in name
                and src_short in name
            ):
                content = _run_git(repo, "show", f"{ref}:{path}")
                if content is not None:
                    log.info(
                        "Loaded upgrade doc (fallback match): %s@%s (%d chars)",
                        path, ref, len(content),
                    )
                    return content

    log.debug(
        "No matching upgrade doc found for %s → %s at %s",
        current_version, target_version, ref,
    )
    return None
