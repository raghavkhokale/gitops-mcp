# AWS utils module for interacting with AWS services

import ipaddress
from pathlib import Path
from typing import Any, Iterator, Optional

from boto3 import Session
from botocore.client import BaseClient
from botocore.credentials import JSONFileCache
from botocore.exceptions import ClientError

from .repo_operations import RED, RESET
from .teleport import run_command


def saml2aws_login(profile: str) -> str:
    """Perform SAML2 authentication."""

    source_profile = run_command(
        command=f"aws configure get source_profile --profile {profile}"
    )
    run_command(command=f"saml2aws login -a {source_profile}", shell=True)


def is_session_valid(session: Session = None) -> bool:
    """Check if the given session has valid credentials."""
    try:
        session.client("sts").get_caller_identity()
        return True
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") == "ExpiredToken":
            return False

        raise ValueError(
            f"Session validation failed for '{session.profile_name}': {err}"
        ) from err


def get_session(profile: str) -> Session:
    """Create a boto3 session from a profile name or re-use an existing session."""

    session = Session(profile_name=profile)

    # If the session is expired, perform SAML2 authentication
    if not is_session_valid(session):
        saml2aws_login(profile)
        session = Session(profile_name=profile)

    # Set shared credentials cache for assume-role to reuse/refresh SAML tokens from ~/.aws/cli/cache
    session._session.get_component("credential_provider").get_provider(
        "assume-role"
    ).cache = JSONFileCache(f"{Path.home()}/.aws/cli/cache")
    return session


def get_ssm_parameters(param_names: list[str], session: Session) -> dict[str, str]:
    """Get multiple SSM parameters by names."""

    ssm_client = session.client("ssm")

    params = {}
    for name in param_names:
        response = ssm_client.get_parameter(Name=name, WithDecryption=True)
        params[name] = response.get("Parameter", {}).get("Value")

    return params


def get_ssm_parameter(
    param_name: str, session: Session, remove_prefix: str = None
) -> str:
    """Get single SSM parameter by name, optionally remove prefix if provided."""

    ssm_client = session.client("ssm")
    response = ssm_client.get_parameter(Name=param_name, WithDecryption=True)

    value = response.get("Parameter", {}).get("Value", "")
    if remove_prefix and value.startswith(remove_prefix):
        value = value.removeprefix(remove_prefix)

    return value


def get_rds_instance(instance_name: str, session: Session) -> dict | None:
    """Get RDS instance by name"""

    try:
        rds_client = session.client("rds")
        response = rds_client.describe_db_instances(DBInstanceIdentifier=instance_name)

        if response["DBInstances"]:
            # Return the first (and only) matching instance
            return response["DBInstances"][0]

    except Exception as e:
        print(f"Unexpected error while getting RDS instance '{instance_name}': {e}")
        return None


def get_ssm_parameters_by_path(
    path: str, session: Session, recursive: bool = True, labels: list[str] = None
) -> list[dict]:
    """Get multiple SSM parameters by path."""

    kwargs_dict = {"Path": path, "Recursive": recursive, "WithDecryption": True}
    if labels and len(labels) > 0:
        kwargs_dict["ParameterFilters"] = [
            {"Key": "Label", "Option": "Equals", "Values": labels}
        ]

    ssm_client = session.client("ssm")
    params = boto_paginator(
        client=ssm_client,
        method="get_parameters_by_path",
        result_selector="Parameters",
        kwargs_dict=kwargs_dict,
    )

    return list(params)


def list_secrets_manager_secrets(
    session: Session, prefixes: list[str] = None
) -> list[dict]:
    """List all secrets in AWS Secrets Manager."""

    kwargs_dict = {}
    if prefixes:
        kwargs_dict["Filters"] = [{"Key": "name", "Values": prefixes}]

    secrets_client = session.client("secretsmanager")
    secrets = boto_paginator(
        client=secrets_client,
        method="list_secrets",
        result_selector="SecretList",
        kwargs_dict=kwargs_dict,
    )

    return list(secrets)


def get_s3_objects(bucket_name: str, session: Session, prefix: str = "") -> list[dict]:
    """List all objects in an S3 bucket with a specific prefix."""

    s3_client = session.client("s3")
    objects = boto_paginator(
        client=s3_client,
        method="list_objects_v2",
        result_selector="Contents",
        kwargs_dict={"Bucket": bucket_name, "Prefix": prefix},
    )
    return list(objects)


def get_eks_cluster_version(environment: str, session: Session) -> str:
    """Retrieve the EKS cluster version for an environment"""

    eks_client = session.client("eks")
    response = eks_client.describe_cluster(name=environment)
    return response.get("cluster", {}).get("version")


