from __future__ import annotations
from pathlib import Path
from datetime import datetime
from re import match
from dataclasses import dataclass, fields
from csv import DictWriter
from tabulate import tabulate
from click import secho, style, prompt, Abort
from gitops_mcp.utils.common import get_config

@dataclass
class EnvironmentData:
    """ Represents a customer environment with its details. """
    environment: str
    account_id: str
    vpc_cidr: str
    size: str
    network: str
    cpu_instances: str
    memory_instances: str
    kubernetes_arch: str
    eks_version: str
    platform_version: str
    state: str

    @classmethod
    def headers(cls) -> dict[str, str]:
        """ Get formatted headers for the environment data table """
        return {f.name: f.name.replace("_", " ").title() for f in fields(cls)}

    @classmethod
    def from_json(cls, account: dict, **kwargs) -> EnvironmentData | None:
        """ Create an Environment instance from a dict """

        # If the account does not have a config or the efs file system deploy is None, return None
        config = account.get("config", {})
        if config.get("cde", {}).get("efs", {}).get("file_system", {}).get("deploy") is None:
            return None

        # If no deployment_size exists in the environment config, then use top level deployment_size
        size = account.get("deployment_size", kwargs.get("deployment_size"))
        cpu_instance_type = cls.get_instance_type(config=config, size=size, instance_family="cpu-optimized")
        memory_instance_type = cls.get_instance_type(config=config, size=size, instance_family="memory-optimized")
        kubernetes_arch = "ARM64" if match(pattern=r"^c[1-9]g\..+", string=cpu_instance_type) else "AMD64"

        return cls(
            environment=account.get("environment_type", ""),
            account_id=account.get("aws_account_id", ""),
            vpc_cidr=account.get("cidr", ""),
            size=size,
            network=kwargs.get("network_type", "NA"),
            cpu_instances=cpu_instance_type,
            memory_instances=memory_instance_type,
            kubernetes_arch=kubernetes_arch,
            eks_version=config.get("eks", {}).get("cluster_version", "NA"),
            platform_version=config.get("beluga", {}).get("version", "NA"),
            state=account.get("environment_state", "NA")
        )

    @staticmethod
    def get_instance_type(config: dict, size: str, instance_family: str) -> str:
        """ Get EC2 InstanceType from CMDB if set there, otherwise read the default value from config.yaml """

        # Get the value from the config if it exists
        if value := config.get("asg", {}).get(instance_family, {}).get("instance_type"):
            return value

        # If Graviton is enabled, use the Graviton instance type based on size from config.yaml
        if config.get("eks", {}).get("graviton_enabled", False):
            return get_config("InstanceTypesGraviton", key=size, default_value={}).get(instance_family, "NA")

        # Otherwise get the default instance type based on size from config.yaml
        return get_config("InstanceTypes", key=size, default_value={}).get(instance_family, "NA")

    @staticmethod
    def print_table(data: dict, to_csv: bool=False) -> None:
        """Print a list of Environment objects from raw account data."""

        if not data or data.get("accounts") is None:
            secho("Error: No environments found!", fg="red")
            raise Abort()

        # Following fields are set at the top level of the data
        kwargs = {"network_type": data.get("network_type", "NA"), "deployment_size": data.get("deployment_size")}

        rows = [env for account in data.get("accounts", []) if (env := EnvironmentData.from_json(account, **kwargs))]

        # Convert dataclass objects to dicts for tabulate
        table_data = [vars(row) for row in rows]

        # Print the table using tabulate
        secho(tabulate(table_data, headers=EnvironmentData.headers(), tablefmt="fancy_grid", colalign=("left",) * len(table_data[0])))

        # Write to CSV if requested
        if to_csv:
            # Write the data to a CSV file
            write_csv(table_data, filename=data.get('customer_dns_safe_name', 'environments'))

