"""Approval-state module for gitops-mcp MCP server.

All destructive operations use a two-step flow:
  1. Call the operation tool — it registers a pending execution and returns a
     preview dict plus an execution_id.
  2. After the user explicitly confirms, call the matching *_confirm tool — it
     looks up the pending execution by id and runs the stored callable.

This module is the *single* store for all pending executions.  Individual tool
modules (cluster, secret, patch, artifact, drift) call :func:`register_pending`
instead of maintaining their own ``_pending_*`` dicts.

Thread safety: FastMCP can dispatch tool calls concurrently, so the internal
store is protected by a :class:`threading.Lock`.

TTL: Pending executions older than ``ttl_seconds`` (default 1800 s = 30 min)
are evicted lazily on access.  Stale entries are never executed.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

from ..middleware import audit_log

# ---------------------------------------------------------------------------
# Internal store
# ---------------------------------------------------------------------------

_lock = threading.Lock()

# Maps execution_id -> {"callable": fn, "preview": dict, "created_at": float, "ttl": int}
_store: dict[str, dict] = {}

_DEFAULT_TTL = 1800  # seconds (30 min)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def register_pending(
    fn: Callable[[], Any],
    preview: dict,
    ttl_seconds: int = _DEFAULT_TTL,
) -> str:
    """Register a pending execution and return its execution_id.

    Args:
        fn: Zero-argument callable that performs the destructive operation.
            Capture any required arguments via closure before calling this.
        preview: Dict describing the operation (shown to the user for confirmation).
        ttl_seconds: How long (in seconds) the pending execution stays valid.
            Defaults to 1800 (30 minutes).

    Returns:
        A UUID-style string execution_id that the caller should include in the
        preview returned to the LLM so it can pass it to the *_confirm tool.
    """
    exec_id = str(uuid.uuid4())
    entry = {
        "callable": fn,
        "preview": preview,
        "created_at": time.monotonic(),
        "ttl": ttl_seconds,
    }
    with _lock:
        _store[exec_id] = entry
    return exec_id


def execute_confirmed(execution_id: str) -> Any:
    """Look up a pending execution by id, run it, remove it from the store, and
    return the result.

    Raises:
        KeyError: If the execution_id is unknown or has expired.

    Side effects:
        Writes a structured audit log entry via the middleware audit logger.
    """
    with _lock:
        entry = _store.get(execution_id)

        if entry is None:
            raise KeyError(
                f"Unknown execution_id '{execution_id}'. "
                "It may never have been registered, may have expired (30-min TTL), "
                "or may have already been executed."
            )

        # Evict if expired
        elapsed = time.monotonic() - entry["created_at"]
        if elapsed > entry["ttl"]:
            del _store[execution_id]
            raise KeyError(
                f"Execution '{execution_id}' has expired (TTL {entry['ttl']} s, "
                f"elapsed {elapsed:.0f} s). Re-run the original operation to get a new id."
            )

        # Remove from store before calling (prevents double-execution)
        del _store[execution_id]
        fn = entry["callable"]
        preview = entry["preview"]

    # Audit log the confirmed execution (outside lock to avoid blocking)
    import json as _json
    from datetime import datetime, timezone
    import os

    try:
        user = os.getlogin()
    except OSError:
        user = os.environ.get("USER", "unknown")

    audit_entry = {
        "type": "confirmed_execution",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user": user,
        "execution_id": execution_id,
        "preview": preview,
    }
    audit_log.info(_json.dumps(audit_entry))

    return fn()


def get_pending(execution_id: str) -> dict | None:
    """Return the preview dict for a pending execution, or None if unknown/expired.

    This is used to re-display the operation preview to the user without
    executing anything.
    """
    with _lock:
        entry = _store.get(execution_id)
        if entry is None:
            return None
        elapsed = time.monotonic() - entry["created_at"]
        if elapsed > entry["ttl"]:
            del _store[execution_id]
            return None
        return entry["preview"]


def _evict_expired() -> int:
    """Remove all expired entries.  Returns the number of entries evicted.

    Not called automatically — intended for tests or a maintenance task.
    """
    now = time.monotonic()
    expired_ids = []
    with _lock:
        for eid, entry in list(_store.items()):
            if now - entry["created_at"] > entry["ttl"]:
                expired_ids.append(eid)
        for eid in expired_ids:
            del _store[eid]
    return len(expired_ids)
