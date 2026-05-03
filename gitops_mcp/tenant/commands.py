""" Tenant module """
import click
from iterfzf import iterfzf
from gitops_mcp.tenant.dynamodb import DynamoDB
from gitops_mcp.tenant.backend_api import BackendAPI
from gitops_mcp.utils.profile import AwsProfile
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.utils.tsh_session import TshSession
from gitops_mcp.utils.environment import Environment
try:
    from gitops_mcp.utils.pingone import SSO  # noqa: F401  P1AS-specific; see examples/p1as/utils/pingone.py
except ImportError:
    SSO = None  # type: ignore[assignment]
from gitops_mcp.tenant.provisioning import Provisioning
from gitops_mcp.tenant.endpoint import Endpoint
from gitops_mcp.tenant.data_classes import TenantData, EnvironmentData
from gitops_mcp.utils.common import get_config, get_environment_types
from gitops_mcp.tenant.utils import print_nat_gateway_eips, print_env_status, print_health_checks, print_aws_config, \
    login_aws, login_kube, select_aws_or_kube, is_sudoers_file, ensure_pf_anchor, enable_sso_to_org, get_shared_services_profile


@click.group()
def tenant():
    """ Login and query into tenant environment(s) """


### Login into a gitops-mcp tenant environment via AWS profile or Kube (teleport) cluster ###
@tenant.command()
@click.option('-p', '--profile_name', help='Login to management server by AWS profile')
@click.option('-c', '--cluster_name', help='Login to Kube (teleport) cluster')
@click.option('-s', '--service', help='Connect to a service via port-forward. Use -s or -s <service_name>', is_flag=False, flag_value=True)
@click.option('-l', '--local-port', type=int, default=8443, show_default=True, help='Local port for port-forward')
@click.option('--aws-only', help='List AWS profiles only (exclude kube clusters)', is_flag=True)
@click.option('--kube-only', help='List Kube clusters only (exclude AWS profiles)', is_flag=True)
@click.option('--debug', help='Print debug messages', is_flag=True)
def login(profile_name, cluster_name, service, local_port, aws_only, kube_only, debug):
    """ Login into an environment or service via AWS profile or Teleport (kube) cluster"""

    # If service is provided, then check if sudoers file exists and ensure pf anchor is set in /etc/pf.conf
    if service:
        click.secho("\n🔐 Validating privileged setup for port-forwarding ...", fg="cyan")
        is_sudoers_file()
        ensure_pf_anchor()

    # 1. If AWS profile is provided, then login into management server
    if profile_name:
        return login_aws(profile_name, service, local_port, debug)

    # 2. If Kube cluster is provided, then login into it
    if cluster_name:
        return login_kube(cluster_name, service, local_port, debug)

    # 3. Otherwise list all AWS profiles and Kube cluster
    msg = "AWS profiles" if aws_only else "Kube clusters" if kube_only else "AWS profiles and Kube clusters"
    click.secho(f"\n🧭 Listing {msg} ...\n", fg="bright_cyan")
    kube_clusters = TshSession().cluster_names if not aws_only else set()
    aws_profiles = AwsProfile.get_profiles() if not kube_only else set()
    selected = select_aws_or_kube(aws_profiles, kube_clusters)

    if selected in kube_clusters:
        login_kube(selected, service, local_port, debug)
    elif selected in aws_profiles:
        login_aws(selected, service, local_port, debug)
    else:
        click.echo("❌ No valid selection made.")


### List all tenants in a gitops-mcp region ###
@tenant.command()
@click.option('-p', '--profile', help='AWS config profile name (SharedServices only)')
@click.option('-r', '--region', type=click.Choice(get_config('RegionTypes').keys()), help="gitops-mcp region")
@click.option('--to_csv', help="Export tenants data to a CSV file", is_flag=True, default=False)
def list_tenants(profile, region, to_csv):
    """ Show all tenants in a gitops-mcp region """

    profile_name = profile or get_shared_services_profile(region)
    session = AwsSession(profile_name=profile_name)
    click.echo(f"\nListing all tenants in {click.style(session.profile.region_code.upper(), fg='green')} ...\n")

    # Fetch all items from the DynamoDB table
    data = DynamoDB(session=session).get_tenants()
    # data = BackendAPI(session).list_tenants()                       # Due to limitation in Backend API can't find out multi-regions from the response
    TenantData.print_table(data, session.profile.region_code, to_csv)


