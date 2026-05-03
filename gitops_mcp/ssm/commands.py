""" SSM module """
import click
from iterfzf import iterfzf
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.ssm.ssm_param import SsmParameter
from gitops_mcp.utils.common import get_config, print_env_label

@click.group()
def ssm():
    """ Get SSM parameter(s) by name or path """

@ssm.command()
@click.option('-n', '--name', help="Parameter name [optional]")
@click.option('-p', '--profile', help='AWS config profile name')
def get_parameter_by_name(name, profile):
    """ Get ssm parameter by name """

    session = AwsSession(profile_name=profile)
    ssm_obj = SsmParameter(ssm_client=session.client('ssm'))
    print_env_label(session.profile.profile_name, session.account_id, message="")

    def fetch_and_print(param_name: str):
        value = ssm_obj.get_parameter_by_name(param_name)
        ssm_obj.print_param(name=param_name, value=value)

    # If param name is provided, then fetch its value and exit
    if name:
        fetch_and_print(name)
        raise click.Abort()

    # Otherwise, fetch all param names, choose and fetch its value, exit when user aborts
    while True:
        params = ssm_obj.get_all_parameter_names()
        name = iterfzf(params, prompt="Select SSM parameter [Press 'esc' key to exit]: ")
        fetch_and_print(name)

@ssm.command()
@click.option('-n', '--path', required=True, help="Parameter path")
@click.option('-p', '--profile', help='AWS config profile name')
def get_parameter_by_path(path, profile):
    """ Get ssm parameter(s) by path """

    session = AwsSession(profile_name=profile)
    ssm_obj = SsmParameter(ssm_client=session.client('ssm'))
    print_env_label(session.profile.profile_name, session.account_id, message="")

    response = ssm_obj.get_ssm_parameters_by_path(path)
    for name, value in response:
        ssm_obj.print_param(name, value)

@ssm.command()
@click.option('-e', '--environment', multiple=True, type=click.Choice(get_config('EnvironmentTypes')), default=get_config('EnvironmentTypes'), show_default='all environments')
@click.option('-p', '--profile', help='AWS config profile name')
def get_eks_parameters(environment, profile):
    """ Get EKS SSM parameters """

    session = AwsSession(profile_name=profile)

    # argo-application.yaml and kustomization.yaml params are defined in customer-hub only
    if session.profile.environment_type != "customer-hub":
        click.secho("Wrong environment! You need to login into 'customer-hub' environment.", fg='bright_red')
        raise click.Abort()

    ssm_obj = SsmParameter(ssm_client=session.client('ssm'))
    print_env_label(session.profile.profile_name, session.account_id, message="")
    for env in environment:
        response = ssm_obj.get_ssm_parameters_by_path(path=f'/pcpt/customer-hub/config/fluxcd/{env}')
        for name, value in response:
            if name.split('/')[-1] in ['argo-application.yaml', 'kustomization.yaml']:
                ssm_obj.print_param(name, value)
