"""Authentication tools — login and status for Teleport, AWS, Atlassian."""

from __future__ import annotations

import os


def auth_status() -> dict:
    """Check authentication status for all services."""
    status = {}

    # Teleport
    try:
        from ..utils.common import run_cmd

        output, code = run_cmd("tsh status", include_code=True, abort_on_error=False)
        is_valid = code == 0 and "logged in as" in output.lower() and "error" not in output
        status["teleport"] = {"authenticated": is_valid}
        if is_valid:
            # Extract proxy info from tsh status output
            for line in output.split("\n"):
                if "proxy url" in line.lower():
                    status["teleport"]["proxy"] = line.split(":")[-1].strip()
                if "logged in as" in line.lower():
                    status["teleport"]["user"] = line.split(":")[-1].strip()
    except Exception as e:
        status["teleport"] = {"authenticated": False, "error": str(e)}

    # AWS
    try:
        from ..utils.common import run_cmd

        output, code = run_cmd("aws sts get-caller-identity", include_code=True, abort_on_error=False)
        if code == 0:
            import json

            identity = json.loads(output)
            status["aws"] = {
                "authenticated": True,
                "account": identity.get("Account"),
                "arn": identity.get("Arn"),
            }
        else:
            status["aws"] = {"authenticated": False, "message": "No active AWS session"}
    except Exception as e:
        status["aws"] = {"authenticated": False, "error": str(e)}

    # Atlassian (Jira/Confluence)
    has_username = bool(os.environ.get("CONFLUENCE_USERNAME"))
    has_token = bool(os.environ.get("CONFLUENCE_API_TOKEN"))
    status["atlassian"] = {
        "configured": has_username and has_token,
        "username": os.environ.get("CONFLUENCE_USERNAME", "not set"),
    }

    # Copilot CLI
    try:
        from ..utils.common import run_cmd

        output, code = run_cmd("copilot --version", include_code=True, abort_on_error=False)
        status["copilot"] = {"installed": code == 0, "version": output.strip() if code == 0 else "not installed"}
    except Exception:
        status["copilot"] = {"installed": False}

    return status


def auth_login(providers: list[str] | None = None) -> dict:
    """Login to specified providers (teleport, aws) or all."""
    results = {}
    targets = providers or ["teleport"]

    if "teleport" in targets:
        try:
            from ..utils.tsh_session import TshSession

            tsh = TshSession()
            results["teleport"] = {
                "status": "success",
                "clusters_available": len(tsh.cluster_names),
            }
        except Exception as e:
            results["teleport"] = {"status": "error", "error": str(e)}

    if "aws" in targets:
        try:
            from ..utils.common import run_cmd

            run_cmd("saml2aws login", abort_on_error=False)
            results["aws"] = {"status": "success"}
        except Exception as e:
            results["aws"] = {"status": "error", "error": str(e)}

    return results