#### Show all environments for a tenant in a gitops-mcp region ###
@tenant.command()
@click.option('-c', '--dnsname', help='Tenant DNS name')
@click.option('-r', '--region', type=click.Choice(get_config('RegionTypes').keys()), help="Tenant gitops-mcp region")
@click.option('--to_csv', help="Export environments data to a CSV file", is_flag=True, default=False)
def list_envs(dnsname, region, to_csv):
    """ Show all environment(s) for a tenant in a gitops-mcp region """

    # Validate that both dnsname and region are provided together
    if (dnsname and not region) or (region and not dnsname):
        raise click.UsageError("Options '-c, --dnsname' and '-r, --region' must be used together.")

    profile_name = get_shared_services_profile(region)
    session = AwsSession(profile_name=profile_name)
    backend_api = BackendAPI(session)

    # If dnsname is not provided, then fetch all tenants in the region via BackendApi
    if not dnsname:
        click.secho(f"\nFetching all tenants from {click.style(session.profile.region_code.upper(), fg='green')} ...\n")
        tenants = backend_api.get_tenants()
        dnsname = iterfzf([c.get("tenant_dns_safe_name") for c in tenants], prompt="Select tenant: ")

    click.secho(f"\nListing environments for {click.style(dnsname, fg='green')} in {click.style(session.profile.region_code.upper(), fg='green')} ...\n")
    data = backend_api.get_environments(dnsname)
    EnvironmentData.print_table(data, to_csv)


### Show NAT Gateway Egress IPs for a tenant ###
@tenant.command()
@click.option('-p', '--profile', help='AWS tenant-hub profile name for tenant')
@click.option('-c', '--dnsname', help='Tenant DNS name')
@click.option('-r', '--region', help='gitops-mcp region', type=click.Choice(get_config('RegionTypes').keys()))
def show_eips(profile, dnsname, region):
    """ Show NAT Gateway Egress IPs """

    # Validate that both dnsname and region are provided together
    if (dnsname and not region) or (region and not dnsname):
        raise click.UsageError("Options '-c, --dnsname' and '-r, --region' must be used together.")

    aws_profile = AwsProfile(profile_name=profile or f'tenant-hub-{dnsname}@{region}')
    tenant_profiles = AwsProfile.get_profiles(aws_profile.tenant_name, region_codes=[aws_profile.region_code])

    click.echo(f"\nGetting NAT Gateway EIP(s) for {click.style(f'{aws_profile.tenant_name.title()} / {aws_profile.region_code.upper()}', fg='green')} ...\n")
    print_nat_gateway_eips(aws_profile_names=tenant_profiles)


### Show Route 53 health checks for a tenant (from tenant-hub account)###
@tenant.command()
@click.option('-c', '--dnsname', help='Tenant DNS name')
@click.option('-r', '--region', help='gitops-mcp primary region', type=click.Choice(get_config('RegionTypes').keys()))
@click.option('-e', '--environment', help='Show provided environment only', type=click.Choice(['stage', 'prod']))
@click.option('-p', '--product', help='Show provided product only', type=click.Choice(['pingaccess', 'pingfederate', 'pingdirectory']))
def show_healthchecks(dnsname, region, environment, product):
    """ Show Route 53 health checks for a tenant (from tenant-hub account) """

    # Validate that both dnsname and region are provided together
    if (dnsname and not region) or (region and not dnsname):
        raise click.UsageError("Options '-c, --dnsname' and '-r, --region' must be used together.")

    # If tenant's chub profile name is found,  then use it directly, otherwise select from the list of tenant profiles
    profiles = AwsProfile.get_profiles(environments=['tenant-hub'], dns_name=dnsname, region_codes=[region] if region else None)
    tenant_profile = next(iter(profiles)) if len(profiles) == 1 else iterfzf(profiles, prompt="Select tenant's chub (primary) profile: ")

    click.echo(f"\nGetting health checks from {click.style(tenant_profile, fg='green')} ...\n")
    print_health_checks(profile_name=tenant_profile, environment=environment, product=product)


### Show environment status ###
@tenant.command()
@click.option('-c', '--tenant-dir', help='Tenant CSR directory name')
@click.option('-e', '--environment', help='Tenant environment', type=click.Choice(get_environment_types()))
@click.option('-p', '--profile', help='AWS config profile name')
def show_env_status(tenant_dir, environment, profile):
    """ Show environment status (Pods health, ArgoCD, OS status and more) """

    print_env_status(tenant_dir, environment, profile)


