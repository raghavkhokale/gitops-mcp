#   Common repo operations
#   Author: Raghav Khokale

import argparse
import base64
import copy
import csv
import fileinput
import importlib.util
import io
import json
import logging
import os
import random
import re
import shlex
import string
import subprocess
import sys
import tarfile
import warnings
from configparser import ConfigParser
from datetime import datetime
from pathlib import Path
from typing import Callable

import ruamel.yaml
from git import Repo
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from . import teleport as tele
from .upgrade_warnings import UPGRADE_WARNINGS

# Logging configuration
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

# Text colors for console output
BLACK = "\033[30m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
CYAN = "\033[36m"
WHITE = "\033[37m"
UNDERLINE = "\033[4m"
BOLD = "\033[1m"
RESET = "\033[0m"


# AWS regions to Ping aliases mapping
REGION_TO_PING = {
    "us-east-2": "us1",
    "us-west-2": "us2",
    "eu-central-1": "eu1",
    "eu-west-1": "eu2",
    "ap-southeast-2": "au1",
    "ap-southeast-4": "au2",
    "ap-southeast-1": "sg1",
    "ca-central-1": "ca1",
}

# Ping aliases to AWS regions mapping e.g {"us1": "us-east-2", ...}
PING_TO_REGION = {v: k for k, v in REGION_TO_PING.items()}

# Supported upgrade versions (default is the last (latest) version -> SUPPORTED_UPGRADE_VERSIONS[-1])
SUPPORTED_UPGRADE_VERSIONS = [
    "v2.0.0",
    "v2.0.1",
    "v2.1.0",
    "v2.1.1",
    "v2.2.0",
    "v2.2-release-branch",
    "v2.3-release-branch",
]

# Supported rollback versions
SUPPORTED_ROLLBACK_VERSIONS = [
    "v1.19.0",
    "v1.19.1",
    "v1.19.2",
    "v1.19.2.1",
    "v2.0.0",
    "v2.0.1",
    "v2.1.0",
    "v2.1.1",
]


def initialize(
    tenant: str = None, environment: str = None, skip_br_checkout: bool = False
):
    """Initialize global variables and set up environment for the script"""
    global CUSTOMER, CDE, BRANCH, VERSION, PRODUCTS, PREFIX, PROFILE_REPO_LOC, CLUSTER_STATE_REPO_LOC, SECRET_SERVER_BYPASS, DRY_RUN, MINIMAL
    # When testing, you can pass tenant and environment values in initialize() func to skip cmdline arguments parsing
    args = argument_parser() if not (tenant and environment) else None

    CUSTOMER = tenant or args.tenant
    CDE = environment or args.environment
    VERSION = getattr(args, "version", None)
    PRODUCTS = getattr(args, "product", [])

    BRANCH = "master" if CDE == "prod" else CDE
    PREFIX = "post" if "post" in Path(sys.argv[0]).name else "pre"

    CLUSTER_STATE_REPO_LOC = (
        Path.home() / f"pingcloud/tenants/{CUSTOMER}/config-repo"
    )
    PROFILE_REPO_LOC = Path.home() / f"pingcloud/tenants/{CUSTOMER}/profile-repo"

    SECRET_SERVER_BYPASS = getattr(args, "secret_server_bypass", False)
    DRY_RUN = getattr(args, "dry_run", False)
    MINIMAL = getattr(args, "minimal", False)

    # Validate tenant's CSR and PR repos
    validate_tenant_repo()

    # Skip branch checkout when testing
    if not skip_br_checkout:
        checkout_repos()

    # Set enviornment variables from tenant's env repos (Should be placed after checkout_repos())
    get_environment_info()

    # I'm not sure why this is needed, but it was in the original code
    warnings.filterwarnings("ignore")


def validate_tenant_repo() -> None:
    """ " Validate tenant environment CSR and PR repos"""
    for repo in [CLUSTER_STATE_REPO_LOC, PROFILE_REPO_LOC]:
        if not repo.is_dir():
            print(
                f"{RED}Error: {CUSTOMER} [{CDE}] {repo.name} not found at: {CLUSTER_STATE_REPO_LOC}{RESET}"
            )
            sys.exit(1)


def get_aws_account_ids(profile_names: list[str]) -> dict[str, str]:
    """Return a mapping of AWS profile names to account IDs from AWS config file."""

    aws_config_file = Path("~/.aws/config")
    aws_config = ConfigParser()
    aws_config.read(aws_config_file.expanduser(), encoding="utf-8")

    profile_to_account_id = {}
    for profile in profile_names:
        print(profile)
        section = f"profile {profile}"
        if not aws_config.has_section(section):
            raise ValueError(
                f"\n\nProfile {profile} not found in {aws_config_file}!\nAdd it and re-run the script.\n"
            )

        role_arn = aws_config.get(section, "role_arn", fallback=None)
        if not role_arn or len(role_arn.split(":")) != 6:
            raise ValueError(
                f"\n\nProfile {profile} is missing or has an invalid role_arn.\nCheck {aws_config_file} and fix it before retrying.\n"
            )

        _, _, _, _, account_id, _ = role_arn.split(":")
        profile_to_account_id[profile] = account_id

    return profile_to_account_id


def get_argo_apps() -> dict[str, list]:
    """Get argo app names for all region(s)"""
    argo_apps = {}
    for region in REGIONS:
        base_app = f"{TENANT}-{region}-{CDE}"
        apps = [base_app]
        for app in os.scandir(f"{CLUSTER_STATE_REPO_LOC}"):
            if app.is_dir() and app.name not in ("k8s-configs", "values-files", ".git"):
                directory_path = f"{CLUSTER_STATE_REPO_LOC}/{app.name}/{region}"
                if os.path.isdir(directory_path):
                    apps.append(f"{base_app}-{app.name}")

        argo_apps[region] = apps

    return argo_apps


def checkout_repos() -> None:
    """Checkout CSR and PR repos to CDE"""
    checkout_branch(CLUSTER_STATE_REPO_LOC)  # Checkout CSR repo
    checkout_branch(PROFILE_REPO_LOC)  # Checkout PR repo


def checkout_branch(
    repo_dirpath: Path = None, branch: str = None, new_branch: str = None
) -> None:
    """Checkout a given repo and branch"""

    branch = branch or BRANCH  # If no 'branch' provided, then set it to 'BRANCH'

    branch_info = f"{GREEN}{new_branch}{RESET} from " if new_branch else ""
    new_branch = (
        new_branch or branch
    )  # If no 'new_branch' provided, then set it to 'branch'

    print(
        f"Checkout branch {branch_info}{GREEN}{branch}{RESET} in the repo: {repo_dirpath}"
    )
    os.system(f"git -C {repo_dirpath} reset --hard origin/{branch} > /dev/null 2>&1")
    os.system(
        f"git -C {repo_dirpath} checkout -B {new_branch} --track origin/{branch} > /dev/null 2>&1"
    )
    os.system(f"git -C {repo_dirpath} pull > /dev/null 2>&1")


