"""Module for login/logout to/from Teleport and to run commands after login"""

## Author: Oline Case
## Date Created: Feb 10 2025

import logging
import os
import shlex
import subprocess
import sys
import time
import uuid


def has_tsh_session() -> bool:
    """Check if there is an active Teleport session."""
    try:
        return_code, output = run_command(
            command="tsh status", check=False, include_code=True
        )
        return return_code == 0 and "logged in as" in output.lower()
    except FileNotFoundError:
        print("❌ Error: 'tsh' command not found in container.")
        return False


def prompt_for_login():
    """This function waits for a tsh session to be established, if one does not already exist"""
    timeout = 300
    interval = 5
    print("🔍 Checking for active Teleport session...")

    elapsed = 0
    while not has_tsh_session():
        if elapsed == 0:
            print("⚠️  No active Teleport session found.")
            print("👉 Please run the following from your host machine:")
            print(
                "   tsh login --proxy=teleport.auth.forgeblocks.com:443 teleport.auth.forgeblocks.com --auth=PingOne"
            )
            print()

        if elapsed >= timeout:
            print(f"⏰ Timeout reached ({timeout}s). Exiting.")
            exit(1)

        print(f"⏳ Waiting for session... ({elapsed}/{timeout}s)")
        time.sleep(interval)
        elapsed += interval

    print("✅ Active session detected. Continuing...")


def wait_for_tsh_session():
    logging.info("Waiting for active Teleport session...")
    if "root" in os.environ["HOME"]:
        prompt_for_login()
    else:
        proxy_login()


def proxy_login():
    """Login to Teleport proxy"""
    tsh_login = "tsh login --proxy=teleport.auth.forgeblocks.com:443 teleport.auth.forgeblocks.com --auth=PingOne"
    run_command(tsh_login)


def cluster_login(profile: str):
    """Login to a cluster"""
    logging.info(f"Logging into Teleport cluster with profile '{profile}'...")
    kube_login_cmd = f"tsh kube login {profile}"
    run_command(kube_login_cmd)


def proxy_logout():
    """Logout of Telport"""
    tsh_logout = "tsh logout"
    run_command(tsh_logout)


def run_command(
    command: str,
    shell: bool = False,
    check: bool = True,
    timeout: int = 30,
    include_code: bool = False,
) -> str | tuple[int, str]:
    """Run commands"""
    try:
        # Interactive command (no stdout capture)
        if shell:
            return_code = subprocess.call(command, shell=True)
            return (return_code, "") if include_code else ""

        result = subprocess.run(
            shlex.split(command),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=check,
            timeout=timeout,
        )

        return (
            (result.returncode, result.stdout.strip())
            if include_code
            else result.stdout.strip()
        )

    except subprocess.CalledProcessError as e:
        print(f"❌ Command failed: {command}")
        print(e.stderr)
        sys.exit(1)
    except subprocess.TimeoutExpired as e:
        print(f"❌ Command timed out after {timeout} seconds: {command}")
        print(e.stderr)
        sys.exit(1)


def generate_join_token() -> str:
    """Generates authToken for cluster enrollment"""
    cmd = "tctl tokens add --type=kube --ttl=12h"
    output = run_command(cmd)

    for line in output.splitlines():
        if "token:" in line:
            token = line.split("token:")[-1].strip().strip('"')
            return token


def generate_resource_id() -> str:
    """Generates resourceID for cluster enrollment"""
    return str(uuid.uuid4())
