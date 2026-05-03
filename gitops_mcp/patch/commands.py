""" Patch module """
from pathlib import Path
import click
from gitops_mcp.utils.environment import Environment
from gitops_mcp.patch.patches import Patch
from gitops_mcp.utils.common import get_config, get_environment_types

@click.group()
def patch():
    """ Apply patche(s) into P1AS environment """

@patch.command()
@click.option('-c', '--customer-dir', help='Customer CSR directory name')
@click.option('-e', '--environment', type=click.Choice(get_config('EnvironmentTypes')))
@click.option('-f', '--file', help='Custom patch YAML file', show_default="Select from p1as/patches/", type=click.Path(dir_okay=False, path_type=Path))
@click.option('-t', '--ticket', help='Jira ticket number')
@click.option('-m', '--message', help='Git commit message')
@click.option('-a', '--args', help='patch template argument(s) as key=value', multiple=True)
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Dry run (don't create merge requests)")
def custom(customer_dir, environment, file, ticket, message, args, dry_run):
    """ Add a patch into custom-patches.yaml """

    env = Environment.get_environment(customer_dir=customer_dir, environment_type=environment, jira_ticket=ticket, dry_run=dry_run)
    patch_obj = Patch(env, patch_filepath=file)
    patch_obj.add_custom_patch(patch_args=args)

    # Create merge request if not dry run
    if not dry_run:
        patch_obj.create_merge_request(message=message)

@patch.command()
@click.option('-c', '--customer-dir', help='Customer CSR directory name')
@click.option('-e', '--environment', type=click.Choice(get_environment_types()))
@click.option('-f', '--file', help='patch YAML file', show_default="Select from p1as/patches/", type=click.Path(dir_okay=False, path_type=Path))
@click.option('-t', '--ticket', help='Jira ticket number')
@click.option('-m', '--message', help='Git commit message')
@click.option('-s', '--skip-check', help='Skip check', multiple=True, type=click.Choice(['all'] + Patch.ALL_CHECKS))
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Dry run (don't create merge requests)")
def kust(customer_dir, environment, file, ticket, message, skip_check, dry_run):
    """ Add a patch into base kustomization.yaml """

    env = Environment.get_environment(customer_dir=customer_dir, environment_type=environment, jira_ticket=ticket, dry_run=dry_run)
    patch_obj = Patch(env, patch_filepath=file)
    patch_obj.add_kust_patch(skip_check, git_message=message, dry_run=dry_run)