def argument_parser():
    """Get script arguments from command line"""

    script_name = Path(sys.argv[0]).name
    environments = ["dev", "test", "stage", "prod", "tenant-hub"]

    parser = argparse.ArgumentParser(
        description="Platform upgrade script v2.0.x, v2.1.x -> v2.2.x",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--minimal",
        action="store_true",
        help="Run in minimal mode, executing only the wrapper upgrade scripts",
        required=False,
    )
    parser.add_argument(
        "-c",
        "--tenant",
        help="Tenant CSR, PR repos parent dir name (e.g vizio) in ~/pingcloud/tenants/",
        required=True,
    )
    parser.add_argument(
        "-e",
        "--environment",
        help=f"Tenant environment [{', '.join(environments)}]",
        choices=environments,
        required=True,
    )
    parser.add_argument(
        "--secret-server-bypass",
        help="Bypass Secret Server authentication",
        default=False,
    )
    parser.add_argument("--debug", action="store_true", help="Enable debug mode")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Dry-run - if provided, attempt to not allow write changes against repo or the cluster for testing purposes",
    )

    # Set debug mode if --debug argument is passed
    if parser.parse_known_args()[0].debug:
        logging.getLogger().setLevel(logging.DEBUG)
        print(f"{GREEN}🐛 Debug mode enabled 🐛{RESET}")

    # 'version' argument is required in rollback.py script
    if script_name == "rollback.py":
        parser.add_argument(
            "-v",
            "--version",
            help="Platform rollback version",
            choices=SUPPORTED_ROLLBACK_VERSIONS,
            required=True,
        )

    # 'version' argument is set to default value of latest Platform upgrade version in 03-upgrade.py, 01-pre-upgrade-checks.py scripts
    if script_name in ("03-upgrade.py", "01-pre-upgrade-checks.py"):
        # Default is the last (latest) version from SUPPORTED_UPGRADE_VERSIONS
        parser.add_argument(
            "-v",
            "--version",
            help="Platform upgrade version",
            choices=SUPPORTED_UPGRADE_VERSIONS,
            default=SUPPORTED_UPGRADE_VERSIONS[-1],
        )

    # 'product' argument is required in 02-backups.py script
    if script_name == "02-backups.py":
        products = [
            "pgo",
            "pingfederate-admin",
            "pingaccess-admin",
            "pingaccess-was-admin",
            "pingdirectory",
        ]
        parser.add_argument(
            "-p",
            "--product",
            help="Ping product(s) to backup",
            choices=products,
            default=products,
            nargs="+",
        )

    return parser.parse_args()


def get_environment_info():
    """Set tenant environment variables from CSR and PR repos"""

    global BASE_ENV_VARS_FILE, BASE_VALUES_FILE, CUSTOM_PATCHES_FILE, SEALED_SECRETS_FILE, SECRETS_FILE, BASE_KUSTOMIZATIONS_FILE
    global BASE_ENV_VARS, CURRENT_VERSION, PRIMARY_REGION, REGIONS, PRIMARY_TENANT_DOMAIN, TENANT, BASE_DN, IS_MULTI_CLUSTER, IS_GA, STAGE, regions_all, CWD, IS_PF_PROVISIONING_ENABLED, ARGO_APPS, TENANT_DOMAINS, REGIONS_PING, CUSTOMER_INFO, AWS_ACCOUNTS, LOGS_DIR, OUTPUT_DIR, MICROSERVICES, UMBRELLA_CHARTS

    BASE_ENV_VARS_FILE = f"{CLUSTER_STATE_REPO_LOC}/k8s-configs/base/env_vars"
    BASE_KUSTOMIZATIONS_FILE = (
        f"{CLUSTER_STATE_REPO_LOC}/k8s-configs/base/kustomization.yaml"
    )
    CUSTOM_PATCHES_FILE = (
        f"{CLUSTER_STATE_REPO_LOC}/k8s-configs/base/custom-patches.yaml"
    )
    SEALED_SECRETS_FILE = (
        f"{CLUSTER_STATE_REPO_LOC}/k8s-configs/base/sealed-secrets.yaml"
    )
    SECRETS_FILE = f"{CLUSTER_STATE_REPO_LOC}/k8s-configs/base/secrets.yaml"
    BASE_VALUES_FILE = f"{CLUSTER_STATE_REPO_LOC}/values-files/base/values.yaml"

    BASE_ENV_VARS = get_env_vars_props(env_vars=Path(BASE_ENV_VARS_FILE))
    CURRENT_VERSION = BASE_ENV_VARS.get("K8S_GIT_BRANCH")
    PRIMARY_TENANT_DOMAIN = BASE_ENV_VARS.get("PRIMARY_TENANT_DOMAIN")
    TENANT = PRIMARY_TENANT_DOMAIN.split(".")[0].strip()
    PRIMARY_REGION = BASE_ENV_VARS.get("PRIMARY_REGION")
    BASE_DN = BASE_ENV_VARS.get("USER_BASE_DN")
    IS_MULTI_CLUSTER = BASE_ENV_VARS.get("IS_MULTI_CLUSTER") == "true"
    IS_GA = not any(x in PRIMARY_TENANT_DOMAIN for x in ["ping-preview", "ping-field"])
    STAGE = (
        "ga"
        if IS_GA
        else ("preview" if "ping-preview" in PRIMARY_TENANT_DOMAIN else "field")
    )

    # First region is always the primary region
    REGIONS = [PRIMARY_REGION]
    REGIONS_PING = [PRIMARY_TENANT_DOMAIN.split(".")[1]]
    TENANT_DOMAINS = {PRIMARY_REGION: PRIMARY_TENANT_DOMAIN}
    AWS_ACCOUNTS = get_aws_account_ids(
        profile_names=[
            f"{CDE}-{TENANT}@{REGIONS_PING[0]}",
            f"tenant-hub-{TENANT}@{REGIONS_PING[0]}",
        ]
    )

    # Append secondary regions/domains for multi-region tenants
    if IS_MULTI_CLUSTER:
        REGIONS.extend(
            region.name
            for region in os.scandir(f"{CLUSTER_STATE_REPO_LOC}/k8s-configs")
            if region.is_dir() and region.name not in ("base", PRIMARY_REGION)
        )
        REGIONS_PING.extend(
            domain.split(".")[1]
            for domain in BASE_ENV_VARS.get("SECONDARY_TENANT_DOMAINS").split(",")
        )
        TENANT_DOMAINS.update(
            {
                PING_TO_REGION[domain.split(".")[1]]: domain
                for domain in BASE_ENV_VARS.get("SECONDARY_TENANT_DOMAINS").split(",")
            }
        )

        # Update AWS accounts for secondary regions
        for region in REGIONS_PING[1:]:
            AWS_ACCOUNTS.update(
                get_aws_account_ids(
                    profile_names=[
                        f"{CDE}-{TENANT}@{region}",
                        f"tenant-hub-{TENANT}@{region}",
                    ]
                )
            )

    # 'regions_all' var is depprecated: Pls use either REGIONS_PING list('us1', 'au1', ...) or REGION_TO_PING: dict (e.g REGION_TO_PING['us-east-2'] returns 'us1')
    with open("input/regions.json", "r") as regions_file:
        regions_all = json.load(regions_file)

    IS_PF_PROVISIONING_ENABLED = BASE_ENV_VARS.get("PF_PROVISIONING_ENABLED") == "true"

    # Get argo apps as dict {region: [app1, app2, ...]}
    ARGO_APPS = get_argo_apps()

    # Get microservices list from CSR repo
    MICROSERVICES = [
        entry.name
        for entry in CLUSTER_STATE_REPO_LOC.iterdir()
        if entry.is_dir() and entry.name not in ["k8s-configs", "values-files", ".git"]
    ]
    # Umbrella charts list — TODO(phase-4): config-driven via cfg.platform.umbrella_charts.
    from gitops_mcp.manifest.generator import _MICROSERVICE_PREFIX
    UMBRELLA_CHARTS = [f"{_MICROSERVICE_PREFIX}cluster-tools"]

    CWD = Path.cwd()
    LOGS_DIR = CWD / "logs"
    OUTPUT_DIR = CWD / "output"

    # Create logs and output directories if they don't exist
    if not LOGS_DIR.exists():
        LOGS_DIR.mkdir(parents=True)
        logging.info(f"Created logs directory at {LOGS_DIR}")
    if not OUTPUT_DIR.exists():
        OUTPUT_DIR.mkdir(parents=True)
        logging.info(f"Created output directory at {OUTPUT_DIR}")

    CUSTOMER_INFO = f"{GREEN}{TENANT.capitalize()} [{CDE.capitalize()}] - {' / '.join(REGIONS_PING).upper()}{RESET}"


