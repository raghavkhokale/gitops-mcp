"""Load the beops upgrade script source for the target version.

Primary path: we are expected to be invoked from within a checkout of
``p1as-upgrades`` (the engineer's working repo). Walking up from the
current working directory locates that repo, and its **currently
checked-out branch** is the authoritative source for both the script
itself and the ``SUPPORTED_UPGRADE_VERSIONS`` list — no remote-branch
guessing required.

Fallback path: if no local checkout is detected (e.g. the tool is run
from an unrelated cwd), we fall back to a fresh clone under the per-run
work directory and try to resolve the ref by matching on the caller's
``target_version`` hint.

Everything is read straight out of the git object database via
``git show`` — no checkout, no working-tree changes.
"""

from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .prompt import _find_upgrades_clone, _list_tree, _run_git

log = logging.getLogger(__name__)

_SCRIPT_ROOT = "upgrade-scripts/beops-scripts"
_REPO_OPERATIONS_PATH = f"{_SCRIPT_ROOT}/modules/repo_operations.py"


def find_local_p1as_upgrades(start: Path | None = None) -> tuple[Path, str] | None:
    """Walk up from ``start`` (default: cwd) looking for a p1as-upgrades checkout.

    Returns ``(repo_path, current_branch)`` or ``None`` if no matching
    git repo is found. The repo is matched by its ``origin`` URL ending
    with ``/p1as-upgrades(.git)``. ``current_branch`` comes straight
    from ``git symbolic-ref HEAD`` — whatever the engineer is on *is*
    the authoritative source for this run.
    """
    start = (start or Path.cwd()).resolve()
    for candidate in [start, *start.parents]:
        if not (candidate / ".git").exists():
            continue
        try:
            url = subprocess.check_output(
                ["git", "-C", str(candidate), "config", "--get", "remote.origin.url"],
                text=True, stderr=subprocess.DEVNULL,
            ).strip()
        except subprocess.CalledProcessError:
            continue
        if not re.search(r"/p1as-upgrades(\.git)?/?$", url):
            continue

        # Prefer the symbolic branch name; fall back to the raw SHA if detached.
        branch = subprocess.run(
            ["git", "-C", str(candidate), "symbolic-ref", "--short", "-q", "HEAD"],
            capture_output=True, text=True,
        ).stdout.strip()
        if not branch:
            branch = subprocess.check_output(
                ["git", "-C", str(candidate), "rev-parse", "HEAD"],
                text=True,
            ).strip()
        return candidate, branch
    return None


def _resolve_script_source(
    work_dir: Path | None,
    target_version_hint: str | None,
) -> tuple[Path, str] | None:
    """Resolve ``(repo_path, ref)`` for reading the script + version list.

    Priority:
      1. Local ``p1as-upgrades`` checkout detected by walking up from cwd.
         Ref = the currently checked-out branch.
      2. Fallback: the clone under ``work_dir/repos/`` (cloned by the
         ensure-referenced-repos pass). Ref = best-match remote branch
         for the target version hint.
    """
    local = find_local_p1as_upgrades()
    if local is not None:
        repo, branch = local
        log.info("Using local p1as-upgrades checkout at %s (branch %s)", repo, branch)
        return repo, branch

    if work_dir is None:
        return None
    repo = _find_upgrades_clone(work_dir)
    if repo is None:
        return None

    # Remote-branch guess for the clone-fallback path.
    candidates: list[str] = []
    if target_version_hint:
        tgt = target_version_hint.lstrip("v")
        parts = tgt.split(".")
        if len(parts) >= 2:
            major_minor = f"v{parts[0]}.{parts[1]}"
            candidates.extend([
                f"origin/{major_minor}-dev-branch",
                f"origin/{major_minor}-release-branch",
            ])
    candidates.extend(["origin/master", "origin/main"])
    for candidate in candidates:
        if _run_git(repo, "rev-parse", "--verify", "--quiet", candidate) is not None:
            log.info("Using cloned p1as-upgrades at %s (ref %s)", repo, candidate)
            return repo, candidate
    return None


def load_supported_upgrade_versions(
    work_dir: Path | None,
    target_version_hint: str | None = None,
) -> list[str]:
    """Parse ``SUPPORTED_UPGRADE_VERSIONS`` from ``repo_operations.py``.

    Reads from the local p1as-upgrades checkout when present, otherwise
    from a fallback clone. Returns ``[]`` if nothing can be resolved.
    """
    resolved = _resolve_script_source(work_dir, target_version_hint)
    if resolved is None:
        return []
    repo, ref = resolved
    content = _run_git(repo, "show", f"{ref}:{_REPO_OPERATIONS_PATH}")
    if content is None:
        log.warning(
            "%s not found at %s in %s — cannot parse SUPPORTED_UPGRADE_VERSIONS",
            _REPO_OPERATIONS_PATH, ref, repo,
        )
        return []
    m = re.search(
        r"SUPPORTED_UPGRADE_VERSIONS\s*=\s*\[(.*?)\]",
        content,
        flags=re.DOTALL,
    )
    if not m:
        log.warning("SUPPORTED_UPGRADE_VERSIONS not found in %s@%s", _REPO_OPERATIONS_PATH, ref)
        return []
    versions = re.findall(r'["\']([^"\']+)["\']', m.group(1))
    log.info("Parsed SUPPORTED_UPGRADE_VERSIONS from %s@%s: %s", repo.name, ref, versions)
    return versions


@dataclass
class UpgradeScriptBundle:
    """Files pulled from the beops-scripts directory at a given ref."""

    ref: str
    files: dict[str, str] = field(default_factory=dict)  # repo-rel path → text

    def total_chars(self) -> int:
        """Return the total character count across all loaded files."""
        return sum(len(v) for v in self.files.values())


def load_upgrade_script(
    target_version: str,
    work_dir: Path | None = None,
) -> UpgradeScriptBundle | None:
    """Load ``03-upgrade.py`` and its ``modules/`` helpers.

    Reads from the local p1as-upgrades checkout (current branch) when
    present, otherwise from a freshly-cloned fallback. Returns ``None``
    if no source can be resolved.
    """
    resolved = _resolve_script_source(work_dir, target_version)
    if resolved is None:
        return None
    repo, ref = resolved

    files = _list_tree(repo, ref, _SCRIPT_ROOT)
    keep_exts = (".py", ".sh")
    skip_dirs = ("/tests/", "/logs/", "/output/", "/__pycache__/", "/input/")
    wanted = [
        p for p in files
        if p.endswith(keep_exts)
        and not any(s in p for s in skip_dirs)
    ]

    bundle = UpgradeScriptBundle(ref=ref)
    for path in wanted:
        content = _run_git(repo, "show", f"{ref}:{path}")
        if content is not None:
            bundle.files[path] = content

    log.info(
        "Loaded %d script file(s) from %s@%s (%d chars total)",
        len(bundle.files), repo.name, ref, bundle.total_chars(),
    )
    return bundle if bundle.files else None


def write_script_bundle(bundle: UpgradeScriptBundle, dest_dir: Path) -> Path:
    """Write a script bundle to ``dest_dir/upgrade-script/`` and return the root."""
    root = dest_dir / "upgrade-script"
    root.mkdir(parents=True, exist_ok=True)
    for rel_path, content in bundle.files.items():
        flat = rel_path
        if flat.startswith(_SCRIPT_ROOT + "/"):
            flat = flat[len(_SCRIPT_ROOT) + 1:]
        target = root / flat
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    (root / ".ref").write_text(bundle.ref + "\n")
    return root
