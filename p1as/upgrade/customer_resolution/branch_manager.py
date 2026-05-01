"""Git branch management for customer repos.

IMPORTANT: This module reads files from branches WITHOUT checking them out.
The upgrade script (03-upgrade.py) may leave uncommitted changes in the working
directory, so we cannot switch branches. All file reads use git tree traversal
(git show / gitpython's blob access) to read from any branch non-destructively.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from git import Repo, GitCommandError

log = logging.getLogger(__name__)

# Default customer repos root
DEFAULT_CUSTOMERS_ROOT = Path.home() / "pingcloud" / "customers"

# Valid environment branch names
VALID_BRANCHES = ["dev", "test", "stage", "master", "customer-hub"]


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a version string like 'v2.1.1' into a comparable tuple."""
    cleaned = version_str.lstrip("v").split("-")[0]
    parts = []
    for part in cleaned.split("."):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def parse_env_vars(content: str) -> dict[str, str]:
    """Parse a shell-style env_vars file into a dict."""
    result: dict[str, str] = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:]
        match = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line)
        if match:
            key = match.group(1)
            value = match.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            result[key] = value
    return result


def get_customer_paths(
    customer: str,
    customers_root: Path = DEFAULT_CUSTOMERS_ROOT,
) -> tuple[Path, Path]:
    """Return (csr_path, pr_path) for a customer."""
    csr = customers_root / customer / "cluster-state-repo"
    pr = customers_root / customer / "profile-repo"
    return csr, pr


def fetch_latest(repo_path: Path) -> bool:
    """Fetch latest from remote without checking out or modifying working directory."""
    if not repo_path.exists():
        return False
    repo = Repo(repo_path)
    try:
        repo.git.fetch("--all")
        log.info("Fetched latest in %s", repo_path.name)
        return True
    except GitCommandError as e:
        log.warning("Failed to fetch in %s: %s", repo_path, e)
        return False


def get_file_from_branch(repo_path: Path, branch: str, file_path: str) -> str | None:
    """Read a file from a branch WITHOUT checking it out."""
    repo = Repo(repo_path)
    try:
        commit = _resolve_branch(repo, branch)
        blob = commit.tree / file_path
        return blob.data_stream.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def list_files_from_branch(repo_path: Path, branch: str, directory: str = "") -> list[str]:
    """List files at a branch/directory WITHOUT checking it out."""
    repo = Repo(repo_path)
    try:
        commit = _resolve_branch(repo, branch)
        tree = commit.tree / directory if directory else commit.tree
        return [item.path for item in tree.traverse() if hasattr(item, "data_stream")]
    except Exception:
        return []


def list_dirs_from_branch(repo_path: Path, branch: str, directory: str = "") -> list[str]:
    """List immediate subdirectories at a branch/directory WITHOUT checking it out."""
    repo = Repo(repo_path)
    try:
        commit = _resolve_branch(repo, branch)
        tree = commit.tree / directory if directory else commit.tree
        return [item.name for item in tree.trees]
    except Exception:
        return []


def get_current_version(repo_path: Path, branch: str) -> str:
    """Read the current version from K8S_GIT_BRANCH in base env_vars.

    Uses local branch first — the local copy reflects what is actually deployed.
    Remote may have been updated by the upgrade workflow before the MR is merged.
    """
    repo = Repo(repo_path)
    try:
        commit = _resolve_branch_local_first(repo, branch)
        blob = commit.tree / "k8s-configs/base/env_vars"
        content = blob.data_stream.read().decode("utf-8", errors="replace")
        version = parse_env_vars(content).get("K8S_GIT_BRANCH", "")
        if version:
            return version
    except Exception:
        pass

    # Fallback: version.txt (also local-first)
    try:
        commit = _resolve_branch_local_first(repo, branch)
        blob = commit.tree / "version.txt"
        return blob.data_stream.read().decode("utf-8", errors="replace").strip()
    except Exception:
        pass

    return ""


def is_mr_ref(ref: str) -> bool:
    """Return True if ref looks like a GitLab MR reference: 'mr/86' or '!86'."""
    return bool(re.match(r'^(mr/|!)\d+$', ref.strip()))