def get_umbrella_chart_microservices(UMBRELLA_CHART: str, REGION: str) -> list:
    """Return what microservices are present in a given umbrella chart"""

    umbrella_chart_path = (
        f"{CLUSTER_STATE_REPO_LOC}/{UMBRELLA_CHART}/{REGION}/values.yaml"
    )

    if not os.path.exists(umbrella_chart_path):
        print(f"Umbrella chart {UMBRELLA_CHART} not found in cluster state repo.")
        return []
    else:
        print(
            f"Umbrella chart {UMBRELLA_CHART} found in cluster state repo, reading values.yaml file"
        )
        # Read the umbrella chart values.yaml file
        # and return the microservices listed in it
        umbrella_chart_values_yaml = read_yaml(umbrella_chart_path)
        microservices = list(umbrella_chart_values_yaml[0])

        return microservices


def has_microservice_migrated(microservice: str, sub_chart: str = None) -> bool:
    """Check if the microservice migration is complete for a given microservice"""

    # Ensure microservice is legitimate
    if microservice in MICROSERVICES:
        # Is the microservice an umbrella chart?
        if microservice in UMBRELLA_CHARTS:
            umbrella_chart_microservices = get_umbrella_chart_microservices(
                microservice, PRIMARY_REGION
            )
            if sub_chart in umbrella_chart_microservices:
                return True
            else:
                return False
        # Regular microservice
        else:
            if os.path.exists(
                f"{CLUSTER_STATE_REPO_LOC}/{microservice}/{PRIMARY_REGION}/values.yaml"
            ):
                return True
            else:
                return False
    else:
        return False


def create_tag(tag_name: str, tag_message: str, repo_dirpath: Path = None) -> None:
    """Create a tag in GitLab as a restore point"""
    repo = "CSR" if "cluster" in repo_dirpath.name else "PR"

    print(f"Creating tag for {GREEN}{CDE}{RESET} branch in the {repo}")
    result = tele.run_command(
        f'git -C {repo_dirpath} tag -a {tag_name} -m "{tag_message}"'
    )
    tele.run_command(f"git -C {repo_dirpath} push origin {tag_name}")


def delete_tag(tag_name: str, repo_dirpath: Path = None) -> None:
    """Remove any old rollback tags"""
    del_tag_list = []
    repo = "CSR" if "cluster" in repo_dirpath.name else "PR"

    print(f"Cleaning up tag(s) for {GREEN}{CDE}{RESET} branch in the {repo}")
    old_tags = tele.run_command(
        f'git -C {repo_dirpath} tag --list "*{CURRENT_VERSION}-{CDE.upper()}-Rollback*"'
    )
    tags = old_tags.strip().split("\n")

    for tag in tags:
        if tag != tag_name:
            result = tele.run_command(f"git -C {repo_dirpath} tag -d {tag}")
            result = tele.run_command(
                f"git -C {repo_dirpath} push origin --delete {tag}"
            )
            del_tag_list.append(tag)

    return del_tag_list if len(del_tag_list) > 0 else ["No tags removed"]


def create_merge_request(
    commit_msg: str, repo_dirpath: Path, branch: str = None
) -> str:
    """Create merge request"""

    branch = branch or BRANCH
    git_push_result = ""

    subprocess.run(
        shlex.split(f"git -C {repo_dirpath} add ."), capture_output=True, text=True
    )
    commit_result = subprocess.run(
        shlex.split(f'git -C {repo_dirpath} commit -m "{commit_msg}"'),
        capture_output=True,
        text=True,
    )

    # if 'nothing to commit' not in commit_result.stdout:
    git_push_result = (
        subprocess.run(
            shlex.split(
                f'git -C {repo_dirpath} push origin HEAD -o merge_request.create -o merge_request.target={branch} -o merge_request.remove_source_branch -o merge_request.title="{commit_msg}"'
            ),
            capture_output=True,
            text=True,
        )
    ).stderr

    if git_push_result != "":
        return str(
            git_push_result[
                git_push_result.find("https") : git_push_result.find(
                    "\n", git_push_result.find("https")
                )
            ]
        ).strip()

    return None