def get_eks_nodegroup_version(environment: str, session: Session) -> str:
    """Retrieve the EKS node version (minimum) for an environment"""

    eks_client = session.client("eks")
    response = eks_client.list_nodegroups(clusterName=environment)

    versions = []
    for node in response.get("nodegroups", []):
        nodegroup_info = eks_client.describe_nodegroup(
            clusterName=environment, nodegroupName=node
        )
        versions.append(nodegroup_info.get("nodegroup", {}).get("version"))

    return min(versions) if versions else None


def list_eks_addons(environment: str, session: Session) -> list[str]:
    """List EKS addons for an environment."""

    eks_client = session.client("eks")
    response = eks_client.list_addons(clusterName=environment)
    return response.get("addons", [])


def get_installed_addon_version(
    environment: str, addon_name: str, session: Session
) -> str:
    """Get installed EKS addon version in an environment."""

    eks_client = session.client("eks")
    response = eks_client.describe_addon(clusterName=environment, addonName=addon_name)
    return response.get("addon", {}).get("addonVersion")


def get_default_addon_version(
    eks_version: str, addon_name: str, session: Session
) -> str:
    """Get default (recommended) add-on version for a EKS cluster version."""

    eks_client = session.client("eks")
    response = eks_client.describe_addon_versions(
        kubernetesVersion=eks_version, addonName=addon_name
    )

    # Find the addon of interest
    addon = next(
        (a for a in response.get("addons", []) if a.get("addonName") == addon_name),
        None,
    )
    if not addon:
        raise ValueError(f"Addon '{addon_name}' not found.")

    # Get the addon versions
    addon_versions = addon.get("addonVersions", [])
    if not addon_versions:
        raise ValueError(
            f"No versions found for addon '{addon_name}' with Kubernetes version '{eks_version}'"
        )

    # Find the default version
    for version in addon_versions:
        if any(
            compat.get("clusterVersion") == eks_version
            and compat.get("defaultVersion", False)
            for compat in version.get("compatibilities", [])
        ):
            return version["addonVersion"]

    raise ValueError(
        f"No compatible version found for addon '{addon_name}' with Kubernetes version '{eks_version}'"
    )


def boto_paginator(
    client: BaseClient,
    method: str,
    result_selector: str,
    kwargs_dict: Optional[dict] = None,
    args_list: Optional[list] = None,
) -> Iterator[Any]:
    """
    Iterates over paginated responses from a Boto3 client method and yields items from a specified result key.
    Args:
        client (boto3.client or session.client): The Boto3 client instance.
        method (str): The name of the client method to paginate (e.g., 'list_objects_v2').
        result_selector (str): The key in the response dictionary whose values should be yielded (e.g., 'Contents').
        kwargs_dict (dict, optional): Keyword arguments to pass to the paginator's paginate method. Defaults to None.
        args_list (list, optional): Positional arguments to pass to the paginator's paginate method. Defaults to None.
    Yields:
        Any: Items from the specified result_selector key in each paginated response.
    """

    kwargs_dict = kwargs_dict or {}
    args_list = args_list or []
    try:
        paginator = client.get_paginator(method)
        for page in paginator.paginate(*args_list, **kwargs_dict):
            yield from page.get(result_selector, [])
    except Exception as e:
        print(
            f"{RED}Error in boto_paginator() for method {method!r} and result_selector {result_selector!r}: {e}{RESET}"
        )
        return iter(())


def get_vpc(session: Session, attribute: str = None) -> dict[str, Any] | Any:
    """
    Retrieve VPC ID based on the env_type (dev, test, stage, prod, tenant-hub)
    """
    ec2 = session.client("ec2")
    resp = ec2.describe_vpcs()
    vpc = resp.get("Vpcs")[0]
    return vpc[attribute] if attribute else vpc


def get_subnets(vpc_id: str, session: Session, attribute: str = None) -> list:
    """
    Retrieve subnets given the VPC ID and optionally filter by a specific attribute
    """
    ec2 = session.client("ec2")
    resp = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}])
    subnets = resp.get("Subnets", [])
    return [subnet[attribute] for subnet in subnets] if attribute else subnets


def is_advanced_networking_enabled(session: Session) -> bool:
    """
    Check if the environment has gitops-mcp advanced networking enabled given the VPC ID
    """

    ## check if VPC uses a /22 CIDR block
    ## this implies advanced networking is enabled
    vpc = get_vpc(session)
    vpc_id, vpc_cidr_block = vpc["VpcId"], vpc["CidrBlock"]
    network = ipaddress.ip_network(vpc_cidr_block)
    is_22 = network.prefixlen == 22
    subnets_cidr_blocks = get_subnets(vpc_id, session, attribute="CidrBlock")

    cidr_prefixes = [
        ipaddress.ip_network(subnet).prefixlen for subnet in subnets_cidr_blocks
    ]

    if not cidr_prefixes:
        return False

    all_25 = all(prefix == 25 for prefix in cidr_prefixes)

    ## Advanced networking is confirmed if the VPC is /22 and all subnets are /25
    return is_22 and all_25
