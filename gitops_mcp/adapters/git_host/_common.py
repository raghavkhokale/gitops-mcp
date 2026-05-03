"""Shared helpers for git-host adapters.

Includes the URL-pattern resolver (with fallback support) used by all
three concrete impls, plus a shell helper that runs an external CLI
and returns ``stdout`` (raises with a friendly error if the CLI is
missing or exits non-zero).
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Iterable

from ...config.schema import Config
from ..base import GitHostAdapter, PRRef


def expand_repo_pattern(
    pattern: str, *, tenant: str, **extras: str
) -> str:
    """Apply ``{tenant}`` and any provider-specific placeholders.

    The base loader supports ``{tenant}`` everywhere. Providers may
    pass extras like ``{primary_region}`` for legacy P1AS-flavored
    patterns; unknown placeholders are left intact (the format string
    semantics throw a KeyError otherwise).
    """
    bindings = {"tenant": tenant, **extras}
    try:
        return pattern.format(**bindings)
    except KeyError as exc:
        # Leave unknown placeholders as-is rather than crashing — the
        # user's pattern may include extras the adapter doesn't know
        # about, which is fine if they don't actually need substitution
        # for this lookup.
        return pattern


def join_url(base_url: str, path: str) -> str:
    base = base_url.rstrip("/")
    return f"{base}/{path.lstrip('/')}"


def run_cli(
    *args: str,
    cli_name: str | None = None,
    cwd: Path | str | None = None,
) -> str:
    """Run an external CLI and return ``stdout`` (stripped).

    Raises ``RuntimeError`` with a clear "install <cli>" hint if the
    binary isn't on PATH, or with the captured ``stderr`` if it exits
    non-zero. The first positional arg is the CLI name unless
    ``cli_name`` overrides it.
    """
    binary = cli_name or args[0]
    if shutil.which(binary) is None:
        raise RuntimeError(
            f"`{binary}` is required for this git-host adapter but is not on PATH. "
            f"Install it (e.g. `brew install {binary}`) and retry."
        )
    completed = subprocess.run(
        list(args),
        capture_output=True,
        text=True,
        cwd=str(cwd) if cwd is not None else None,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"{binary} exited {completed.returncode}: "
            f"{completed.stderr.strip() or completed.stdout.strip()}"
        )
    return completed.stdout.strip()


def local_grep(repo_path: Path, pattern: str, ref: str | None = None) -> list[dict]:
    """Run ``git grep`` against a local clone.

    Returns ``[{path, line, content}]`` — same shape as the GitHub /
    GitLab REST search responses, so callers can be agnostic.
    """
    args = ["git", "-C", str(repo_path), "grep", "-n", pattern]
    if ref:
        args.append(ref)
    completed = subprocess.run(args, capture_output=True, text=True)
    # git grep returns 1 when nothing matched — that's a successful
    # empty result, not an error.
    if completed.returncode not in (0, 1):
        raise RuntimeError(f"git grep failed: {completed.stderr.strip()}")
    out = []
    for raw in completed.stdout.splitlines():
        # Format with --line-number: "path:line:content" (or "ref:path:line:content")
        parts = raw.split(":", 3 if ref else 2)
        if (ref and len(parts) < 4) or (not ref and len(parts) < 3):
            continue
        path = parts[1] if ref else parts[0]
        line = parts[2] if ref else parts[1]
        content = parts[3] if ref else parts[2]
        try:
            line_no = int(line)
        except ValueError:
            continue
        out.append({"path": path, "line": line_no, "content": content})
    return out


def first_matching_pattern(
    cfg: Config,
    *,
    tenant: str,
    extras: dict[str, str] | None = None,
) -> tuple[str, list[str]]:
    """Return ``(primary_pattern, fallback_patterns)`` from config,
    expanded with ``tenant`` and any extras the provider supplies.

    Concrete adapters use this so their fallback chain stays consistent.
    """
    extras = extras or {}
    primary = expand_repo_pattern(
        cfg.git_host.config_repo.name_pattern, tenant=tenant, **extras
    )
    fallbacks = [
        expand_repo_pattern(p, tenant=tenant, **extras)
        for p in cfg.git_host.config_repo.fallbacks
    ]
    return primary, fallbacks