def resolve_mr_ref(repo_path: Path, mr_ref: str, target_branch: str) -> tuple[str, str]:
    """Fetch a GitLab MR ref and return (merge_base_sha, mr_head_sha).

    Fetches refs/merge-requests/<N>/head from the remote, then computes the
    merge base between the MR head and the target branch. The merge base is
    the exact commit the target branch was at when the MR diverged — any
    commits pushed to the target branch after that point are excluded.

    Args:
        repo_path: Path to the local git repository.
        mr_ref: MR reference like 'mr/86' or '!86'.
        target_branch: The branch the MR targets (e.g. 'master').

    Returns:
        Tuple of (merge_base_sha, mr_head_sha).

    Raises:
        ValueError: If the MR ref format is invalid.
        RuntimeError: If the fetch or merge-base computation fails.
    """
    m = re.match(r'^(?:mr/|!)(\d+)$', mr_ref.strip())
    if not m:
        raise ValueError(
            f"Invalid MR ref format: '{mr_ref}'. Use 'mr/86' or '!86'."
        )
    mr_number = m.group(1)
    repo = Repo(repo_path)

    # Fetch the MR ref from the remote into a local tracking ref
    remote_ref = f"refs/merge-requests/{mr_number}/head"
    local_ref = f"refs/remotes/origin/mr/{mr_number}"
    ref_fetched = False
    try:
        repo.git.fetch("origin", f"{remote_ref}:{local_ref}")
        log.info("Fetched MR %s from remote", mr_number)
        ref_fetched = True
    except GitCommandError:
        log.info(
            "MR !%s ref not found on remote (likely garbage-collected after merge). "
            "Falling back to merge commit search on '%s'.",
            mr_number, target_branch,
        )

    target_commit = _resolve_branch(repo, target_branch)

    if not ref_fetched:
        # GitLab cleans up refs/merge-requests/N/head after merge.
        # Try refs/merge-requests/N/merge which is kept longer.
        result = _find_mr_refs_from_merge_ref(repo, mr_number)
        if result is not None:
            return result

        # Last resort: scan merge commit bodies for "See merge request ...!N"
        result = _find_mr_from_commit_body(repo, mr_number, target_branch)
        if result is not None:
            return result

        raise RuntimeError(
            f"Could not resolve MR !{mr_number}: refs are garbage-collected "
            f"and no merge commit found on '{target_branch}'.\n"
            f"Use --csr-base-ref and --csr-head-ref with the commit SHAs instead."
        )

    mr_head_sha = repo.commit(local_ref).hexsha

    # Detect whether the MR has already been merged into the target branch.
    # git merge-base --is-ancestor exits 0 if mr_head is already in the target history.
    try:
        repo.git.merge_base("--is-ancestor", mr_head_sha, target_commit.hexsha)
        already_merged = True
    except GitCommandError:
        already_merged = False

    if already_merged:
        # The MR is merged. Find the merge commit on the target branch that has
        # mr_head_sha as one of its parents — its first parent is the exact state
        # of the target branch just before the merge.
        log_output = repo.git.log(
            "--merges", "--format=%H %P", target_commit.hexsha
        )
        for line in log_output.splitlines():
            parts = line.strip().split()
            # parts[0] = merge commit SHA, parts[1:] = parent SHAs
            if len(parts) >= 2 and mr_head_sha in parts[1:]:
                base_sha = parts[1]  # first parent = target branch before the merge
                return base_sha, mr_head_sha

        raise RuntimeError(
            f"MR !{mr_number} is already merged but the merge commit could not be "
            f"found. This can happen with squash merges. "
            f"Specify --csr-base-ref <commit> manually to set the base."
        )
    else:
        # MR is not yet merged — use the merge base (fork point from target branch).
        try:
            base_sha = repo.git.merge_base(
                mr_head_sha, target_commit.hexsha
            ).strip()
        except GitCommandError as e:
            raise RuntimeError(
                f"Could not compute merge base between MR !{mr_number} "
                f"and '{target_branch}': {e}"
            )
        return base_sha, mr_head_sha


