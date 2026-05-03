"""Tenant tools — info, list, status, gotchas.

Tenant data comes from the P1AS GA Environments Report spreadsheet in Google Drive.
Access it via Glean MCP. Do NOT use tenants.yaml — it is a stale static copy.
"""

from __future__ import annotations

import json
from pathlib import Path

# Google Sheet URL for the authoritative tenant list
CUSTOMER_SPREADSHEET_URL = "https://docs.google.com/spreadsheets/d/1LwJJOGVa-RDC-SeFFN-sMcG1S9iHrtfCwI4emPQJpWg/edit?usp=sharing"


def tenant_info(tenant: str) -> dict:
    """Get tenant details.

    This tool does not have tenant data locally. Use Glean MCP to search
    the P1AS GA Environments Report spreadsheet for tenant information
    including regions, Beluga version, environment status, and tenant type.
    """
    return {
        "message": f"Tenant data for '{tenant}' is not available locally. Use Glean MCP to look up this tenant.",
        "source": "P1AS GA Environments Report (Google Sheet)",
        "url": CUSTOMER_SPREADSHEET_URL,
        "suggested_glean_query": f"P1AS tenant {tenant} environment version region",
    }


def tenant_list(region: str | None = None) -> dict:
    """List P1AS tenants.

    This tool does not have tenant data locally. Use Glean MCP to search
    the P1AS GA Environments Report spreadsheet for the full tenant list.
    """
    query = f"P1AS tenants in {region}" if region else "P1AS GA Environments Report tenant list"
    return {
        "message": "Tenant list is not available locally. Use Glean MCP to read the P1AS GA Environments Report spreadsheet.",
        "source": "P1AS GA Environments Report (Google Sheet)",
        "url": CUSTOMER_SPREADSHEET_URL,
        "suggested_glean_query": query,
    }


def tenant_envs(tenant: str) -> dict:
    """List all environments for a tenant.

    Use Glean MCP to look up the tenant in the P1AS GA Environments Report.
    """
    return {
        "message": f"Environment data for '{tenant}' is not available locally. Use Glean MCP to look up this tenant.",
        "source": "P1AS GA Environments Report (Google Sheet)",
        "url": CUSTOMER_SPREADSHEET_URL,
        "suggested_glean_query": f"P1AS {tenant} environments dev test stage prod",
    }


def tenant_gotchas(tenant: str, region: str | None = None) -> dict:
    """Get known upgrade gotchas for a tenant from Confluence.

    Returns Confluence URLs where tenant-specific gotchas are documented.
    """
    data_dir = Path(__file__).resolve().parent.parent / "data"
    gotchas_file = data_dir / "tenant_gotchas.json"

    if not gotchas_file.exists():
        return {"error": "tenant_gotchas.json not found"}

    with open(gotchas_file) as f:
        gotchas = json.load(f)

    # Look up by tenant-region key (e.g., "axa-eu1")
    if region:
        key = f"{tenant}-{region}"
        if key in gotchas:
            return {
                "tenant": tenant,
                "region": region,
                "confluence_url": gotchas[key],
            }

    # Return all matching entries for this tenant
    matches = {k: v for k, v in gotchas.items() if k.startswith(f"{tenant}-")}
    if matches:
        return {"tenant": tenant, "gotchas": matches}

    return {"tenant": tenant, "gotchas": {}, "message": "No gotchas found for this tenant"}


def tenant_status(tenant: str, environment: str) -> dict:
    """Get aggregated environment status: pods, ArgoCD, OpenSearch.

    Requires an active cluster connection (use cluster_connect first).
    """
    try:
        from ..utils.pods import Pods
        from ..utils.argocd import ArgoCD
        from ..utils.search import SearchCluster
        from ..utils.logstash import Logstash

        status = {}

        try:
            pods = Pods()
            unhealthy = pods.get_unhealthy()
            status["pods"] = {"healthy": len(unhealthy) == 0, "unhealthy_count": len(unhealthy), "unhealthy": unhealthy}
        except Exception as e:
            status["pods"] = {"error": str(e)}

        try:
            argocd = ArgoCD()
            status["argocd"] = argocd.get_status()
        except Exception as e:
            status["argocd"] = {"error": str(e)}

        try:
            search = SearchCluster()
            status["opensearch"] = search.get_health()
        except Exception as e:
            status["opensearch"] = {"error": str(e)}

        try:
            logstash = Logstash()
            status["logstash"] = logstash.get_status()
        except Exception as e:
            status["logstash"] = {"error": str(e)}

        return {
            "tenant": tenant,
            "environment": environment,
            **status,
        }
    except Exception as e:
        return {
            "tenant": tenant,
            "environment": environment,
            "status": "not_connected",
            "error": str(e),
            "message": "Connect to cluster first using cluster_connect",
        }