def output_merge_requests(msg: str, merge_requests: list[str]):
    """Output merge requests"""
    print("\n##############################################################\n")
    print(msg)
    for mr in merge_requests:
        print(mr)
    print("\n##############################################################\n")


def random_password():
    chars1 = string.ascii_uppercase + string.ascii_lowercase + string.digits
    chars2 = (
        string.ascii_uppercase
        + string.ascii_lowercase
        + string.digits
        + get_valid_punctuation_chars()
    )
    size = random.randint(12, 24)
    p = list(
        random.choice(string.ascii_uppercase)
        + random.choice(string.ascii_lowercase)
        + random.choice(string.digits)
    )
    random.shuffle(p)
    password = "".join(p) + random.choice(get_valid_punctuation_chars())
    for x in range(size - 4):
        password = (
            "".join([password, random.choice(chars2)])
            if password[-1] in chars1
            else "".join([password, random.choice(chars1)])
        )
    return password


def get_valid_punctuation_chars():
    INVALID_PASSWORD_CHARS = ['"', "'", "`", "\\", "/"]
    result = string.punctuation
    for i in INVALID_PASSWORD_CHARS:
        result = result.replace(i, "")
    return result


def encode_base64(input_value):
    output_bytes = input_value.encode("utf-8")
    output_base64_bytes = base64.b64encode(output_bytes)
    output_base64 = output_base64_bytes.decode("utf-8")

    return output_base64


def decode_base64(input_value):
    """Returns base64-decoded value"""
    try:
        return base64.b64decode(input_value).decode("utf-8")
    except:
        return None


def remove_custom_patches(
    filepath: str | Path, names: list[str], kind: str = None
) -> None:
    """Removes patches by name and optionally by kind from given custom-patches.yaml"""
    custom_patches = read_yaml(filepath)

    ## setting kind to allow us to specify the patch if we'd like
    updated_custom_patches = [
        patch
        for patch in custom_patches
        if patch.get("metadata", {}).get("name") not in names
        or (kind and patch.get("kind") != kind)
    ]

    # Write the updated custom patches back to the file only if there are new patches added
    if len(custom_patches) != len(updated_custom_patches):
        write_yaml(updated_custom_patches, filepath)
        print(f"{GREEN}{', '.join(names)}{RESET} patches removed from: {filepath}")


def update_var(filepath: Path | str, var: str, value: str) -> None:
    """Update the variable value if it exists, otherwise add the variable and value in a env_vars file."""

    filepath = Path(filepath) if not isinstance(filepath, Path) else filepath

    data = filepath.read_text(encoding="utf-8")
    pattern = re.compile(rf"^{re.escape(var)}=.*$", flags=re.MULTILINE)

    if pattern.search(data):
        data = pattern.sub(f"{var}={value}", data)
    else:
        data = data.rstrip("\n") + f"\n{var}={value}\n"

    filepath.write_text(data, encoding="utf-8")


def get_custom_patch(filepath: str | Path, patch_name: str) -> CommentedMap:
    """Gets custom patch by name"""

    custom_patches = read_yaml(filepath)

    for patch in custom_patches:
        if patch.get("metadata", {}).get("name") == patch_name:
            return patch
    print(f"Custom Patch {patch_name} not found in {filepath}")

    # return empty if nothing found
    return CommentedMap()


def get_custom_patches(
    filepath: str | Path, patch_name: str, kind: str = None
) -> list[CommentedMap]:
    """Get custom patches by name and kind from filepath and return them as a list of CommentedMap"""
    logging.debug(f"Getting custom patches from {filepath}")
    try:
        custom_patches = read_yaml(filepath)
    except Exception as e:
        logging.error(f"Error reading YAML file from {filepath}: {e}")
        return CommentedMap()

    logging.debug(
        f"Custom patches found: {[p.get('metadata', {}).get('name') for p in custom_patches]}"
    )

    patches_found = []
    for patch in custom_patches:
        current_name = patch.get("metadata", {}).get("name")
        current_kind = patch.get("kind", None)
        current_namespace = patch.get("metadata", {}).get("namespace", "default")

        if current_name == patch_name and (kind is None or current_kind == kind):
            patches_found.append(patch)
            logging.debug(
                f"Found matching patch: {current_name} kind: {current_kind} namespace: {current_namespace}"
            )

    return patches_found


def add_custom_patches(filepath: str | Path, patches: list[CommentedMap]) -> None:
    """Add patches by name from filepath"""
    custom_patches = read_yaml(filepath)
    original_patches = len(custom_patches)

    custom_patches.extend([p for p in patches if p and p not in custom_patches])

    # Write the updated custom patches back to the file only if there are new patches added
    if len(custom_patches) != original_patches:
        write_yaml(custom_patches, filepath)
        print(
            f"{GREEN}{', '.join(p.get('metadata', {}).get('name') for p in patches)}{RESET} patches added into: {filepath}"
        )


def write_custom_patch_error(error: any) -> None:
    """Write custom patch errors to a the outputs directory"""

    output_dir = "output"
    custom_patch_error_file = os.path.join(output_dir, "custom_patch_errors.log")

    with open(custom_patch_error_file, "a", encoding="utf-8") as f:
        f.write(f"{error}\n")
    print(f"Custom patch errors written to {custom_patch_error_file}")


def check_env_var_names_in_patch(data):
    """Check if patch contains environment variables"""
    env_var_pattern = re.compile(r"\${([A-Z0-9_]+)}")

    found_var_names = set()

    if isinstance(data, dict):
        for key, value in data.items():
            found_var_names.update(check_env_var_names_in_patch(value))
    elif isinstance(data, list):
        for item in data:
            found_var_names.update(check_env_var_names_in_patch(item))
    elif isinstance(data, str):
        # Find all matches of the pattern in the string
        matches = env_var_pattern.findall(data)
        if matches:
            found_var_names.update(matches)

    return found_var_names


