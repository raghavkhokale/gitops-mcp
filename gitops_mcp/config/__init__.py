"""User-facing config for gitops-mcp.

Public surface:
    - ``Config`` — Pydantic model (``schema.py``)
    - ``load_config()`` — resolve from defaults + user file + repo file + env
    - ``load_config_from(path)`` — load a single YAML file directly
    - ``reset_config()`` — drop the singleton cache (tests)
    - ``resolved_sources()`` — paths actually consulted
"""
from __future__ import annotations

from .loader import (
    load_config,
    load_config_from,
    reset_config,
    resolved_sources,
)
from .schema import Config

__all__ = [
    "Config",
    "load_config",
    "load_config_from",
    "reset_config",
    "resolved_sources",
]
