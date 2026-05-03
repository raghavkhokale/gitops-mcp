from pathlib import Path
from getpass import getuser
from json import loads
from iterfzf import iterfzf
from tabulate import tabulate
from click import echo, secho, style, prompt, Abort
from gitops_mcp.utils.common import get_config, easy_paginator, get_template, run_cmd, update_prop
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.utils.kube_session import KubeSession
from gitops_mcp.utils.profile import AwsProfile
from gitops_mcp.ssm.ssm_param import SsmParameter
from gitops_mcp.utils.environment import Environment
from gitops_mcp.customer.version import Version
from gitops_mcp.secret.custom_secret import CustomSecret

def enable_pingone_to_p1as_sso(environment: Environment)-> None:
    """ Enable PingOne to P1AS SSO """

    echo(f"\nEnabling SSO from PingOne to P1AS for {style(environment, fg='green')}...\n")

    secrets = {'CLIENT_ID': '', 'CLIENT_SECRET': '', 'DISPLAY_NAME': '', 'ISSUER': ''}
    for key, _ in secrets.items():
        secrets[key] = prompt(f"Enter value for {style(key, fg='green')}", type=str, show_default=False).strip()

    # Update 'customer-p1-app' secret in sealed-secrets.yaml the customer-hub environment
    customer_secret = CustomSecret(environment, secrets, sealed_filename='sealed-secrets.yaml', secret_name='customer-p1-app', namespace='argocd', scope='strict')
    customer_secret.add_sealed_secret()

    # Set CUSTOMER_PINGONE_ENABLED=true in k8s-configs/base/env_vars
    update_prop(filepath=environment.base_env_vars_filepath, prop='CUSTOMER_PINGONE_ENABLED', value='true')
    secho(f"\n✅ The variable is updated as {style('CUSTOMER_PINGONE_ENABLED=true', fg='green')} in the file: {environment.base_env_vars_filepath}")

def print_nat_gateway_eips(aws_profile_names: list[str])-> None:
    """ Get NAT Gateway EIPs """
    nat_eips = {}
    for profile_name in aws_profile_names:
        session = AwsSession(profile_name=profile_name)
        nat_eips[session.profile.environment_type] = SsmParameter(session.client('ssm')).get_parameter_by_name(name='/pcpt/nat-gateway/eips')

    echo(tabulate(nat_eips.items(), headers=["Environment", "NAT Gateway EIP"], tablefmt="fancy_grid"))

def print_health_checks(profile_name: str, environment: str=None, product: str=None) -> None:
    """Print health check status for a service based on DNS, product, and environment."""

    session = AwsSession(profile_name=profile_name)
    client = session.client('route53')

    response = easy_paginator(client=client, method='list_health_checks', result_selector='HealthChecks')
    matched_checks = []

    for hc in response:
        config = hc.get('HealthCheckConfig', {})
        fqdn = config.get('FullyQualifiedDomainName', '')

        try:
            # Remove any trailing dots and split the FQDN into parts
            parts = parts = fqdn.strip('.').split('.')

            # Expecting FQDN format: product.env-dnsname.region.ping.cloud
            if len(parts) != 5:
                continue

            env_dns = parts[1].split('-')
            if len(env_dns) != 2:
                continue

            # If product is specified, then check it exists in the FQDN
            fqdn_product = parts[0]
            if product and product not in fqdn_product:
                continue

            # If environment is specified, then check it exists in the FQDN
            fqdn_env, _ = env_dns
            if environment and environment != fqdn_env:
                continue

            fqdn_region = parts[-3]

        except (IndexError, ValueError):
            continue  # Skip malformed FQDNs

        # All filters passed — collect relevant info
        is_healthcheck_disabled = bool(config.get('Inverted') or config.get('Disabled'))
        matched_checks.append({
            'Domain': fqdn,
            'Product': fqdn_product,
            'Environment': fqdn_env,
            'Region': fqdn_region.upper(),
            'Status': f"{style('Disabled', fg='red')}" if is_healthcheck_disabled else f"{style('Enabled', fg='green')}"
        })

    if not matched_checks:
        secho(
            f"No health checks found in '{profile_name}'" +
            (f", product '{product}'" if product else "") +
            (f", environment '{environment}'" if environment else ""),
            fg='yellow'
        )
        return

    matched_checks.sort(key=lambda x: x['Environment'])
    echo(tabulate(matched_checks, headers="keys", tablefmt="fancy_grid"))