def update_helm_configmap_settings(
    patch: dict,
    values_yaml: dict,
    values_yaml_path: str,
    helm_values_target_key: str,
    helm_chart_only_keys: list[str],
) -> None:
    """Update helm chart values.yaml with ConfigMap patch data"""

    logging.debug(f"🔧 Migrating ConfigMap custom patch to helm values")
    logging.debug(f"patch: {patch}")
    # update configmap name to match the new ingress-nginx helm chart values.yaml
    patch_name = patch.get("metadata", {}).get("name")
    patch_kind = patch.get("kind", {})
    patch_namespace = patch.get("metadata", {}).get("namespace", "default")

    # Check if ConfigMap is patching keys that might conflict with the new ingress-nginx helm chart values.yaml
    keys_to_remove = []
    configmap_data = patch.get("data", {})
    for key in configmap_data:
        # Sanitize ConfigMap keys
        if key in helm_chart_only_keys:
            logging.debug(
                f"{YELLOW} ⚠️ WARN {patch_name} ConfigMap custom-patch found with keys managed by helm chart: [{key}] {RESET}"
            )
            keys_to_remove.append(key)

            original_patch = copy.deepcopy(patch)  # Keep original patch for warning
            UPGRADE_WARNINGS.add_warning(
                key=f"{patch_name}-{patch_kind}-{patch_namespace}-{key}",
                warning={
                    "warning": f"{patch_name} ConfigMap custom-patch found with keys managed by helm chart: [{key}], this was not migrated to the helm chart values.yaml",
                    "patch": original_patch,
                },
            )
    for key in keys_to_remove:
        # remove key from patch
        logging.debug(
            f"✂️ Removing key: {key} from patch {patch_name} kind: {patch_kind} namespace: {patch_namespace}"
        )
        del patch["data"][key]

    # Dynamically navigate to the target key in the values.yaml
    parsed_keys = helm_values_target_key.split(".")
    logging.debug(f"Parsed keys for helm values target: {parsed_keys}")
    target_dict = values_yaml[0]
    for key in parsed_keys:
        target_dict = target_dict.setdefault(key, {})

    # Add ConfigMap keys to the ingress-nginx helm chart values.yaml
    for key in configmap_data:
        target_dict[key] = configmap_data[key]
        logging.debug(f"Updating ConfigMap key: {key} with value: {target_dict[key]}")
        write_yaml(values_yaml, values_yaml_path)


def update_helm_deployment_settings(
    patch: dict, values_yaml: dict, values_yaml_path: str, helm_values_target_key: str
) -> None:
    """Update helm chart values.yaml with Deployment patch data"""

    logging.debug(f"🔧 Migrating Deployment custom patch to helm values")
    logging.debug(f"patch: {patch}")

    resource_limits = (
        patch.get("spec", {})
        .get("template", {})
        .get("spec", {})
        .get("containers", [{}])[0]
        .get("resources", {})
        .get("limits", {})
    )
    resource_requests = (
        patch.get("spec", {})
        .get("template", {})
        .get("spec", {})
        .get("containers", [{}])[0]
        .get("resources", {})
        .get("requests", {})
    )
    deployment_resources = {"limits": resource_limits, "requests": resource_requests}
    logging.debug(f"Deployment resources: {deployment_resources}")

    # Dynamically navigate to the target key in the values.yaml
    parsed_keys = helm_values_target_key.split(".")
    logging.debug(f"Parsed keys for helm values target: {parsed_keys}")
    target_dict = values_yaml[0]
    for key in parsed_keys:
        target_dict = target_dict.setdefault(key, {})

    # Add Deployment settings to the helm chart values.yaml
    for key in deployment_resources:
        target_dict[key] = deployment_resources[key]
        logging.debug(f"Updating Deployment key: {key} with value: {target_dict[key]}")
        write_yaml(values_yaml, values_yaml_path)


def update_helm_service_settings(
    patch: dict, values_yaml: dict, values_yaml_path: str, helm_values_target_key: str
) -> None:
    """Update helm chart values.yaml with Service patch data"""

    logging.debug(f"🔧 Migrating Service custom patch to helm values")
    logging.debug(f"patch: {patch}")

    service_annotations = patch.get("metadata", {}).get("annotations", {})

    logging.debug(f"Service annotations: {service_annotations}")

    # Dynamically navigate to the target key in the values.yaml
    parsed_keys = helm_values_target_key.split(".")
    logging.debug(f"Parsed keys for helm values target: {parsed_keys}")
    target_dict = values_yaml[0]
    for key in parsed_keys:
        target_dict = target_dict.setdefault(key, {})

    # Add Service annotations to the helm chart values.yaml
    for key in service_annotations:
        target_dict[key] = service_annotations[key]
        logging.debug(f"Updating Service key: {key} with value: {target_dict[key]}")
        write_yaml(values_yaml, values_yaml_path)


def migrate_ingress_nginx_custom_patch(
    custom_patches_file: str,
    values_yaml_path: str,
    target_custom_patches_path: str,
    patch_name: str,
    patch_kind: str = None,
    helm_chart_only_keys: list = None,
):
    """Migrate a single ingress-nginx patch to the new microservice helm chart values.yaml or custom-patches.yaml"""

    custom_patches = get_custom_patches(custom_patches_file, patch_name, patch_kind)
    logging.debug(
        f"custom patches found: {[p.get('metadata', {}).get('name') for p in custom_patches]}"
    )

    ## custom patches
    values_yaml = read_yaml(values_yaml_path)

    for patch in custom_patches:
        if patch:
            patch_name = patch.get("metadata", {}).get("name")
            patch_kind = patch.get("kind", {})
            patch_namespace = patch.get("metadata", {}).get("namespace", "default")
            logging.debug(f"Processing patch: {patch_name}")
            logging.debug(f"kind: {patch_kind}")
            logging.debug(f"namespace: {patch_namespace}")
            logging.debug(f"patch_file: {custom_patches_file}")
            env_vars = check_env_var_names_in_patch(patch)
            # Warn if environment variables found in custom patches
            if env_vars:
                logging.warning(
                    f"{YELLOW} ⚠️ WARN {patch_name} custom-patch found with environment variables. Please remedy patch and migrate to respective location.{RESET}"
                )

                UPGRADE_WARNINGS.add_warning(
                    key=f"{patch_name}-{patch_kind}-{patch_namespace}",
                    warning={
                        "custom_patches_file": custom_patches_file,
                        "warning": f"{patch_name} custom-patch found with environment variables. Please remedy patch and migrate to respective location",
                        "patch": patch,
                    },
                )
                continue
            # HPA
            elif patch_kind == "HorizontalPodAutoscaler":
                logging.debug(
                    f"🔥 HPA custom patch found! \nRemoving HPA custom patch since HPA settings are automatically migrated to the helm chart values.yaml"
                )
                remove_custom_patches(
                    custom_patches_file, [patch_name], kind="HorizontalPodAutoscaler"
                )
            # ConfigMap
            elif patch_kind == "ConfigMap":
                # Migrate configMap custom patches to helm chart values.yaml
                update_helm_configmap_settings(
                    patch,
                    values_yaml,
                    values_yaml_path,
                    helm_chart_only_keys=helm_chart_only_keys,
                    helm_values_target_key=f"{patch_namespace}.ingress-nginx.controller.config",
                )

                # Remove custom patch
                remove_custom_patches(
                    custom_patches_file, [patch_name], kind="ConfigMap"
                )
            # Deployment
            elif patch_kind == "Deployment":
                # Migrate deployment custom patches to helm chart values.yaml
                update_helm_deployment_settings(
                    patch,
                    values_yaml,
                    values_yaml_path,
                    helm_values_target_key=f"{patch_namespace}.ingress-nginx.controller.resources",
                )

                # Remove custom patch
                remove_custom_patches(
                    custom_patches_file, [patch_name], kind="Deployment"
                )
            # Service
            elif patch_kind == "Service":
                # Migrate service custom patches to helm chart values.yaml
                update_helm_service_settings(
                    patch,
                    values_yaml,
                    values_yaml_path,
                    helm_values_target_key=f"{patch_namespace}.ingress-nginx.controller.service.annotations",
                )

                # Remove custom patch
                remove_custom_patches(custom_patches_file, [patch_name], kind="Service")
            # Other patches
            else:
                logging.debug(f"🔧 Migrating custom patch for ingress-nginx")
                logging.debug(f"patch: {patch}")
                # other patches can be migrated
                remove_custom_patches(custom_patches_file, [patch_name])
                add_custom_patches(target_custom_patches_path, [patch])