### Show AWS config for a tenant ###
@tenant.command()
@click.option('-c', '--tenant-dir', required=True, help='Tenant CSR directory name')
@click.option('-e', '--environment', multiple=True, show_default="all environments", type=click.Choice(get_environment_types()), default=get_environment_types())
def show_aws_config(tenant_dir, environment):
    """ Show AWS config for a tenant """

    print_aws_config(tenant_dir, environment)


### Enable PingFederate Outbound Provisioning (PGO) for a tenant ###
@tenant.command()
@click.option('-c', '--tenant-dir', help='Tenant CSR directory name')
@click.option('-e', '--environment', help='Tenant environment', type=click.Choice(get_environment_types(exclude='tenant-hub')))
@click.option('-t', '--ticket', help='Jira ticket number')
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Dry run (Skip merge request)")
def enable_pgo(tenant_dir, environment, ticket, dry_run):
    """ Enable PingFederate Outbound Provisioning (PGO) """

    env = Environment.get_environment(tenant_dir, environment, ticket, dry_run)
    Provisioning(env).enable()

    # If dry_run is True, then don't create merge requests
    if dry_run:
        click.echo(f"Please review the changes in the CSR repo dir and create a merge request manually: {click.style(env.csr_path, fg='green')}")
        raise click.Abort()

    mr_url = env.create_merge_request(env.csr_path, message=f'Enable PF Provisioning (PGO) for {env.environment_type}')
    click.echo(f"{click.style('Merge request:', fg='green')}\n{mr_url}")


### Enable global/external endpoint for PingDirectory, PingDataSync, PingDataSync, PingFederate, PingAccess, PingAccess-WAS ###
@tenant.command()
@click.option('-c', '--tenant-dir', help='Tenant CSR directory name')
@click.option('-e', '--environment', help='Tenant environment', type=click.Choice(get_environment_types()))
@click.option('-p', '--product', type=click.Choice(Endpoint.PRODUCTS), help='Endpoint products')
@click.option('-n', '--endpoint-type', type=click.Choice(Endpoint.ENDPOINT_TYPES), help='Pingdirectory endpoint type')
@click.option('-t', '--ticket', help='Jira ticket number')
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Dry run (Skip merge request)")
def enable_endpoint(tenant_dir, environment, product, endpoint_type, ticket, dry_run):
    """ Enable external endpoint for PingDirectory, PingDataSync, PingFederate, PingAccess, PingAccess-WAS """

    env = Environment.get_environment(tenant_dir, environment, ticket, dry_run)
    endpoint = Endpoint(env, product, endpoint_type)
    endpoint.enable_endpoint()

    if dry_run:
        click.echo(f"Please review the changes in the CSR repo dir and create a merge request manually: {click.style(env.csr_path, fg='green')}")
        raise click.Abort()

    endpoint.create_merge_requests()


### Enable SSO from SSO to gitops-mcp ###
@tenant.command()
@click.option('-c', '--tenant-dir', help='Tenant CSR directory name')
@click.option('-t', '--ticket', help='Jira ticket number')
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Dry run (Skip merge request)")
def enable_sso(tenant_dir, ticket, dry_run):
    """ Enable SSO from SSO to gitops-mcp """

    env = Environment.get_environment(tenant_dir=tenant_dir, environment_type='tenant-hub', jira_ticket=ticket, dry_run=dry_run)
    enable_sso_to_org(env)

    if dry_run:
        click.echo(f"Please review the changes in the CSR repo dir and create a merge request manually: {click.style(env.csr_path, fg='green')}")
        raise click.Abort()

    mr_url = env.create_merge_request(repo_path=env.csr_path, message='Enable SSO from SSO to gitops-mcp')
    click.echo(f"\n{click.style('Merge request:', fg='green')}\n{mr_url}")


### Set user population in SSO ###
# This subcommand depends on the P1AS-specific SSO client (pingone.py)
# which lives under examples/p1as/. It's only registered when that
# client is available — in the OSS install it's silently skipped.
if SSO is not None:

    @tenant.command()
    @click.option('-u', '--username', help='SSO username (e.g Firstname.Lastname_ga_us1_user)')
    @click.option('-e', '--environment', help='SSO environment', type=click.Choice(SSO.env_names))
    def set_population(username, environment):
        """ Set user population in SSO """

        env_name = environment or iterfzf(SSO.env_names, prompt='Select SSO environment: ')
        sso = SSO(env_name)
        sso.update_user_population(username=username)