def _find_mr_refs_from_merge_ref(
    repo: Repo, mr_number: str,
) -> tuple[str, str] | None:
    """Try fetching ``refs/merge-requests/N/merge`` for a merged MR.

    GitLab keeps this ref for merged MRs even after the ``/head`` ref is
    garbage-collected. The merge commit's parents give us:
        parent[0] = base (target branch state before the merge)
        parent[1] = head (MR branch tip)

    Returns (base_sha, mr_head_sha) or None if the ref doesn't exist.
    """
    local_ref = f"refs/remotes/origin/mr/{mr_number}/merge"
    try:
        repo.git.fetch(
            "origin",
            f"refs/merge-requests/{mr_number}/merge:{local_ref}",
        )
    except GitCommandError:
        return None

    try:
        merge_commit = repo.commit(local_ref)
        if len(merge_commit.parents) >= 2:
            base_sha = merge_commit.parents[0].hexsha
            mr_head = merge_commit.parents[1].hexsha
            log.info(
                "Resolved MR !%s via merge ref: base %s, head %s",
                mr_number, base_sha[:8], mr_head[:8],
            )
            return base_sha, mr_head
    except Exception as e:
        log.warning("Failed to read merge ref for MR !%s: %s", mr_number, e)

    return None


def _find_mr_from_commit_body(
    repo: Repo, mr_number: str, target_branch: str,
) -> tuple[str, str] | None:
    """Find a merged MR by searching commit bodies for the MR number.

    GitLab appends ``See merge request <project>!<N>`` to every merge
    commit body. This works even when ``refs/merge-requests/N/*`` refs
    have been garbage-collected.

    Returns (base_sha, mr_head_sha) or None.
    """
    target_commit = _resolve_branch(repo, target_branch)
    if target_commit is None:
        return None

    try:
        log_output = repo.git.log(
            "--merges", "--format=%H %P%n%B%n---END---",
            target_commit.hexsha, "--",
        )
    except GitCommandError:
        return None

    current_sha = None
    current_parents: list[str] = []
    body_lines: list[str] = []

    for line in log_output.splitlines():
        if line == "---END---":
            # Check if this commit's body mentions our MR
            body = "\n".join(body_lines)
            if f"!{mr_number}" in body and "See merge request" in body:
                if len(current_parents) >= 2:
                    log.info(
                        "Resolved MR !%s from commit body: merge %s, base %s, head %s",
                        mr_number, current_sha[:8] if current_sha else "?",
                        current_parents[0][:8], current_parents[1][:8],
                    )
                    return current_parents[0], current_parents[1]
            current_sha = None
            current_parents = []
            body_lines = []
        elif current_sha is None:
            # First line after ---END---: "<merge_sha> <parent1> <parent2>"
            parts = line.split()
            if len(parts) >= 3:
                current_sha = parts[0]
                current_parents = parts[1:]
        else:
            body_lines.append(line)

    return None


def _extract_gitlab_host_and_project(remote_url: str) -> tuple[str | None, str | None]:
    """Extract the GitLab host and project path from a remote URL.

    Handles formats:
        git@gitlab.corp.pingidentity.com:group/subgroup/repo.git
        ssh://git@gitlab.corp.pingidentity.com/group/subgroup/repo.git
        https://profiles.devops.ping.cloud/group/subgroup/repo.git
    """
    # SCP-style: git@host:path.git
    m = re.match(r'^git@([^:]+):(.+?)(?:\.git)?$', remote_url)
    if m:
        return m.group(1), m.group(2)
    # SSH URI: ssh://git@host/path.git
    m = re.match(r'^ssh://git@([^/]+)/(.+?)(?:\.git)?$', remote_url)
    if m:
        return m.group(1), m.group(2)
    # HTTPS: https://host/path.git
    m = re.match(r'^https?://([^/]+)/(.+?)(?:\.git)?$', remote_url)
    if m:
        return m.group(1), m.group(2)
    return None, None


def _extract_gitlab_project_path(remote_url: str) -> str | None:
    """Extract the GitLab project path from a remote URL."""
    _, project_path = _extract_gitlab_host_and_project(remote_url)
    return project_path


