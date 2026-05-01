"""Repo tools — clone, diff, search, changelog for customer repos."""

from __future__ import annotations

from pathlib import Path

# Default local clone base path
_CUSTOMERS_DIR = Path.home() / "pingcloud" / "customers"


def repo_clone(customer: str) -> dict:
    """Clone customer repos (cluster-state-repo + profile-repo).

    Clones into ~/pingcloud/customers/{customer}/ if not already present.
    If already cloned, pulls latest changes.
    """
    try:
        from ..utils.common import run_cmd

        customer_dir = _CUSTOMERS_DIR / customer
        results = {}

        for repo_name in ("cluster-state-repo", "profile-repo"):
            repo_path = customer_dir / repo_name

            if repo_path.exists() and (repo_path / ".git").exists():
                # Already cloned — pull latest
                output = run_cmd(f"git -C {repo_path} pull --ff-only", abort_on_error=False)
                results[repo_name] = {
                    "status": "updated",
                    "path": str(repo_path),
                    "output": output.strip() if output else "",
                }
            else:
                # Not cloned — try common URL patterns
                cloned = False
                repo_path.parent.mkdir(parents=True, exist_ok=True)

                # Try GA URL patterns
                url_patterns = [
                    f"git@gitlab.corp.pingidentity.com:pingcloudpt-customers/ga-us1-{customer}/{repo_name}.git",
                    f"git@gitlab.corp.pingidentity.com:pingcloudpt-customers/{customer}/{repo_name}.git",
                    f"git@gitlab.corp.pingidentity.com:pingcloudpt-customers/{customer}-us1-ga/{repo_name}.git",
                ]

                for url in url_patterns:
                    output, code = run_cmd(
                        f"git clone {url} {repo_path}",
                        include_code=True,
                        abort_on_error=False,
                    )
                    if code == 0:
                        results[repo_name] = {
                            "status": "cloned",
                            "path": str(repo_path),
                            "url": url,
                        }
                        cloned = True
                        break

                if not cloned:
                    results[repo_name] = {
                        "status": "error",
                        "message": f"Could not clone {repo_name}. Tried URL patterns but none worked. "
                                   "Check the customer name and ensure you have GitLab access.",
                        "tried_urls": url_patterns,
                    }

        return {"customer": customer, "base_dir": str(customer_dir), "repos": results}
    except Exception as e:
        return {"error": str(e)}


def repo_diff(repo_path: str, base_ref: str, head_ref: str) -> dict:
    """Show diff between two git refs in a repo. Always fetches from origin first
    so the comparison reflects the latest remote state."""
    try:
        from pathlib import Path
        from git import Repo
        from ..utils.common import ensure_repo_fresh

        # Always sync with remote before computing the diff
        fetch_result = ensure_repo_fresh(Path(repo_path))

        repo = Repo(repo_path)
        diff_stat = repo.git.diff(base_ref, head_ref, stat=True)
        full_diff = repo.git.diff(base_ref, head_ref)
        return {
            "repo": repo_path,
            "base": base_ref,
            "head": head_ref,
            "stat": diff_stat,
            "diff": full_diff[:10000],  # Truncate large diffs
            "truncated": len(full_diff) > 10000,
            "remote_fetch": fetch_result,
        }
    except Exception as e:
        return {"error": str(e)}


def repo_search(pattern: str, repo_paths: list[str] | None = None) -> dict:
    """Search for a pattern across customer repos using git grep.

    Each repo is fetched from origin before the search so results reflect the
    latest remote state. The working tree is never modified.

    Args:
        pattern: Search pattern (regex supported)
        repo_paths: List of repo paths to search. If not provided, searches
                    all repos under ~/pingcloud/customers/
    """
    try:
        from pathlib import Path
        from ..utils.common import run_cmd, ensure_repo_fresh

        if not repo_paths:
            # Find all git repos under customers dir
            repo_paths = []
            if _CUSTOMERS_DIR.exists():
                for customer_dir in sorted(_CUSTOMERS_DIR.iterdir()):
                    if customer_dir.is_dir():
                        for repo_dir in customer_dir.iterdir():
                            if repo_dir.is_dir() and (repo_dir / ".git").exists():
                                repo_paths.append(str(repo_dir))

        if not repo_paths:
            return {"error": "No repos found. Clone customer repos first with repo_clone."}

        # Sync each repo with origin before searching
        fetch_results = []
        for rp in repo_paths:
            fetch_results.append(ensure_repo_fresh(Path(rp)))

        results = []
        for rp in repo_paths:
            output, code = run_cmd(
                f"git -C {rp} grep -n -I '{pattern}'",
                include_code=True,
                abort_on_error=False,
            )
            if code == 0 and output.strip():
                matches = output.strip().split("\n")
                results.append({
                    "repo": rp,
                    "matches": matches[:50],  # Limit per repo
                    "total_matches": len(matches),
                })

        return {
            "pattern": pattern,
            "repos_searched": len(repo_paths),
            "repos_with_matches": len(results),
            "results": results,
            "remote_fetches": [r for r in fetch_results if r.get("status") != "ok"] or "all ok",
        }
    except Exception as e:
        return {"error": str(e)}


def repo_changelog(repo_path: str, from_ref: str, to_ref: str) -> dict:
    """Generate changelog from commits between two refs. Always fetches from
    origin first so the changelog reflects the latest remote refs."""
    try:
        from pathlib import Path
        from git import Repo
        from ..utils.common import ensure_repo_fresh

        # Always sync with remote before generating the changelog
        fetch_result = ensure_repo_fresh(Path(repo_path))

        repo = Repo(repo_path)
        log = repo.git.log(f"{from_ref}..{to_ref}", "--oneline", "--no-merges")
        commits = log.split("\n") if log else []

        return {
            "repo": repo_path,
            "from": from_ref,
            "to": to_ref,
            "commit_count": len(commits),
            "commits": commits,
            "remote_fetch": fetch_result,
        }
    except Exception as e:
        return {"error": str(e)}
