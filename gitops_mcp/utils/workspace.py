"""Manage repo locations for analysis.

CSR and profile-repo are read from the engineer's local clones under
``~/pingcloud/customers/<customer>/`` (the tool only ``git fetch``es to
update them — it never modifies the working tree).

All other reference repos (ping-cloud-base, p1as-*, etc.) are cloned
fresh from remote into a per-run temp dir and cleaned up at exit.
"""

from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)
LOCAL_CUSTOMERS_ROOT = Path.home() / "pingcloud" / "customers"

# No persistent cache — repos are cloned into a temp directory per run
# and cleaned up afterwards.

GITLAB_CORP = "gitlab.corp.pingidentity.com"
PROFILE_REPO_HOSTS = [
    "profiles.devops.ping.cloud",       # GA
    "profiles.devops-qa.ping.cloud",    # QA
]

# Repos the tool needs for its own operation (not discoverable from CSR alone)
ALWAYS_NEEDED: list[tuple[str, str]] = [
    (
        "p1as-upgrades",
        f"ssh://git@{GITLAB_CORP}/ping-cloud-private-tenant/p1as-upgrades.git",
    ),
]


@dataclass
class RepoSpec:
    """Describes a repo the tool needs on disk."""
    name: str
    remote_url: str
    local_path: Path
    _fallback_urls: list[str] | None = None


def _safe_dir_name(name: str) -> str:
    """Turn a repo name / URL path into a safe directory name."""
    return re.sub(r"[^\w.-]", "_", name)


def _normalize_to_ssh_url(url: str) -> str:
    """Normalize any git URL form to ``ssh://git@host/path.git``."""
    url = url.strip().rstrip("/")
    if url.startswith("oci://") or url.startswith("https://charts."):
        return ""
    if not url.endswith(".git"):
        url = url + ".git"

    m = re.match(r"^git@([^:]+):(.+)$", url)
    if m:
        return f"ssh://git@{m.group(1)}/{m.group(2)}"
    m = re.match(r"^ssh://git@([^/]+)/(.+)$", url)
    if m:
        return url
    m = re.match(r"^https?://([^/]+)/(.+)$", url)
    if m:
        return f"ssh://git@{m.group(1)}/{m.group(2)}"
    return ""


def _repo_name_from_url(ssh_url: str) -> str:
    """Extract the short repo name from a normalized SSH URL."""
    m = re.match(r"^ssh://git@[^/]+/(.+?)(?:\.git)?$", ssh_url)
    if not m:
        return ssh_url
    return m.group(1).rsplit("/", 1)[-1]


def _repo_dir_name(ssh_url: str) -> str:
    """Derive a directory name from a normalized SSH URL."""
    m = re.match(r"^ssh://git@([^/]+)/(.+?)(?:\.git)?$", ssh_url)
    if not m:
        return _safe_dir_name(ssh_url)
    return _safe_dir_name(m.group(2))



def customer_local_paths(customer: str) -> tuple[Path, Path]:
    """Return the engineer's local CSR and PR clone paths for a customer."""
    csr = LOCAL_CUSTOMERS_ROOT / customer / "cluster-state-repo"
    pr = LOCAL_CUSTOMERS_ROOT / customer / "profile-repo"
    return csr, pr


def _collect_env_vars_at_ref(repo_path: Path, ref: str) -> dict[str, str]:
    """Collect all env_vars values from a repo at the given ref."""
    env_vars: dict[str, str] = {}
    try:
        files = subprocess.run(
            ["git", "-C", str(repo_path), "ls-tree", "-r", "--name-only", ref],
            capture_output=True, text=True, check=True, timeout=30,
        ).stdout.splitlines()
    except subprocess.CalledProcessError:
        return env_vars

    for f in files:
        if not f.endswith("env_vars"):
            continue
        try:
            content = subprocess.run(
                ["git", "-C", str(repo_path), "show", f"{ref}:{f}"],
                capture_output=True, text=True, check=True, timeout=30,
            ).stdout
        except subprocess.CalledProcessError:
            continue
        for line in content.splitlines():
            m = re.match(
                r'^\s*([A-Z_][A-Z0-9_]*)\s*=\s*"?([^"\n#]*)"?',
                line.strip(),
            )
            if m:
                env_vars.setdefault(m.group(1), m.group(2).strip())
    return env_vars


def discover_referenced_repos(
    csr_path: Path,
    refs: list[str],
    work_dir: Path,
) -> list[RepoSpec]:
    """Discover git repos referenced by the CSR at the given refs.

    Looks at ``*_GIT_URL`` and ``*_REPO_URL`` env vars. Returns deduped
    :class:`RepoSpec` list (excluding customer CSR/PR).
    """
    if not csr_path.exists():
        return []

    discovered: dict[str, str] = {}

    for ref in refs:
        env_vars = _collect_env_vars_at_ref(csr_path, ref)
        for var_name, url in env_vars.items():
            if not (var_name.endswith("_GIT_URL") or var_name.endswith("_REPO_URL")):
                continue
            ssh_url = _normalize_to_ssh_url(url)
            if not ssh_url:
                continue
            if "gitlab" not in ssh_url.lower() and "github" not in ssh_url.lower():
                continue
            # Remap github.com/pingidentity/* to gitlab.corp (canonical source)
            if "github.com/pingidentity/" in ssh_url:
                repo_name = _repo_name_from_url(ssh_url)
                ssh_url = (
                    f"ssh://git@{GITLAB_CORP}/ping-cloud-private-tenant/"
                    f"{repo_name}.git"
                )
            discovered[ssh_url] = _repo_name_from_url(ssh_url)

    for name, url in ALWAYS_NEEDED:
        ssh_url = _normalize_to_ssh_url(url)
        if ssh_url:
            discovered[ssh_url] = name

    repos_dir = work_dir / "repos"
    specs: list[RepoSpec] = []
    for ssh_url, name in discovered.items():
        if "cluster-state-repo" in ssh_url or "profile-repo" in ssh_url:
            continue
        specs.append(RepoSpec(
            name=name,
            remote_url=ssh_url,
            local_path=repos_dir / _repo_dir_name(ssh_url),
        ))

    specs.sort(key=lambda s: s.name)
    return specs


