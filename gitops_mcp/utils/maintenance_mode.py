import logging
import sys
import time

import requests

from . import repo_operations as ro
from . import teleport as tele


def is_maintenance_mode_supported(namespace: str = "ingress-nginx-public") -> bool:
    """
    Check if the maintenance-mode configmap exists in the given namespace.
    the maintenance-mode configmap is only available in v2.1.2+
    """
    logging.info(
        f"Checking if maintenance mode is supported in namespace '{namespace}'..."
    )

    cmd = f"kubectl get configmap maintenance-mode -n {namespace} --no-headers"

    try:
        tele.run_command(cmd)
        logging.info("✅ Maintenance mode is supported in this cluster")
        return True
    except SystemExit:
        logging.info("⚠️ Maintenance mode is not supported in this cluster")
        logging.info("maintenance-mode is only available in v2.1.2+")
        return False


def get_maintenance_mode_status(namespace: str = "ingress-nginx-public") -> str:
    """
    Check current maintenance mode status.
    the maintenance-mode configmap is only available in v2.1.2+
    """
    logging.info(f"Checking maintenance mode status in namespace '{namespace}'...")

    cmd = (
        f"kubectl get configmap maintenance-mode "
        f"-n {namespace} -o jsonpath={{.data.maintenance-mode}}"
    )

    try:
        output = tele.run_command(cmd)
        logging.debug(f"Teleport run_command output: {output}")
        status = output.strip() if output else "unknown"
    except SystemExit:
        logging.error("Error: Failed to fetch ConfigMap.")
        sys.exit(1)

    if not status or status == "unknown":
        logging.error(
            "Error: 'maintenance-mode' ConfigMap not found or missing 'maintenance-mode' key."
        )
        sys.exit(1)

    logging.info(f"Current maintenance mode: {status}")
    return status


def toggle_maintenance_mode(action: str, namespace: str = "ingress-nginx-public"):
    """Enable or disable maintenance mode via kubectl patch and verify."""

    if action not in ["enable", "disable"]:
        logging.error("Invalid action. Must be 'enable' or 'disable'.")
        sys.exit(1)

    # Check if maintenance mode is supported
    if is_maintenance_mode_supported(namespace):
        logging.info(
            f"{action.capitalize()} maintenance mode in namespace '{namespace}'..."
        )

        current_status = get_maintenance_mode_status(namespace)
        new_state = "enabled" if action == "enable" else "disabled"

        if current_status == new_state:
            logging.info(f"Maintenance mode already {new_state}. No change needed.")
        else:
            # Apply patch
            patch = f'[{{"op": "replace", "path": "/data/maintenance-mode", "value": "{new_state}"}}]'
            cmd = f"kubectl patch configmap maintenance-mode -n {namespace} --type=json -p '{patch}'"

            try:
                tele.run_command(cmd)
            except SystemExit:
                logging.error("Failed to patch maintenance mode ConfigMap.")
                sys.exit(1)

            # Verify status
            updated_status = get_maintenance_mode_status(namespace)
            if updated_status != new_state:
                logging.error(
                    f"Verification failed. Expected '{new_state}', got '{updated_status}'."
                )
                sys.exit(1)

            logging.info(f"Maintenance mode successfully {new_state}.")

        if "customer-hub" not in ro.CDE:
            # Verify PingFederate Admin behavior after toggle
            verify_maintenance_url(expect_403=(action == "enable"))
    else:
        logging.warning(
            "Skipping maintenance mode toggle; not supported in this cluster."
        )


def verify_maintenance_url(expect_403: bool):
    """Verify PingFederate Admin returns expected status (403 for enable, not 403 for disable)."""
    url = f"https://pingfederate-admin.{ro.CDE}-{ro.PRIMARY_TENANT_DOMAIN}"
    logging.info(f"Verifying PingFederate Admin response from {url}...")

    expected_text = (
        "403 (maintenance mode active)" if expect_403 else "non-403 (service active)"
    )
    logging.info(f"Expecting: {expected_text}")

    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.get(url, timeout=10, verify=False)
            code = response.status_code

            if expect_403 and code == 403:
                logging.info(
                    f"Attempt {attempt}: Got 403 — maintenance mode confirmed."
                )
                return
            elif not expect_403 and code != 403:
                logging.info(
                    f"Attempt {attempt}: Got {code} — maintenance mode disabled confirmed."
                )
                return
            else:
                logging.info(f"Attempt {attempt}: Got {code}, retrying in 30s...")
        except requests.RequestException as e:
            logging.info(f"Attempt {attempt}: Request failed — {e}")

        if attempt < max_attempts:
            time.sleep(30)

    # If reached here, verification failed
    expected_desc = "403" if expect_403 else "non-403"
    logging.error(
        f"Verification failed: did not get expected {expected_desc} response after {max_attempts} attempts."
    )
    sys.exit(1)
