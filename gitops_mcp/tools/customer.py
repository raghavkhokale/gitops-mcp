"""Customer tools — info, list, status, gotchas.

Customer data comes from the P1AS GA Environments Report spreadsheet in Google Drive.
Access it via Glean MCP. Do NOT use customers.yaml — it is a stale static copy.
"""

from __future__ import annotations

import json
from pathlib import Path

# Google Sheet URL for the authoritative customer list
CUSTOMER_SPREADSHEET_URL = "https://docs.google.com/spreadsheets/d/1LwJJOGVa-RDC-SeFFN-sMcG1S9iHrtfCwI4emPQJpWg/edit?usp=sharing"


def customer_info(customer: str) -> dict:
    """Get customer details.

    This tool does not have customer data locally. Use Glean MCP to search
    the P1AS GA Environments Report spreadsheet for customer information
    including regions, Beluga version, environment status, and customer type.
    """
    return {
        "message": f"Customer data for '{customer}' is not available locally. Use Glean MCP to look up this customer.",
        "source": "P1AS GA Environments Report (Google Sheet)",
        "url": CUSTOMER_SPREADSHEET_URL,
        "suggested_glean_query": f"P1AS customer {customer} environment version region",
    }


def customer_list(region: str | None = None) -> dict:
    """List P1AS customers.

    This tool does not have customer data locally. Use Glean MCP to search
    the P1AS GA Environments Report spreadsheet for the full customer list.
    """
    query = f"P1AS customers in {region}" if region else "P1AS GA Environments Report customer list"
    return {
        "message": "Customer list is not available locally. Use Glean MCP to read the P1AS GA Environments Report spreadsheet.",
        "source": "P1AS GA Environments Report (Google Sheet)",
        "url": CUSTOMER_SPREADSHEET_URL,
        "suggested_glean_query": query,
    }


def customer_envs(customer: str) -> dict:
    """List all environments for a customer.

    Use Glean MCP to look up the customer in the P1AS GA Environments Report.
    """
    return {
        "message": f"Environment data for '{customer}' is not available locally. Use Glean MCP to look up this customer.",
        "source": "P1AS GA Environments Report (Google Sheet)",
        "url": CUSTOMER_SPREADSHEET_URL,
        "suggested_glean_query": f"P1AS {customer} environments dev test stage prod",
    }


def customer_gotchas(customer: str, region: str | None = None) -> dict:
    """Get known upgrade gotchas for a customer from Confluence.

    Returns Confluence URLs where customer-specific gotchas are documented.
    """
    data_dir = Path(__file__).resolve().parent.parent / "data"
    gotchas_file = data_dir / "customer_gotchas.json"

    if not gotchas_file.exists():
        return {"error": "customer_gotchas.json not found"}

    with open(gotchas_file) as f:
        gotchas = json.load(f)

    # Look up by customer-region key (e.g., "axa-eu1")
    if region:
        key = f"{customer}-{region}"
        if key in gotchas:
            return {
                "customer": customer,
                "region": region,
                "confluence_url": gotchas[key],
            }

    # Return all matching entries for this customer
    matches = {k: v for k, v in gotchas.items() if k.startswith(f"{customer}-")}
    if matches:
        return {"customer": customer, "gotchas": matches}

    return {"customer": customer, "gotchas": {}, "message": "No gotchas found for this customer"}


def customer_status(customer: str, environment: str) -> dict:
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
            "customer": customer,
            "environment": environment,
            **status,
        }
    except Exception as e:
        return {
            "customer": customer,
            "environment": environment,
            "status": "not_connected",
            "error": str(e),
            "message": "Connect to cluster first using cluster_connect",
        }
