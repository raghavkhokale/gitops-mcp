"""Config loader — resolves the user-facing ``Config`` for the running process.

Merge order (later wins):
    1. Pydantic schema defaults (``Config()`` with no input)
    2. ``$XDG_CONFIG_HOME/gitops-mcp/config.yaml`` (default
       ``~/.config/gitops-mcp/config.yaml``), or whatever
       ``GITOPS_MCP_CONFIG`` points at if set
    3. The first ``gitops.yaml`` discovered walking upward from ``cwd``
       (per-project override; lets a fork pin a config inside the repo)
    4. Environment variables prefixed ``GITOPS_`` (uses ``__`` as the
       nesting delimiter — e.g. ``GITOPS_GIT_HOST__BASE_URL``)

The result is cached. Tests and the ``init`` command can call
``reset_config()`` to drop the cache between runs.
"""
from __future__ import annotations

import os
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from .schema import Config

_CACHE: Config | None = None
_REPO_CONFIG_FILENAME = "gitops.yaml"
_ENV_PREFIX = "GITOPS_"
_ENV_DELIMITER = "__"


def reset_config() -> None:
    """Drop the cached ``Config`` so the next ``load_config()`` re-resolves."""
    global _CACHE
    _CACHE = None


def load_config(*, refresh: bool = False) -> Config:
    """Resolve and return the user-facing config.

    The result is cached. Pass ``refresh=True`` to force a re-read (useful
    in tests after writing a temp config file).
    """
    global _CACHE
    if _CACHE is not None and not refresh:
        return _CACHE

    layers: list[dict[str, Any]] = [{}]  # schema defaults applied implicitly

    user_path = _resolve_user_config_path()
    if user_path and user_path.is_file():
        layers.append(_read_yaml(user_path))

    repo_path = _find_repo_config(Path.cwd())
    if repo_path and repo_path.is_file() and repo_path != user_path:
        layers.append(_read_yaml(repo_path))

    env_overlay = _build_env_overlay()
    if env_overlay:
        layers.append(env_overlay)

    merged: dict[str, Any] = {}
    for layer in layers:
        _deep_merge(merged, layer)

    _CACHE = Config.model_validate(merged)
    return _CACHE


def resolved_sources() -> list[Path]:
    """Return the paths actually consulted by the most recent ``load_config``.

    Used by ``gitops-mcp config show`` so users can see where each value
    came from. Computed lazily (does not call ``load_config``).
    """
    sources: list[Path] = []
    user_path = _resolve_user_config_path()
    if user_path and user_path.is_file():
        sources.append(user_path)
    repo_path = _find_repo_config(Path.cwd())
    if repo_path and repo_path.is_file() and repo_path != user_path:
        sources.append(repo_path)
    return sources


def load_config_from(path: Path | str) -> Config:
    """Load a config directly from a YAML file (bypasses the merge chain).

    Used by tests and by ``gitops-mcp init --config-from``.
    """
    data = _read_yaml(Path(path))
    return Config.model_validate(data)


def _resolve_user_config_path() -> Path | None:
    """Resolve the user-level config path, honoring ``GITOPS_MCP_CONFIG``.

    Resolved at call time (not import time) so tests that monkeypatch
    ``HOME`` / ``XDG_CONFIG_HOME`` see the override.
    """
    override = os.environ.get("GITOPS_MCP_CONFIG")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(xdg) / "gitops-mcp" / "config.yaml"


def _find_repo_config(start: Path) -> Path | None:
    """Walk upward from ``start`` until a ``gitops.yaml`` is found or root."""
    current = start.resolve()
    for candidate in (current, *current.parents):
        path = candidate / _REPO_CONFIG_FILENAME
        if path.is_file():
            return path
    return None


def _read_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"Config at {path} must be a YAML mapping at the top level, got {type(raw).__name__}")
    return raw


def _deep_merge(dst: dict[str, Any], src: dict[str, Any]) -> None:
    """In-place deep merge: ``src`` wins on conflicts; nested dicts recurse."""
    for key, value in src.items():
        if (
            key in dst
            and isinstance(dst[key], dict)
            and isinstance(value, dict)
        ):
            _deep_merge(dst[key], value)
        else:
            dst[key] = deepcopy(value)


def _build_env_overlay() -> dict[str, Any]:
    """Translate ``GITOPS_*`` env vars into a nested overlay dict.

    ``GITOPS_GIT_HOST__BASE_URL=https://github.com`` becomes
    ``{"git_host": {"base_url": "https://github.com"}}``.

    Values are passed through as strings; Pydantic coerces from string for
    the scalar field types we use (str/bool/int). Nested-list overrides via
    env are not supported — edit the YAML for those.
    """
    overlay: dict[str, Any] = {}
    for raw_key, raw_value in os.environ.items():
        if not raw_key.startswith(_ENV_PREFIX):
            continue
        # Skip the special config-path indirection var.
        if raw_key == "GITOPS_MCP_CONFIG":
            continue
        path = raw_key[len(_ENV_PREFIX):].lower().split(_ENV_DELIMITER)
        if not path or any(not segment for segment in path):
            continue
        cursor = overlay
        for segment in path[:-1]:
            cursor = cursor.setdefault(segment, {})
            if not isinstance(cursor, dict):
                # Conflict (a value already there) — skip this var.
                cursor = None
                break
        if cursor is None:
            continue
        cursor[path[-1]] = _coerce_env_value(raw_value)
    return overlay


def _coerce_env_value(raw: str) -> Any:
    """Coerce a few common scalar forms; leave the rest as strings."""
    lowered = raw.strip().lower()
    if lowered in ("true", "false"):
        return lowered == "true"
    if lowered in ("null", "none", ""):
        return None
    return raw
