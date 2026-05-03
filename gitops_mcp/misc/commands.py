""" Misc module """
from pathlib import Path
import click
from iterfzf import iterfzf
from gitops_mcp.misc.utils import update_image_version
from gitops_mcp.misc.transfer import FileTransfer
from gitops_mcp.misc.logging import ProductLogging
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.utils.k8s_cmds import K8sCmds
from gitops_mcp.utils.aws_cmds import AwsCliCmds
from gitops_mcp.utils.common import run_cmd, get_password, get_config, get_environment_types, get_product_types, print_env_label, NON_INTERACTIVE_CMD, ClickPathWithTilde


@click.group()
def misc():
    """ Misc commands (run-cmd, customer-version, env-info, logging) """

@misc.command()
@click.option('-p', '--profile', help='AWS config profile name')
@click.option('--debug', help='Print debug messages', is_flag=True)
def run_cmds(profile, debug):
    """ Run pre-defined commands from aws_cmds.py and k8s_cmds.py """

    session = AwsSession(profile_name=profile)
    cmd_name = iterfzf(sorted(AwsCliCmds.get_cmd_names() + K8sCmds.get_cmd_names(), reverse=True))

    # Print environment info label
    print_env_label(session.profile.profile_name, session.account_id)

    if cmd_name in AwsCliCmds.get_cmd_names():
        cmd = AwsCliCmds.get_cmd(cmd_name).format(profile_name=session.profile.profile_name)
        run_cmd(cmd, shell=True, debug=debug)
    else:
        # Sets Kubeconfig context (i.e fix for the error 'The connection to the server localhost:8080 was refused')
        instance_id = session.get_instance_id()
        formated_cmd = NON_INTERACTIVE_CMD.format(profile_name=session.profile.profile_name, instance_id=instance_id, command='/bin/bash /home/ssm-user/.bashrc')
        run_cmd(command=formated_cmd, debug=debug)

        commands = K8sCmds.get_cmd(cmd_name)
        for cmd in commands:
            click.secho('*' * len(cmd) + f'\n{cmd}\n' + '*' * len(cmd), fg='yellow')
            formated_cmd = NON_INTERACTIVE_CMD.format(profile_name=session.profile.profile_name, instance_id=instance_id, command=cmd)
            result = run_cmd(command=formated_cmd, debug=debug)
            click.secho(result + '\n', fg='cyan')


@misc.command()
@click.option('--enable/--disable', required=True, help='Enable or disable logging')
@click.option('-c', '--customer-dir', required=True, help='Customer CSR directory name')
@click.option('-e', '--environment', required=True, help='Customer environment', type=click.Choice(get_environment_types()))
@click.option('-s', '--product', required=True, type=click.Choice(['pingaccess', 'pingfederate']))
@click.option('-t', '--ticket', help='Jira ticket number')
def logging(enable, customer_dir, environment, product, ticket):
    """ Enable or Disable pingfederate and pingaccess logging """
    ProductLogging(enable, customer_dir, environment, product, ticket).update_logging()


@misc.command()
@click.option('-c', '--customer-dir', required=True, help='Customer CSR directory name')
@click.option('-e', '--environment', required=True, help='Customer environment', type=click.Choice(get_environment_types()))
@click.option('-p', '--product', required=True, help='Product type', type=click.Choice(get_product_types(exclude=['pingaccess-admin', 'pingfederate-admin'])))
@click.option('-i', '--image', required=True, help='Product image version')
@click.option('-t', '--ticket', help='Jira ticket number')
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Dry run (don't create merge requests)")
def img_version(customer_dir, environment, product, image, ticket, dry_run):
    """ Update product images version into base/env_vars """
    update_image_version(customer_dir, environment, product, image, ticket, dry_run)


@misc.command()
@click.option('-f', '--file', help='File to upload', required=True, type=ClickPathWithTilde(exists=True, dir_okay=False, path_type=Path))
@click.option('-s', '--pod', help='Upload file into a pod', type=click.Choice(get_config('ProductTypes').keys()))
@click.option('-t', '--timeout', help='File upload timeout (seconds)', type=int, default=30, show_default=True)
@click.option('-p', '--profile', help='AWS config profile name')
@click.option('--debug', help='Print debug messages', is_flag=True)
def upload_file(file, pod, timeout, profile, debug):
    """ Upload a file into management server """
    FileTransfer(profile_name=profile, debug=debug).upload(file, pod, timeout)


@misc.command()
@click.option('-l', '--length', default=16, show_default=True, help='Password length')
@click.option('-e', '--encode', default=False, show_default=True, is_flag=True, help="Encode (base64) password")
def generate_password(length, encode):
    """ Generate a random password """
    click.secho(get_password(length, encode))