def print_env_status(customer_dir: str=None, environment: str=None, profile_name: str=None)-> None:
    """ Show customer environment status """

    if customer_dir and environment:
        env = Environment(customer_dir=customer_dir, environment_type=environment)
    else:
        env = Environment(aws_profile=AwsProfile(profile_name))

    msg = f"{env.customer_name} [{env.environment_type}] / {env.aws_profile.p1as_region.upper()} "
    echo(f"Printing the environment status for {style(msg, fg='cyan')}\n")

    ssm = SsmParameter(env.session.client('ssm'))
    ssm_metadata = loads(ssm.get_parameter_by_name(name='/pcpt/customer/customer-metadata'))['customer-metadata']
    http_metadata = Version(env.customer_name, env.primary_region_p1as, [env.environment_type]).metadata
    efs_metadata = env.session.client('efs').describe_file_systems(FileSystemId=ssm.get_parameter_by_name(name='/pcpt/service/storage/efs/uri'))['FileSystems'][0]

    def _format_efs(response: dict)-> str:
        """ Get EFS info """
        mode = response['ThroughputMode']
        size = f"{response['SizeInBytes']['Value'] / (1024**3):.2f} GiB"
        if 'ProvisionedThroughputInMibps' in response:
            throughput = f"{response['ProvisionedThroughputInMibps']} MiB/s"
            return f'{mode} ({throughput}, {size})'

        return f'{mode} ({size})'

    echo(f"Customer Name:         {style(env.customer_name + ' / ' + env.aws_profile.p1as_region.upper(), fg='green', bold=True)}")
    echo(f"Environment:           {style(env.environment_type, fg='green', bold=True)}")
    echo(f"Created at:            {style(env.eks.created_at, fg='green')}")
    echo(f"AWS account id:        {style(env.aws_account_ids[env.aws_profile.aws_region], fg='green')}")
    echo(f"Customer id:           {style(ssm.get_parameter_by_name(name='/pcpt/customer/customer-id'), fg='green')}")
    echo(f"Size:                  {style((env.size or ssm_metadata['size']), fg='green')}")
    echo(f"Platform version:      {style(env.platform_version, fg='green')}")
    echo(f"EKS version:           {style(env.eks, fg='green')}")
    echo(f"ArgoCD status:         {style(env.argocd, fg='green' if env.argocd.is_healthy else 'yellow')}")
    echo(f"Pods status:           {style(env.pods, fg='green' if env.pods.is_healthy else 'yellow')}")

    if env.aws_profile.aws_region == env.primary_region:        # Elasticsearch or Opensearch exists in primary region only
        echo(f"{'Elasticsearch status:' if env.search.cluster_name == 'Elasticsearch' else 'OpenSearch status:   '}  {env.search}")
        if "v1.18" in env.platform_version:                     # EFS is used only in platform v1.18.x
            echo(f"EFS mode:              {style(_format_efs(efs_metadata), fg='green')}")

    echo(f"Primary region:        {style(env.primary_region_p1as.upper() + ' (' + env.primary_region + ')', fg='green')}")
    if env.secondary_regions_p1as:
        secondary_regions = f"{', '.join(env.secondary_regions_p1as).upper()} ({', '.join([get_config('RegionTypes', key=r) for r in env.secondary_regions_p1as])})"
        echo(f"Secondary region(s):   {style(secondary_regions, fg='green')}")

    echo(f"Base DN:               {style(env.base_env_vars['USER_BASE_DN'], fg='green')}")
    echo(f"PGO Enabled:           {style(env.base_env_vars['PF_PROVISIONING_ENABLED'], fg='green')}")
    echo(f"Network Type:          {style(get_config('NetworkTypes')[ssm_metadata['networkType']] + ' (' + ssm_metadata['networkType'] + ')', fg='green')}")
    echo(f"NAT Gateway EIP:       {style(ssm.get_parameter_by_name(name='/pcpt/nat-gateway/eips'), fg='green')}")
    echo(f"NLB EIP Alloc IDs:     {style(ssm.get_parameter_by_name(name='/pcpt/elastic-ips/nlb/nginx-public'), fg='green')}")

    if http_metadata:
        echo('URLs:')
        echo(f"{style('- admin: ', fg='yellow')}" + f"{', '.join(http_metadata[env.environment_type]['urls']['admin_urls'])}")
        echo(f"{style('- product: ', fg='yellow')}" + f"{', '.join(http_metadata[env.environment_type]['urls']['product_urls'])}")
        echo(f"{style('- others: ', fg='yellow')}" + f"{', '.join(http_metadata[env.environment_type]['urls']['other_urls'])}")


