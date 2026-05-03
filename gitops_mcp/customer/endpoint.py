"""" Misc utils """
from ipaddress import IPv4Network, collapse_addresses
from click import echo, secho, style, prompt, Choice, Abort
from gitops_mcp.utils.environment import Environment
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.utils.common import get_template, update_custom_kust, update_prop, replace_text

class Endpoint:
    """ Endpoint class """

    PRODUCTS = ['pingdirectory', 'pingdirectory-sync', 'pingfederate', 'pingaccess', 'pingaccess-was']
    ENDPOINT_TYPES = ['https', 'ldaps']

    def __init__(self, environment: Environment, product: str=None, endpoint_type: str=None)-> None:
        self.environment: Environment = environment
        self.product: str = product or prompt('\nEndpoint product', type=Choice(self.PRODUCTS))
        self.endpoint_type: str = self._get_endpoint_type(endpoint_type)

    def _get_endpoint_type(self, endpoint_type: str)-> str:
        """ Get product endpoint type """

        # pingdirectory endpoint type can be either 'ldaps' or 'https' -> ldaps://ext-pingdirectory-admin.* or https://ext-pingdirectory.*
        if self.product == 'pingdirectory':
            return endpoint_type or prompt('\nPingDirectory endpoint type', type=Choice(self.ENDPOINT_TYPES))

        # pingdirectory-sync endpoint type is always 'ldaps'
        if self.product == 'pingdirectory-sync':
            return 'ldaps'

        # Default endpoint type is 'https'
        return 'https'

    def enable_endpoint(self)-> None:
        """ Enable pd or pd-sync endpoint """

        # PingDirectory LDAPS endpoints must be on the allowed list on the PingDirectory connection handler in PR repo
        if self.endpoint_type == 'ldaps' and self.product == 'pingdirectory':
            self._update_pr()

        # Update resources in cluster-state-repo
        self._update_csr()

    def create_merge_requests(self)-> None:
        """ Create merge requests for the changes made in CSR and PR repos """

        echo(f"\nℹ️ Enabling {style(self.product, fg='green')} endpoint for the environment {style(self.environment, fg='green')} ...")

        message: str = f'Enable {self.product} endpoint for {self.environment.environment_type}'

        # Create merge request for cluster-state-repo
        csr_mr = self.environment.create_merge_request(self.environment.csr_path, message=message)

        # Create merge request for profile-repo for PingDirectory only
        pr_mr = ''
        if self.product == 'pingdirectory':
            pr_mr = self.environment.create_merge_request(self.environment.pr_path, message=message)

        secho('\nMerge request(s):', fg='green')
        echo(f"{csr_mr}\n{pr_mr}")

    def _update_csr(self)-> str:
        """ Make cluster-state-repo changes """

        # For LDAPS endpoints, enable the service endpoint for PingDirectory and PingDirectorySync
        if self.endpoint_type == 'ldaps' and self.product in ['pingdirectory', 'pingdirectory-sync']:
            self._enable_svc_endpoint()
        # For HTTPS endpoints, add the product into EXTERNAL_INGRESS_ENABLED in base/env_vars file
        else:
            self._enable_external_endpoint()

    def _enable_external_endpoint(self)-> None:
        """ Enable external admin endpoint for (PF, PD, PA, PA-WAS) """

        # If product is a microservice, then enable the external endpoint in the microservice's values.yaml file; otherwise, enable it in base/env_vars file
        if self.product in self.environment.microservices:
            self._enable_ext_endpoint_microservice()
        else:
            self._enable_ext_endpoint_env_vars()

    def _enable_svc_endpoint(self)-> None:
        """ Enable global endpoint for (PingDirectory, PingDirectorySync) via LoadBalancer service """

        # If endpoint service already exists in the CSR repo, then exit
        filename = 'public-pd-admin.yaml' if self.product == 'pingdirectory' else 'pdsync-service.yaml'
        filepath = self.environment.get_custom_resources_dir(self.product) / filename
        if filepath.exists():
            secho(f"\nError: The file '{filepath.name}' already exists in the CSR repo!", fg='red')
            raise Abort()

        # Write the filename and add into base/customer-resources/kustomization.yaml
        filepath.write_text(data=get_template(filepath.name), encoding='utf-8')
        update_custom_kust(self.environment.custom_resources_kust, filepath.name)
        echo(f"\n✅ The files are updated in the CSR repo: {style(f'{self.environment.custom_resources_dir}/{{{self.environment.custom_resources_kust.name}, {filepath.name}}}', fg='green')}")

    def _update_pr(self)-> str:
        """ Make profile-repo changes """

        filepath = self.environment.pr_path.joinpath('profiles/pingdirectory/pd.profile/dsconfig/22-publicpd-connectionproperties.dsconfig')
        if filepath.exists():
            secho(f"\n⚠️ The file '{filepath.name}' already exists in the PR repo!", fg='yellow')
            return

        # If whitelist IPs are not provided and if they are not added into 22-publicpd-connectionproperties.dsconfig, then exist
        client_ips = prompt(f"\nClient IP address(es) for {style(self.product, fg='green')} [comma-separated]").strip()

        # Save the file 22-publicpd-connectionproperties.dsconfig
        data = get_template(template=filepath.name, environment=self.environment.environment_type, client_cidr=self._format_cidrs(client_ips), vpc_cidr=self._get_vpc_cidrs())
        filepath.write_text(data, encoding='utf-8')
        echo(f"\n✅ The file is updated into the PR repo: {style(filepath, fg='green')}\n")

    def _format_cidrs(self, client_ips: str)-> list[str]:
        """ Format CIDR  """

        # Parse IPs, collapse them to CIDR notation where possible
        ip_networks = [IPv4Network(ip.strip(), strict=False) for ip in client_ips.split(',') if ip.strip()]
        cidr_blocks = list(collapse_addresses(ip_networks))

        # Add trailing backslash to each entry except the last
        return [f"{cidr.with_prefixlen} \\" if i < len(cidr_blocks)-1 else f"{cidr.with_prefixlen}" for i, cidr in enumerate(cidr_blocks)]

    def _get_vpc_cidrs(self)-> list[str]:
        """ Get VPC CIDR """
        vpc_cidr = []
        for profile in self.environment.profile_names:
            echo(f"\nFetching VPC CIDR for {style(profile, fg='green')} ...")
            response = AwsSession(profile_name=profile).client('ec2').describe_vpcs()
            vpc_cidr.append(response['Vpcs'][0]['CidrBlockAssociationSet'][0]['CidrBlock'])

        return vpc_cidr

    def _enable_ext_endpoint_env_vars(self)-> None:
        """ Enable external admin endpoint in base/env_vars file """

        prop = self.environment.base_env_vars.get('EXTERNAL_INGRESS_ENABLED')
        if self.product in prop:
            secho(f"\nError: The external admin endpoint for {self.product!r} is already enabled in base/env_vars!", fg='red')
            raise Abort()

        prop = prop + f" {self.product}" if prop else self.product
        update_prop(filepath=self.environment.base_env_vars_filepath, prop='EXTERNAL_INGRESS_ENABLED', value=f'"{prop.strip()}"')
        echo(f"\n✅ The file is updated in the CSR repo: {style(self.environment.base_env_vars_filepath, fg='green')}")

    def _enable_ext_endpoint_microservice(self)-> None:
        """ Enable external admin endpoint in microservice's values.yaml file """

        for region in self.environment.aws_regions:
            values_filepath = self.environment.microservices.get(self.product) / f"{region}/values.yaml"
            values = values_filepath.read_text(encoding="utf-8")
            if "enableExternalIngress: false".lower() not in values.lower():
                secho(f"\nError: The external admin endpoint for {self.product!r} is already enabled in {values_filepath}", fg='red')
                raise Abort()

            replace_text(file=values_filepath, src="enableExternalIngress:.*", dst="enableExternalIngress: true")
            echo(f"\n✅ The file is updated in the CSR repo: {style(values_filepath, fg='green')}")