def replace_text(file, source_string, target_string):
    with fileinput.FileInput(file, inplace=True) as f:
        for line in f:
            end = "\n" if line[-1] == "\n" else ""
            line = re.sub(source_string, target_string, line.rstrip())
            print(line, end=end)


def read_yaml(file: str | Path) -> list[CommentedMap]:
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    yaml.width = 1000

    yaml_docs = []
    for data in yaml.load_all(open(file)):
        if data is not None:
            yaml_docs.append(data)

    return yaml_docs


def load_yaml(string):
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    yaml.width = 1000

    yaml_docs = []
    for data in yaml.load_all(string):
        if data is not None:
            yaml_docs.append(data)

    return yaml_docs


def write_yaml(
    yaml_text: CommentedMap | list[CommentedMap],
    yaml_file: str | Path,
    set_width: bool = True,
) -> None:
    """ " Write YAML(s) to a filepath"""

    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    if set_width:
        yaml.width = 1000

    with open(yaml_file, "w") as f:
        (
            yaml.dump_all(yaml_text, f)
            if isinstance(yaml_text, list)
            else yaml.dump(yaml_text, f)
        )


# Deprecated: pls use write_yaml()
def write_single_yaml(yaml_text, yaml_file, set_width=True):
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    if set_width:
        yaml.width = 1000

    with open(yaml_file, "w") as f:
        yaml.dump(yaml_text, f)


def merge_yaml(yaml1, yaml2):
    for data in yaml2:
        if (
            data is not None and data not in yaml1
        ):  # and data['metadata']['name'] not in document_names:
            yaml1.append(data)
    return yaml1


def read_json(file):
    with open(file, "r") as jsonfile:
        try:
            json_text = json.load(jsonfile)
        except:
            json_text = []

    return json_text


def write_json(json_text, file):
    with open(file, "w") as jsonfile:
        json.dump(json_text, jsonfile, indent=2)


def write_csv(file, row):

    with open(file, "a") as f:
        writer = csv.writer(f, delimiter=",")
        writer.writerow(row)


def json_to_yaml(json_text: dict) -> str:
    """Convert JSON to YAML formatted block scalar string"""
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True

    stream = io.StringIO()
    yaml.dump(json_text, stream)
    return ruamel.yaml.scalarstring.PreservedScalarString(stream.getvalue().strip())


def configure_logging():
    global logger

    if not os.path.exists("log"):
        os.mkdir("log")

    file_handler = logging.FileHandler(
        filename=f'log/{datetime.now().strftime("%Y%m%d")}-{datetime.now().strftime("%H%M")}-{CUSTOMER}-{CDE}.log'
    )
    stdout_handler = logging.StreamHandler(stream=sys.stdout)
    handlers = [file_handler, stdout_handler]

    logging.basicConfig(
        level=logging.DEBUG,
        # format='[%(asctime)s] {%(filename)s:%(lineno)d} %(levelname)s - %(message)s',
        format="%(asctime)s %(funcName)s:%(lineno)d %(levelname)s %(message)s",
        handlers=handlers,
    )
    logger = logging.getLogger("LOGGER_NAME")


def get_env_vars_props(
    env_vars: Path, props: str | list[str] = None
) -> str | dict[str, str]:
    """Get properties from a env_vars file"""
    # filters out empty and commented lines
    lines = [
        line
        for line in env_vars.read_text().splitlines()
        if line and not line.strip().startswith("#")
    ]

    # Create a dictionary of properties from the lines where each key-value pair corresponds to a property name and its value
    properties = {k: v.strip('"') for k, v in (line.split("=", 1) for line in lines)}

    # If props is a string, then returns the value of the property with the given key
    if isinstance(props, str):
        return properties.get(props)

    # If props is a list, then returns a dictionary of properties as key and value pairs
    if isinstance(props, list):
        return {k: properties[k] for k in props if k in properties}

    return properties


def run_git_ops_command(region, output_path):
    orig_dir = os.getcwd()
    os.chdir(f"{CLUSTER_STATE_REPO_LOC}/k8s-configs")

    command = f"./git-ops-command.sh {region} > {output_path}"
    result = subprocess.run(command, shell=True, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr.strip())
        print(
            f"Failed running git-ops-command.sh for region {region}. Exit code: {result.returncode}"
        )
        raise SystemExit

    os.chdir(orig_dir)


def pipe_uber_yaml(uber_yaml, command):
    command = f"cat {uber_yaml} | {command}"
    result = subprocess.run(
        f"cat {uber_yaml} | {command}", shell=True, capture_output=True, text=True
    )

    if result.returncode != 0:
        print(result.stderr.strip())
        return

    return result.stdout.strip()


def switch_branch():
    print("\nSwitching to the upgraded branch...")
    os.chdir(PROFILE_REPO_LOC)
    os.system(f"git checkout {VERSION}-{BRANCH}")

    os.chdir(CLUSTER_STATE_REPO_LOC)
    os.system(f"git checkout {VERSION}-{BRANCH}")

    os.chdir(CWD)