@dataclass
class CustomerData:
    """ Represents a customer with its details. """
    customer_name: str
    dns_name: str
    customer_id: str
    regions: str
    size: str
    network_type: str
    global_dns: str
    state: str
    created_at: str

    @classmethod
    def headers(cls) -> dict[str, str]:
        """ Get formatted headers for the customer data table """
        return {f.name: f.name.replace("_", " ").title() for f in fields(cls)}

    @classmethod
    def from_json(cls, customer: dict, signin_region: str) -> CustomerData:
        """ Create a Customer instance from a dict """

        dnsname = customer.get('customer_dns_safe_name')
        regions_data = get_regions_data(customer, signin_region)
        return cls(
            customer_name=customer.get("customer_name", dnsname),
            dns_name=dnsname,
            customer_id=customer.get('customer_id'),
            regions=format_regions(regions_data),
            size=customer.get('deployment_size', 'NA'),
            network_type=customer.get('network_type', 'NA'),
            state=customer.get('state', 'NA'),
            global_dns=regions_data.get('global_dns', 'NA'),
            created_at=parse_datetime(customer.get('created_datetime'))
        )

    @staticmethod
    def print_table(data: list[dict], signin_region: str, to_csv: bool=False) -> None:
        """ Print customer data in a table format """

        if not data:
            secho("Error: No customers found!", fg="red")
            raise Abort()

        # Parse the data into CustomerData objects and sort them by customer name
        rows = [CustomerData.from_json(item, signin_region) for item in data]
        rows.sort(key=lambda x: x.customer_name.lower())

        # convert dataclass objects to dicts for tabulate
        table_data = [vars(row) for row in rows]
        secho(tabulate(table_data, headers=CustomerData.headers(), tablefmt='fancy_grid', colalign=("left",) * len(table_data[0])))

        if to_csv:
            # Write the data to a CSV file
            write_csv(table_data, filename=f'customers-{signin_region}')

def get_regions_data(item: dict, signin_region: str) -> dict:
    """Get region information from a CMDB item."""

    output = {"primary_region": signin_region, "secondary_regions": "NA", "is_multi_region": "NA", "global_dns": "NA"}

    # If config is missing, return defaults
    config = item.get('config')
    if not config:
        return output

    # Primary region → parent region or signin region
    parent_region = item.get("parent", {}).get("region")
    output["primary_region"] = parent_region.split("-", 1)[1] if parent_region else signin_region

    # Secondary regions → all regions except primary
    secondary_candidates = set()
    if remotes := item.get("remotes", []):
        secondary_candidates = {reg for r in remotes if (reg := r.get("region_id")) and (reg := reg.split("-", 1)[1]) != output["primary_region"]}
        secondary_candidates |= {signin_region} if signin_region != output["primary_region"] else set()

    output["secondary_regions"] = ", ".join(sorted(secondary_candidates)) if secondary_candidates else "NA"

    # Get multi-region status
    multi_region = config.get("customer", {}).get("network", {}).get("is_multiregion")
    output["is_multi_region"] = "Yes" if (multi_region or len(secondary_candidates) > 1) else "No"

    # Get global DNS config
    global_dns = config.get("global_dns", {})
    if global_dns.get("enable_customer_hub_global_dns"):
        output["global_dns"] = "customer_hub"
    elif global_dns.get("deploy_shared_services_global_dns_records"):
        output["global_dns"] = "shared_services"

    return output

def format_regions(regions: dict[str, str]) -> str:
    """ Format a list of regions into a string for display """

    primary = regions.get("primary_region", "NA")
    secondary = regions.get("secondary_regions", "NA")
    return f"{primary.upper()}" if secondary == "NA" else f"{primary.upper()}*, {secondary.upper()}"

def parse_datetime(dt_str: str) -> str:
    """ Parse a datetime string and return it in a human-readable format. """

    # DynmoDB returns datetime with timezone (%z), but BackendAPI returns without timezone
    formats = ["%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S.%f%z"]
    for fmt in formats:
        try:
            return datetime.strptime(dt_str, fmt).strftime("%d %b %Y")
        except ValueError:
            continue

    return "NA"

def write_csv(data: list[dict], filename: str) -> None:
    """ Write customer data to a CSV file """

    csv_filepath = prompt("\nThe CSV file path", default=Path.home() / f"{filename}.csv")
    with open(csv_filepath, mode='w', newline='', encoding='utf-8') as file:
        writer = DictWriter(file, fieldnames=list(data[0].keys()))
        writer.writeheader()
        writer.writerows(data)

    secho(f"The data has been saved to: {style(csv_filepath, fg='green')}")
