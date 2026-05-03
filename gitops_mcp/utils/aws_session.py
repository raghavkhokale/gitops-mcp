""" AWS session """
from pathlib import Path
from re import search, DOTALL
from boto3 import Session, client as boto3_client, resource as boto3_resource
from botocore.credentials import JSONFileCache
from botocore.exceptions import ClientError
from botocore.config import Config
from click import style, secho, confirm, Abort
from gitops_mcp.utils.common import run_cmd, run_management_server_command, get_config, get_environment_types, print_env_label, PORT_FWD_CMD, START_SESSION_CMD
from gitops_mcp.utils.profile import AwsProfile
try:
    from gitops_mcp.utils.pingone import SSO  # noqa: F401  P1AS-specific; see examples/p1as/utils/pingone.py
except ImportError:
    SSO = None  # type: ignore[assignment]
from gitops_mcp.tenant.port_forward import PortForward

class AwsSession:
    """" Aws Session """
    def __init__(self, profile_name: str=None, profile: AwsProfile=None, assume_role: str=None, debug: bool=False):
        self.debug: bool = debug
        self.profile: AwsProfile = profile or AwsProfile(profile_name, debug=self.debug)
        self.role_name: str = assume_role or self.profile.role_name

        # Login to saml2aws
        self._session: Session = self._get_aws_session()

        # Validate aws account id is correct for the profile name
        self._validate_environment()

        # Following attributes would be setup via property decorator
        self._management_server_id: str = None

        # Store frozen credentials
        self.cred = self._session.get_credentials().get_frozen_credentials()
        self.access_key: str = self.cred.access_key
        self.secret_key: str = self.cred.secret_key
        self.session_token: str = self.cred.token
        self.account_id: str = self.cred.account_id

    @property
    def management_server_id(self)-> str:
        """ Management server EC2 instance id """
        if self._management_server_id is None:
            self._management_server_id = self.get_instance_id()

        return self._management_server_id

    def _get_aws_session(self) -> Session:
        """ Get Boto3 session, ensuring re-authentication only if necessary. """

        session = Session(profile_name=self.profile.profile_name)

        # If credentials are expired, re-authenticate
        if not self.is_session_valid(session):
            secho("\n🔐 saml2aws session expired or missing. Re-authenticating...\n", fg='yellow')
            run_cmd(command=f'saml2aws login -a {self.profile.source_profile}', shell=True, debug=self.debug)
            session = Session(profile_name=self.profile.profile_name)

        # If the user needs to assume PlatformAssumedRole, the environment must be tenant-hub
        if self.role_name == get_config('RoleTypes')['platform'] and self.profile.environment_type == 'tenant-hub':
            session=Session(profile_name=self.profile.source_profile)
            role_arn = self.profile.role_arn.replace(self.profile.role_name, self.role_name)
            credentials = session.client("sts").assume_role(RoleArn=role_arn, RoleSessionName='beops-cli')["Credentials"]
            return Session(credentials['AccessKeyId'], credentials['SecretAccessKey'], credentials['SessionToken'], self.profile.aws_region)

        # Enable caching for assume-role
        session._session.get_component('credential_provider').get_provider('assume-role').cache = JSONFileCache(f'{Path.home()}/.aws/cli/cache')

        return session

    def client(self, service_name: str)-> boto3_client:
        """" Get boto3 client """
        return self._session.client(service_name, config=Config(retries = {'max_attempts': 10, 'mode': 'standard'}))

    def resource(self, service_name: str)-> boto3_resource:
        """" Get boto3 resource """
        return self._session.resource(service_name, config=Config(retries = {'max_attempts': 10, 'mode': 'standard'}))

    def is_session_valid(self, session: Session=None) -> bool:
        """Check if the given session has valid credentials."""
        try:
            self.get_caller_identity(session)
            return True
        except ClientError as err:
            code = err.response.get('Error', {}).get('Code')
            if code == 'ExpiredToken':
                return False
            secho(f"Error: Session validation failed: {err}", fg='red')
            raise Abort() from err

    def get_caller_identity(self, session: Session=None) -> dict:
        """ Get caller identity """
        session = session or self._session
        return session.client('sts').get_caller_identity()

    def _validate_environment(self)-> bool:
        """ Validate tenant environment """

        # No account id validation for non-GA environment
        if self.role_name != get_config('RoleTypes', key='platform') or '-ga' not in self.profile.source_profile:
            return True

        # Tenant environment domain
        response = self.client('route53').list_hosted_zones_by_name()
        domain = [zone['Name'] for zone in response['HostedZones'] if zone['Name'].endswith('ping.cloud.')][0]

        # Validate tenant-hub environment account
        if self.profile.environment_type == 'tenant-hub' and self.profile.tenant_name in domain:
            return True

        # Validate dev, test, stage, prod environment account
        if self.profile.environment_type in get_environment_types(exclude='tenant-hub') and \
            all(v in domain for v in [self.profile.environment_type, self.profile.tenant_name, self.profile.region_code]):
            return True

        secho(f"\nThe tenant environment aws profile {self.profile.profile_name} doesn't match the domain {domain}", fg='red', bold=True)
        secho('Please check if the aws account id is correct in the aws profile.', fg='red')
        raise Abort()

    def get_instance_id(self, instance_name: str='*-management-server')-> str:
        """ Get management-server ec2 instance id. """

        response =  list(self.resource('ec2').instances.filter(Filters=[{'Name': 'tag:Name', 'Values': [instance_name]}, {'Name': 'instance-state-name', 'Values': ['running']}]))
        if response and response[0].id:
            return response[0].id

        secho(f"Error: '{instance_name}' ec2 instance not found!", fg='red', bold=True)
        raise Abort()

    def connect_to_management_server(self)-> None:
        """ Connect to the management server via SSM session manager. """

        print_env_label(self.profile.profile_name, self.account_id)
        cmd = START_SESSION_CMD.format(profile_name=self.profile.profile_name, instance_id=self.management_server_id)
        run_cmd(command=cmd, shell=True, debug=self.debug)

    def port_forward_to_management_server(self, service: str=None, local_port: int=8443) -> None:
        """ Port-forward to the management server via SSM session manager. """

        print_env_label(self.profile.profile_name, self.account_id)

        # Optionally set user population
        if confirm(f"\n💡 Set the population to {style(self.profile.tenant_name, fg='green')}?"):
            pingone = SSO(env_name=f"GA-CAP-{self.profile.region_code.upper()}")
            sso.update_user_population(population=self.profile.tenant_name)

        port_forward = PortForward(service, local_port, debug=self.debug)
        port_forward.port_forward_to_management_server(self.profile.profile_name, self.management_server_id)

    def port_forward_to_loadbalancer_proxy(self, service: str=None, local_port: int=8080) -> None:
        """ Port_forward to the load balancer for a service via SSM session manager. """

        # Setup port forwarding for pawas or ldap
        if service in ['pawas', 'ldap']:
            try:
                html = run_management_server_command(self.profile.profile_name, self.management_server_id, cmd_or_script="curl -sS localhost")
                pattern = r'ingress-nginx-private.+?443\s=&gt;\s(\d+)' if service == 'pawas' else r'pingdirectory-admin.+?636\s=&gt;\s(\d+)'
                port = search(pattern, html, DOTALL).group(1)
                cmd = PORT_FWD_CMD.format(profile_name=self.profile.profile_name, instance_id=self.management_server_id, local_port=port, remote_port=port)
            except Exception as err:
                secho(f"Error: {err}", fg='red')
                raise Abort() from err
        else:
            cmd = PORT_FWD_CMD.format(profile_name=self.profile.profile_name, instance_id=self.management_server_id, local_port=local_port, remote_port=80)

        print_env_label(self.profile.profile_name, self.account_id)
        run_cmd(command=cmd, shell=True, debug=self.debug)
