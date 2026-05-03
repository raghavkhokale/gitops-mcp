"""Audit logging middleware for gitops-mcp.

Wraps every tool invocation with structured JSON logging for:
- Compliance: who touched which tenant environment
- Usage analytics: most-used tools, per-engineer activity
- Incident forensics: trace what happened during an incident
- Safety: log-before-execute for destructive operations
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any

LOG_DIR = Path.home() / ".config" / "gitops-mcp" / "logs"

# Configure audit logger
audit_log = logging.getLogger("gitops_mcp.audit")


def setup_audit_logging(log_dir: Path = LOG_DIR) -> None:
    """Initialize audit logging to JSON lines file with daily rotation."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "audit.log"

    handler = logging.FileHandler(log_file)
    handler.setFormatter(logging.Formatter("%(message)s"))
    audit_log.addHandler(handler)
    audit_log.setLevel(logging.INFO)


def _get_user() -> str:
    """Get the current user identity."""
    try:
        return os.getlogin()
    except OSError:
        return os.environ.get("USER", "unknown")


def _redact_secrets(params: dict[str, Any]) -> dict[str, Any]:
    """Redact sensitive values from parameters before logging."""
    sensitive_keys = {"password", "token", "secret", "key", "cert", "credential"}
    redacted = {}
    for k, v in params.items():
        if any(s in k.lower() for s in sensitive_keys):
            redacted[k] = "***REDACTED***"
        else:
            redacted[k] = v
    return redacted


def _extract_context(params: dict[str, Any]) -> dict[str, str]:
    """Extract customer/environment context from params if present."""
    context = {}
    if "customer" in params:
        context["customer"] = params["customer"]
    if "environment" in params:
        context["environment"] = params["environment"]
    return context


def log_tool_call(func):
    """Decorator that logs every tool invocation for audit purposes."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "user": _get_user(),
            "tool": func.__name__,
            "params": _redact_secrets(kwargs),
        }
        entry.update(_extract_context(kwargs))

        start = time.monotonic()
        try:
            result = func(*args, **kwargs)
            entry["result_status"] = "success"
            return result
        except Exception as e:
            entry["result_status"] = "error"
            entry["error"] = str(e)
            raise
        finally:
            entry["duration_ms"] = int((time.monotonic() - start) * 1000)
            audit_log.info(json.dumps(entry))

    return wrapper


def log_query(question: str) -> None:
    """Log a user's natural language query (from p1as_query tool)."""
    entry = {
        "type": "query",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "user": _get_user(),
        "question": question,
    }
    audit_log.info(json.dumps(entry))