def print_aws_config(customer_dir: str, environments: list[str]):
    """ Show AWS config for a customer """

    valid_environments = Environment.get_valid_environments(customer_dir, environments)
    echo(f"Generating the config profiles for {style(customer_dir, fg='green')} [{style(', '.join(valid_environments), fg='green')}] environment(s)...\n")
    profiles: dict[str, list] = {"AWS Config Profiles": [], "AWS Plugin Profiles": []}

    for e in valid_environments:
        env = Environment(customer_dir=customer_dir, environment_type=e, new_branch=e)

        for aws_region in env.aws_regions:
            aws_account_id = env.aws_account_ids[aws_region]
            region = get_config('RegionTypes', value=aws_region)

            aws_profile = get_template(template='aws-profile.j2', customer_name=env.customer_name, environment=env.environment_type, aws_account_id=aws_account_id, stage=env.stage, p1as_region=region, aws_region=aws_region)
            plugin_profile = get_template(template='aws-plugin.j2', customer_name=env.customer_name, environment=env.environment_type, aws_account_id=aws_account_id, stage=env.stage, p1as_region=region)

            profiles['AWS Config Profiles'].append(aws_profile)
            profiles['AWS Plugin Profiles'].append(plugin_profile)

    # Print profiles
    for key, values in profiles.items():
        secho('*' * len(key) + f'\n{key}\n' + '*' * len(key), fg='green')
        for profile in values:
            echo(f'{profile}\n')


def login_aws(profile_name: str, service: str, local_port: int, debug: bool = False):
    """ Login to AWS management server or port-forward to a service in the management server """

    aws_session = AwsSession(profile_name=profile_name, debug=debug)
    if service:
        echo(f"\n⚙️ Port-forwarding to management server with AWS profile {style(profile_name, fg='green')} ...")
        aws_session.port_forward_to_management_server(service, local_port)
    else:
        echo(f"\n⚙️ Logging into the management server with AWS profile {style(profile_name, fg='green')} ...")
        aws_session.connect_to_management_server()


def login_kube(cluster_name: str, service: str, local_port: int, debug: bool = False):
    """ Login to Kube cluster or port-forward to a service in the cluster """

    kube_session = KubeSession(cluster_name=cluster_name, debug=debug)
    if service:
        echo(f"\n🚀 Port-forwarding to Kube (teleport) cluster {style(cluster_name, fg='green')} ...")
        kube_session.port_forward_to_kube_cluster(service, local_port)
    else:
        echo(f"\n🚀 Logging into  Kube (teleport) cluster {style(cluster_name, fg='green')} ...")
        kube_session.login_cluster()