def run_upgrade_scripts():
    """Run the upgrade wrapper scripts"""

    pattern = r"v\d{1}\.\d{1,2}"
    match = re.search(pattern, VERSION)
    upg_v_branch = f"{match.group(0)}-release-branch"

    pr_upgrade_log = LOGS_DIR / f"{CUSTOMER}-{CDE}-profile-repo-upgrade.log"
    csr_upgrade_log = LOGS_DIR / f"{CUSTOMER}-{CDE}-config-repo-upgrade.log"
    logging.info(f"pr_upgrade_log: {pr_upgrade_log}")
    logging.info(f"csr_upgrade_log: {csr_upgrade_log}")

    pr_upgrade_cmd = f"SUPPORTED_ENVIRONMENT_TYPES={CDE} UPGRADE_SCRIPT_VERSION={upg_v_branch} NEW_VERSION={VERSION} ./upgrade-profile-wrapper.sh 2>&1 | tee {pr_upgrade_log} > /dev/null"
    csr_upgrade_cmd = f"SUPPORTED_ENVIRONMENT_TYPES='{CDE}' UPGRADE_SCRIPT_VERSION={upg_v_branch} VALUE_ENTRY_OVERWRITE='global.secrets' NEW_VERSION={VERSION} ./upgrade-cluster-state-wrapper.sh 2>&1 | tee {csr_upgrade_log} > /dev/null"

    print(
        f"\nRunning upgrade wrapper script for profile-repo (this will take a while, for details pls review: {pr_upgrade_log})"
    )
    os.chdir(PROFILE_REPO_LOC)
    os.system(pr_upgrade_cmd)

    print(
        f"\nRunning upgrade wrapper script for config-repo (this will take a while, for details pls review: {csr_upgrade_log})"
    )
    os.chdir(CLUSTER_STATE_REPO_LOC)
    os.system(csr_upgrade_cmd)

    os.chdir(CWD)


def backup_pgo():
    os.system(
        f"cp {CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/pgo/kustomization.yaml output/pgo-kustomization.yaml"
    )
    os.system(
        f"cp {CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/monitoring/pgo/kustomization.yaml output/monitoring-kustomization.yaml"
    )
    os.system(
        f"cp {CLUSTER_STATE_REPO_LOC}/k8s-configs/base/ping-cloud/pingfederate/provisioning/kustomization.yaml output/pf-kustomization.yaml"
    )


def split_suffix(env_var: str) -> str:
    """Grab the _X value from env_var if it exists, return base env_var and suffix"""
    match = re.match(r"^(.*?)(_?\d+)$", env_var)
    if match:
        return match.group(1), match.group(2)
    return env_var, ""


def convert_to_camel_case(env_var: str) -> str:
    """Converts given env_var variable to camel case expected in values.yaml"""
    base_env_var, suffix = split_suffix(env_var)
    segments = base_env_var.split("_")
    formatted_string = segments[0].lower()

    for segment in segments[1:]:
        formatted_string += segment.capitalize()

    formatted_string += suffix
    return formatted_string


def set_value_at_path(
    path_str: str, key: str, values_file: list, new_value: str
) -> list:
    """
    Function that takes in a list representation of a values.yaml file and path representation to insert a new value to a specified key
    Example:
    path.str: 'pingfederate.admin'
    key: 'pfLogLevel'
    new_value: 'DEBUG'
    """
    keys = path_str.split(".")
    current = values_file[0]

    for k in keys:
        if isinstance(current, dict) and k in current:
            current = current[k]
        else:
            return values_file

    if key in current:
        current[key] = new_value

    return values_file


def migrate_env_vars(env_vars: Path, values_file_path: Path, field_path: str) -> None:
    """
    Given an env_vars file path, a values.yaml file path, and field under which to add the env_vars values to keys, migrate the env_vars values to a values.yaml file
    """
    values_file = read_yaml(values_file_path)
    properties = get_env_vars_props(env_vars)

    for key, new_value in properties.items():
        camel_case = convert_to_camel_case(key)
        values_file = set_value_at_path(field_path, camel_case, values_file, new_value)

    write_yaml(values_file, values_file_path, set_width=False)


def fetch_previous_env_vars(env_vars_path: str, branch: str = None) -> Path:
    """Function to retrieve current version of env_vars file"""
    ## Due to how the upgrade-config-repo.sh works, we lost the previous versions of env_vars file on the working branch
    ## This function allows us to grab what the env_vars of the current version is to migrate those vars to a values.yaml file
    branch = branch or BRANCH

    repo = Repo(f"{CLUSTER_STATE_REPO_LOC}")
    env_vars = repo.git.show(f"{branch}:{env_vars_path}")
    env_vars_tmp = Path("/tmp/env_vars_tmp")

    if env_vars_tmp.exists():
        env_vars_tmp.unlink()

    with open(env_vars_tmp, "w") as tmp_file:
        tmp_file.write(env_vars)

    return env_vars_tmp


def add_entries_in_kust(
    kust_filepath: Path,
    values: str | list[str],
    key: str = "resources",
    before_key_comment: str = None,
    after_key_comment: str = None,
) -> bool:
    """Add entries (e.g., resources, components, patches) into kustomization.yaml under the specified key section."""

    # If values is empty, then return False
    if not values:
        print(
            f"{YELLOW}Nothing to add, because no values '{values}' provided for '{key}:'{RESET}"
        )
        return False

    # If values is str, then convert it into list[str]
    values = [values] if isinstance(values, str) else values

    kust = read_yaml(kust_filepath)[0]

    # Initialize the key list if it's missing or empty
    if not kust.get(key):
        kust[key] = []

    # Identify missing entries
    missing = [v for v in values if v not in kust[key]]

    if not missing:
        print(
            f"{YELLOW}{', '.join(values)} already exist under '{key}:' in the kustomization file:{RESET} {kust_filepath}."
        )
        return False

    # Add the missing entries
    kust[key].extend(missing)

    # Add a comment 'before key' section if provided
    if before_key_comment or after_key_comment:
        kust.yaml_set_comment_before_after_key(key, before=before_key_comment)

    # Add a comment 'after key' section if provided
    if before_key_comment or after_key_comment:
        kust.yaml_set_comment_before_after_key(key, after=after_key_comment)

    # Write the updated YAML back to the file
    write_yaml(kust, kust_filepath)
    print(
        f"{GREEN}{', '.join(missing)}{RESET} {'is' if len(values) == 1 else 'are'} added in {GREEN}{key}:{RESET} into the kustomization file: {kust_filepath}"
    )
    return True