def ensure_repo(spec: RepoSpec, status_callback=None) -> bool:
    """Ensure ``spec.local_path`` exists as a clone of ``spec.remote_url``.

    If already cached, fetches latest from remote. Otherwise clones fresh.
    """
    def _status(msg: str):
        if status_callback:
            status_callback(msg)

    if spec.local_path.exists() and (spec.local_path / ".git").exists():
        _status(f"Fetching {spec.name}...")
        try:
            subprocess.run(
                ["git", "-C", str(spec.local_path), "fetch", "--all",
                 "--tags", "--prune"],
                check=True, capture_output=True, text=True, timeout=300,
            )
            return True
        except subprocess.CalledProcessError as e:
            log.warning("Failed to fetch %s: %s", spec.name, e.stderr[-500:])
            return False
        except subprocess.TimeoutExpired:
            log.warning("Fetch timed out for %s", spec.name)
            return False

    # Build list of URLs to try:
    # 1. If the canonical URL is on github.com, prefer the GitLab mirror
    # 2. Include any fallback URLs from the spec
    urls_to_try = [spec.remote_url]
    if "github.com/pingidentity/" in spec.remote_url:
        repo_name = _repo_name_from_url(spec.remote_url)
        gitlab_mirror = (
            f"ssh://git@{GITLAB_CORP}/ping-cloud-private-tenant/"
            f"{repo_name}.git"
        )
        urls_to_try.insert(0, gitlab_mirror)
    if spec._fallback_urls:
        urls_to_try.extend(spec._fallback_urls)

    spec.local_path.parent.mkdir(parents=True, exist_ok=True)
    for url in urls_to_try:
        _status(f"Cloning {spec.name} from {url.split('@')[-1].split('/')[0]}...")
        try:
            subprocess.run(
                ["git", "clone", url, str(spec.local_path)],
                check=True, capture_output=True, text=True, timeout=600,
            )
            _status(f"  Cloned {spec.name} to {spec.local_path}")
            return True
        except subprocess.CalledProcessError:
            # Clean up partial clone before trying next URL
            import shutil
            if spec.local_path.exists():
                shutil.rmtree(spec.local_path)
            continue
        except subprocess.TimeoutExpired:
            import shutil
            if spec.local_path.exists():
                shutil.rmtree(spec.local_path)
            continue

    log.error("Failed to clone %s from any source", spec.name)
    return False


def _git_fetch(repo_path: Path, status_callback=None) -> None:
    """Run ``git fetch --all --tags --prune`` in ``repo_path``."""
    if status_callback:
        status_callback(f"Fetching latest in {repo_path}...")
    try:
        subprocess.run(
            ["git", "-C", str(repo_path), "fetch", "--all", "--tags", "--prune"],
            check=True, capture_output=True, text=True, timeout=300,
        )
    except subprocess.CalledProcessError as e:
        log.warning("git fetch failed in %s: %s", repo_path, e.stderr[-500:])
    except subprocess.TimeoutExpired:
        log.warning("git fetch timed out in %s", repo_path)


def ensure_customer_repos(
    customer: str, work_dir: Path, status_callback=None
) -> tuple[Path, Path | None]:
    """Locate the engineer's local CSR and PR clones and ``git fetch`` them.

    The CSR is required; the PR is optional (returned as ``None`` when missing).
    Working trees are not modified.

    Returns (csr_path, pr_path).
    """
    csr_path, pr_path = customer_local_paths(customer)

    if not (csr_path / ".git").exists():
        raise RuntimeError(
            f"Local cluster-state-repo not found at {csr_path}. "
            f"Clone it first under {LOCAL_CUSTOMERS_ROOT / customer}/."
        )

    _git_fetch(csr_path, status_callback=status_callback)

    if (pr_path / ".git").exists():
        _git_fetch(pr_path, status_callback=status_callback)
        return csr_path, pr_path

    if status_callback:
        status_callback(f"  No local profile-repo at {pr_path} — continuing without it.")
    return csr_path, None


def ensure_referenced_repos(
    csr_path: Path,
    refs: list[str],
    work_dir: Path,
    status_callback=None,
) -> dict[str, bool]:
    """Discover repos referenced by the CSR and clone each into ``work_dir/repos/``."""
    specs = discover_referenced_repos(csr_path, refs, work_dir)
    results: dict[str, bool] = {}
    for spec in specs:
        results[spec.name] = ensure_repo(spec, status_callback=status_callback)
    return results


def cleanup_repos(work_dir: Path) -> None:
    """Remove the cloned repos from ``work_dir/repos/``."""
    import shutil
    repos_dir = work_dir / "repos"
    if repos_dir.exists():
        shutil.rmtree(repos_dir)
        log.info("Cleaned up repos at %s", repos_dir)