def select_aws_or_kube(aws_profiles: set[str], kube_clusters: set[str]) -> str:
    """ Select AWS profile or Kube cluster using fuzzy finder """

    # ANSI color codes
    COLOR_AWS = "\033[33m"
    COLOR_KUBE = "\033[38;5;39m"
    COLOR_RESET = "\033[0m"

    display_items = []
    for profile in sorted(aws_profiles):
        display_items.append(f"{COLOR_AWS}[AWS]{COLOR_RESET}  {profile}")

    for cluster in sorted(kube_clusters):
        display_items.append(f"{COLOR_KUBE}[KUBE]{COLOR_RESET} {cluster}")

    msg = "AWS profile or Kube cluster" if (aws_profiles and kube_clusters) else "AWS profile" if aws_profiles else "Kube cluster"

    selected_label = iterfzf(display_items, extended=True, ansi=True, prompt=f"🎯 Select a {msg}: ")
    return selected_label.split(maxsplit=1)[-1]


def is_sudoers_file() -> bool:
    """ Check if sudoers file exists for the given customer and environment """

    username = getuser()
    sudoers_file = Path(f"/etc/sudoers.d/{username}")
    if sudoers_file.is_file():
        secho(f"✅ Sudoers file exists: {sudoers_file}")
        return True

    secho(f"\n❌ Missing sudoers file: /etc/sudoers.d/{username}", fg='red')
    secho("This file is required to run privileged operations without prompting for your password.", fg='yellow')
    secho("\n👉 To create it, run the following commands:", fg='cyan')
    echo(f'  echo "{username} ALL=(ALL) NOPASSWD: /usr/bin/sed, /sbin/pfctl" | sudo tee /etc/sudoers.d/{username}')
    echo(f"  sudo chmod 0440 /etc/sudoers.d/{username}")
    raise Abort()

def ensure_pf_anchor(anchor: str = "beops-cli") -> bool:
    """ Ensure PF (packet filter) 'rdr-anchor "beops-cli"' is present in /etc/pf.conf """

    # Check if the anchor already exists in /etc/pf.conf and enable it if it does
    pf_conf = Path("/etc/pf.conf")
    anchor_line = f'rdr-anchor "{anchor}"'
    lines = pf_conf.read_text(encoding="utf-8").splitlines()
    if anchor_line in lines:
        run_cmd("sudo pfctl -eq 2> /dev/null", shell=True)
        echo(f"✅ PF (packet filter) is enabled and {anchor_line} exists in {pf_conf}.")
        return True

    # Add the anchor line if it does not exist in /etc/pf.conf
    secho(f"\n⚠️ Missing {anchor_line} in {pf_conf}", fg="yellow")
    sed_cmd = (
        f"sudo sed -i.bak '/^rdr-anchor .*com.apple\\/*/a\\\n"
        f'{anchor_line}\n'
        f"' {pf_conf}"
    )

    run_cmd(sed_cmd, shell=True)
    secho(f"✅ Added '{anchor_line}' to {pf_conf}")

    # Reload pfctl to apply changes
    run_cmd(f"sudo pfctl -f {pf_conf} && sudo pfctl -e", shell=True)
    return True

def get_shared_services_profile(region: str=None) -> str:
    """ Get the shared-services profile name optionally filtered by region """

    profiles = AwsProfile.get_profiles('shared-services')
    if not profiles:
        secho("Error: No 'shared-services' profiles found in ~/.aws/config", fg='red')
        raise Abort()

    # Filter profiles by region
    if region:
        profile_name = [p for p in profiles if p.split('@')[-1] == region]
        if not profile_name:
            secho(f"Error: No 'shared-services' profile found for '{region}' region in ~/.aws/config!", fg='red')
            raise Abort()

        return profile_name[0]

    return iterfzf(AwsProfile.get_profiles("shared-services"), prompt="Select profile: ")