def remove_entries_from_kust(
    kust_filepath: Path, values: str | list[str], key: str = "resources"
) -> bool:
    """Remove entries (e.g., resources, patches, components) into kustomization.yaml under the specified section."""

    # If values is empty, then return False
    if not values:
        print(
            f"{YELLOW}Nothing to remove, because no values '{values}' provided for '{key}:'{RESET}"
        )
        return False

    # If values is str, then convert it into list[str]
    values = [values] if isinstance(values, str) else values

    kust = read_yaml(kust_filepath)[0]

    # If key is empty, then nothing to remove
    if kust.get(key) is None:
        print(
            f"{YELLOW}Nothing to remove, because '{key}:' section is empty in the kustomization file:{RESET} {kust_filepath}"
        )
        return False

    # Remove key filenames in kustomization.yaml
    original_key = kust[key]
    kust[key] = CommentedSeq([v for v in kust[key] if v not in values])

    # If no values are removed, then return False
    if len(kust[key]) == len(original_key):
        print(
            f"{YELLOW}No matching {', '.join(values)} {'is' if len(values) == 1 else 'are'} found to remove from '{key}:' in the kustomization file:{RESET} {kust_filepath}"
        )
        return False

    # If the key is empty after removal, then set it to None
    if not kust[key]:
        kust[key] = None

    write_yaml(kust, kust_filepath)
    print(
        f"{GREEN}{', '.join(values)}{RESET} {'is' if len(values) == 1 else 'are'} removed from {GREEN}{key}:{RESET} in the kustomization file: {kust_filepath}"
    )
    return True


def import_func(script: str | Path, func_name: str) -> Callable:
    """Dynamically imports a function from a Python script"""
    filepath = Path(script).resolve()

    if not filepath.is_file():
        raise FileNotFoundError(f"{RED}ERROR: No file found at: {filepath}{RESET}")

    # Safe-ish module name from filename (replace '-' and '.' to avoid syntax issues)
    module_name = filepath.stem.replace("-", "_").replace(".", "_")

    spec = importlib.util.spec_from_file_location(module_name, str(filepath))
    if spec is None or spec.loader is None:
        raise ImportError(f"{RED}ERROR: Could not load spec for {filepath}{RESET}")

    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)

    if not hasattr(mod, func_name):
        raise AttributeError(
            f"{RED}ERROR: No func '{func_name}' found in the script: {filepath}{RESET}"
        )

    return getattr(mod, func_name)


def fix_empty_section(
    section: str = "resources", file_name: str = "kustomization.yaml"
):
    """Search given file in config-repo and fix empty section in them."""
    for filepath in CLUSTER_STATE_REPO_LOC.rglob(file_name):
        if not filepath.is_file():
            continue

        yaml_content = read_yaml(filepath)
        if yaml_content and isinstance(yaml_content, list):
            doc = yaml_content[0]
            if not doc.get(section):
                doc[section] = []
                write_yaml(yaml_content, filepath)
                print(f"Fixed empty {section!r} section in {filepath}")


def find_existing_file(*candidates: Path) -> Path | None:
    """Returns the file that exists from candidates, else None."""
    return next((p for p in candidates if p.is_file()), None)


def banner(msg: str):
    print("#############################################################")
    print(
        f"\n🚀 Initializing {msg} for {CUSTOMER_INFO} from {BOLD}{CURRENT_VERSION}{RESET} to {YELLOW}{VERSION}{RESET} version ...\n"
    )
    print(f"Tenant: {CUSTOMER}")
    print(f"Environment: {CDE}")
    print(f"Microservices: {json.dumps(MICROSERVICES, indent=2)}")
    print(f"Umbrella Charts: {json.dumps(UMBRELLA_CHARTS, indent=2)}")
    print(f"Primary Region: {PRIMARY_REGION}")
    print(f"Regions: {json.dumps(REGIONS, indent=2)}")
    print("#############################################################")


def compare_path_against_repo(
    local_path: str, repo_url: str = None, repo_path: str = None
) -> dict:
    """
    Description: Compare a local file/folder against the upstream repo and return modified files.
    Version: N/A
    Returns: dict with keys:
        - "files": dict[str, bool] mapping filename to modification status (True=modified)
        - "is_dir": bool indicating if local_path is a directory
        - "error": str (only present if an error occurred)
    """
    path_parts = local_path.split("/")
    if len(path_parts) < 2:
        return {"error": "Invalid path: must be profiles/<product>/..."}
    product = path_parts[1]
    full_local = f"{PROFILE_REPO_LOC}/{local_path}"

    # TODO(phase-4): the GitLab URL pattern + microservice-prefix below are
    # P1AS-specific. Replace with cfg.git_host.base_url + cfg.git_host.config_repo
    # patterns + cfg.org.product_prefix once the git-host adapter lands.
    from gitops_mcp.manifest.generator import _MICROSERVICE_PREFIX
    _ms_dir = f"{CLUSTER_STATE_REPO_LOC}/{_MICROSERVICE_PREFIX}{product}"

    if repo_url is None:
        if os.path.isdir(_ms_dir):
            repo_url = (
                f"git@gitlab.corp.pingidentity.com:ping-cloud-private-tenant/"
                f"{_MICROSERVICE_PREFIX}apps/{_MICROSERVICE_PREFIX}{product}.git"
            )
        else:
            repo_url = "git@gitlab.corp.pingidentity.com:ping-cloud-private-tenant/ping-cloud-base.git"
    if repo_path is None:
        if os.path.isdir(_ms_dir):
            if "pingaccess" in product:
                repo_path = (
                    os.path.join("profile", *path_parts[2:])
                    if path_parts[2:]
                    else "profile"
                )
            else:
                repo_path = os.path.join("profiles", *path_parts[1:])
        else:
            repo_path = f"code-gen/{local_path}"

    try:
        result = subprocess.run(
            ["git", "archive", "--remote", repo_url, CURRENT_VERSION, repo_path],
            capture_output=True,
            check=True,
        )
        tar = tarfile.open(fileobj=io.BytesIO(result.stdout))
        repo_files = {
            m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()
        }
        tar.close()
    except subprocess.CalledProcessError as e:
        return {"error": e.stderr.decode().strip()}

    if os.path.isfile(full_local):
        files = [(full_local, repo_path)]
        is_dir = False
    elif os.path.isdir(full_local):
        files = []
        for root, _, filenames in os.walk(full_local):
            rel_root = os.path.relpath(root, full_local)
            for f in filenames:
                local_file = os.path.join(root, f)
                if rel_root == ".":
                    repo_file = os.path.join(repo_path, f)
                else:
                    repo_file = os.path.join(repo_path, rel_root, f)
                files.append((local_file, repo_file))
        is_dir = True
    else:
        return {"error": "Path not found"}

    file_status = {}
    for local_file, repo_file in files:
        file_name = (
            os.path.relpath(local_file, full_local)
            if is_dir
            else os.path.basename(local_file)
        )
        is_modified = (
            repo_file not in repo_files
            or Path(local_file).read_bytes() != repo_files[repo_file]
        )
        file_status[file_name] = is_modified

    return {"files": file_status, "is_dir": is_dir}