def get_version_from_ref(repo_path: Path, ref: str) -> str:
    """Read the version from any git ref (tag, commit hash, or branch name).

    Unlike get_current_version, this resolves the ref directly without any
    local-vs-remote preference logic — the caller has already specified the
    exact ref they want.
    """
    repo = Repo(repo_path)
    try:
        commit = repo.commit(ref)
        blob = commit.tree / "k8s-configs/base/env_vars"
        content = blob.data_stream.read().decode("utf-8", errors="replace")
        version = parse_env_vars(content).get("K8S_GIT_BRANCH", "")
        if version:
            return version
    except Exception:
        pass
    try:
        commit = repo.commit(ref)
        blob = commit.tree / "version.txt"
        return blob.data_stream.read().decode("utf-8", errors="replace").strip()
    except Exception:
        pass
    return ""


_UPGRADE_BRANCH_VERSION_RE = re.compile(r"^v\d+(?:\.\d+)+$")


def _is_upgrade_branch(branch: str, environment: str) -> bool:
    """Return True if ``branch`` is an upgrade branch for ``environment``.

    Matches names like ``v2.1.1-dev``, ``v2.2.0-master``, or
    ``v2.2.0-customer-hub`` but NOT unrelated branches that happen to
    end with ``-dev`` (e.g., ``virtual-host-dev``).

    The upgrade script creates branches with the format
    ``v<version>-<environment-branch>`` where the version prefix is a
    dotted numeric string (``v2.1.1``, ``v2.2.0``).
    """
    suffix = f"-{environment}"
    if not branch.endswith(suffix):
        return False
    prefix = branch[: -len(suffix)]
    return bool(_UPGRADE_BRANCH_VERSION_RE.match(prefix))


def detect_upgraded_branch(repo_path: Path, environment: str) -> str | None:
    """Detect the upgraded branch created by the upgrade script.

    The upgrade script creates branches like ``v2.1.1-dev`` or ``v2.2.0-master``.
    Uses strict regex matching to avoid false positives like ``virtual-host-dev``.
    Picks the highest version when multiple upgrade branches exist locally.
    """
    if not repo_path.exists():
        return None
    repo = Repo(repo_path)
    all_refs = _get_all_branch_names(repo)

    candidates = [b for b in all_refs if _is_upgrade_branch(b, environment)]
    if not candidates:
        return None

    candidates.sort(key=lambda b: parse_version(b.split("-")[0]), reverse=True)
    return candidates[0]



def extract_version_from_branch(branch_name: str) -> str | None:
    """Extract the version from an upgraded branch name.

    'v2.1.1-master' -> 'v2.1.1'
    'v2.2.0-dev'    -> 'v2.2.0'
    """
    if not branch_name or not branch_name.startswith("v"):
        return None
    for env in VALID_BRANCHES:
        suffix = f"-{env}"
        if branch_name.endswith(suffix):
            return branch_name[: -len(suffix)]
    return None


def _get_all_branch_names(repo: Repo) -> set[str]:
    """Get all branch names (local + remote)."""
    all_refs = set()
    for head in repo.heads:
        all_refs.add(head.name)
    for remote in repo.remotes:
        for ref in remote.refs:
            name = ref.name.split("/", 1)[-1] if "/" in ref.name else ref.name
            all_refs.add(name)
    return all_refs


def _resolve_branch_local_first(repo: Repo, branch: str):
    """Resolve a branch preferring the LOCAL copy over remote.

    Used for the current (baseline) branch, where local reflects what is
    actually deployed. Remote may have been updated by the upgrade workflow.
    """
    for head in repo.heads:
        if head.name == branch:
            return head.commit
    for remote in repo.remotes:
        try:
            return repo.commit(f"{remote.name}/{branch}")
        except Exception:
            continue
    return repo.commit(branch)


def _resolve_branch(repo: Repo, branch: str):
    """Resolve a branch name to a commit without checking it out.

    Prefers remote (most up to date) unless branch only exists locally
    (e.g., upgrade branches created by 03-upgrade.py before being pushed).
    """
    for remote in repo.remotes:
        try:
            return repo.commit(f"{remote.name}/{branch}")
        except Exception:
            continue
    if branch in [h.name for h in repo.heads]:
        return repo.heads[branch].commit
    return repo.commit(branch)
