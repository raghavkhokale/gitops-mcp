from shutil import copy2
from click import echo, secho, style, Abort
from gitops_mcp.utils.environment import Environment
from gitops_mcp.utils.common import get_config, get_props, update_prop, existing_files

def update_image_version(customer_dir: str, environment: str, product: str, new_version: str, ticket: str, dry_run: bool=False)-> None:
    """ Update product image version in base/env_vars """

    env = Environment(customer_dir=customer_dir, environment_type=environment, new_branch=ticket, dry_run=dry_run)
    echo(f"\nUpdating {style(product, fg='green')} image to {style(new_version, fg='green')} for {style(env, fg='green')} environment...\n")

    csr_mr = pr_mr = None
    env_vars_filepath = env.csr_path.joinpath('k8s-configs/base/env_vars')
    prop = f"{product.replace('-', '_').upper()}_IMAGE_TAG"
    current_version = get_props(filepath=env_vars_filepath, props=prop)

    # Raise error when the product image is not found in base/env_vars
    if not current_version:
        secho(f"Error: The {prop} is not found in {env_vars_filepath}", fg='red')
        raise Abort()

    # Update the product image version in base/env_vars
    if current_version != new_version:
        update_prop(filepath=env_vars_filepath, prop=prop, value=new_version)
        echo(f"Updated {product} image to {new_version} in the cluster-state-repo file: {env_vars_filepath}")
        if not dry_run:
            csr_mr = env.create_merge_request(repo_path=env.csr_path, message=f"Update {product} image to {new_version} for {env.environment_type}")
    else:
        secho(f"The {product} image is already updated to {new_version} in the cluster-state-repo file: {env_vars_filepath}!", fg='yellow')

    # Add PF v1.19.2.1 broken arrow patch (SECADV48) hooks in profile-repo
    if product == 'pingfederate' and new_version == 'v1.19.2.1':
        hooks = ["06-copy-product-bits.sh.pre", "06-copy-product-bits.sh"]
        hooks_dirpath = env.pr_path.joinpath('profiles/pingfederate/hooks')

        # Add hooks in profile-repo if not exists
        if not existing_files(hooks_dirpath, hooks):
            for hook in hooks:
                copy2(f"{get_config('TemplatesDir', key='templates')}/{hook}", hooks_dirpath.joinpath(hook))

            echo(f"Added PF broken arrow patch hooks in the profile-repo dir: {hooks_dirpath}")
            if not dry_run:
                pr_mr = env.create_merge_request(repo_path=env.pr_path, message=f"Add PF broken arrow patch hooks for {new_version} in {env.environment_type}")
        else:
            secho(f"PF broken arrow patch hooks are already added in the profile-repo dir: {hooks_dirpath}", fg='yellow')

    # Print merge requests
    if not dry_run and (csr_mr or pr_mr):
        echo(f"\n{style('Merge request:', fg='green')}\n{csr_mr}\n{pr_mr}")
