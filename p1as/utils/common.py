""" Common util methods """
from signal import signal, SIGTSTP, SIGINT, SIG_IGN
from subprocess import call, run, CalledProcessError, TimeoutExpired, STDOUT, PIPE
from shlex import split
from re import sub, MULTILINE
from getpass import getuser
from pathlib import Path

# Package root directory — resolves config/template paths regardless of CWD
PACKAGE_DIR = Path(__file__).resolve().parent.parent
from secrets import choice
from base64 import b64encode
from string import ascii_letters, digits
from collections.abc import Mapping, Iterator
from socket import gethostbyname, gaierror
from click import Path as ClickPath, ParamType, Abort, clear, secho, echo, style
from ruamel.yaml import YAML
from ruamel.yaml.composer import ComposerError
from ruamel.yaml.comments import CommentedMap
from jinja2 import Environment, FileSystemLoader, meta


# Start Session commands
START_SESSION_CMD = "aws ssm start-session --profile {profile_name} --target {instance_id}"
NON_INTERACTIVE_CMD = START_SESSION_CMD + " --document-name AWS-StartNonInteractiveCommand --parameters '{{\"command\": [\"{command}\"]}}'"
INTERACTIVE_CMD = START_SESSION_CMD + " --document-name AWS-StartInteractiveCommand --parameters '{{\"command\": [\"{command}\"]}}'"
PORT_FWD_CMD = START_SESSION_CMD + " --document-name AWS-StartPortForwardingSession --parameters 'localPortNumber={local_port},portNumber={remote_port}'"
PORT_FWD_TO_REMOTE_HOST = START_SESSION_CMD + " --document-name AWS-StartPortForwardingSessionToRemoteHost --parameters 'host={remote_host},localPortNumber={local_port},portNumber={remote_port}'"

def run_cmd_shell(command: str)-> str:
    """ Runs cmd into local shell """
    # Fix for 'read /dev/stdin: input/output error' when pressing Ctrl+C in management server
    for sig in [SIGTSTP, SIGINT]:
        signal(sig, SIG_IGN)

    return str(call(command, shell=True))

def run_cmd(command: str, shell: bool=False, debug: bool=False, abort_on_error: bool=True, timeout: int=30, cmd_input: str=None, include_code: bool=False)-> str | tuple[str, int]:
    """ Runs cmd either onto management server or in laptop shell """

    secho(message=f"\nRunning cmd: {command}" if debug else None, nl=debug, fg='cyan')
    try:
        if shell:
            return run_cmd_shell(command)

        # Execute command onto the ec2 management server
        result = run(split(command), check=abort_on_error, text=True, stdout=PIPE, stderr=STDOUT, timeout=timeout, input=cmd_input)
        return sub(r'.*botocore-session.*', '', result.stdout).strip() if not include_code else (result.stdout.strip(), result.returncode)

    except (OSError, CalledProcessError, TimeoutExpired) as error:
        secho(error, fg='bright_red')
        raise Abort() from error

def run_management_server_command(profile_name: str, management_server_id: str, cmd_or_script: str | Path, debug: bool=False)-> str | list[str]:
    """ Run command or script into management server """
    cmd = get_script_cmd(cmd_or_script) if isinstance(cmd_or_script, Path) else cmd_or_script

    # Sets Kubeconfig context (i.e fix for the error 'The connection to the server localhost:8080 was refused')
    if isinstance(cmd, Path) or cmd.startswith('kubectl'):
        run_cmd(command=NON_INTERACTIVE_CMD.format(profile_name=profile_name, instance_id=management_server_id, command='/bin/bash /home/ssm-user/.bashrc'), debug=debug)

    return run_cmd(command=NON_INTERACTIVE_CMD.format(profile_name=profile_name, instance_id=management_server_id, command=cmd), debug=debug)

def get_script_cmd(script: Path)-> str:
    """ Setup script cmd to run into management server """
    base64_script = b64encode(script.read_text(encoding='utf-8').encode()).decode()
    command = f'echo {base64_script} > /tmp/base64_script && base64 -d /tmp/base64_script > /tmp/{script.name} && chmod 755 /tmp/{script.name} && /tmp/{script.name} || true'
    return f"bash -c \\\"{command}\\\""

def easy_paginator(client, method: str, result_selector: str, kwargs_dict: dict=None, args_list: list=None)-> Iterator:
    """ Boto3 response paginator """
    kwargs_dict = kwargs_dict or {}
    args_list = args_list or []
    paginator = client.get_paginator(method)

    for page in paginator.paginate(*args_list, **kwargs_dict):
        yield from page.get(result_selector, [])

def get_bucket_name(s3_client, bucket_name: str)-> str:
    """ Find and return S3 bucket name in the environment """
    response = s3_client.list_buckets()
    for bucket in response['Buckets']:
        if bucket_name in bucket['Name']:
            return bucket['Name']

    return None

def get_username(full: bool=True)-> str:
    """ Get login name of the user """
    return getuser() if full else getuser()[:3]

def get_repo_path(customer_dir: str, repo: str='cluster-state-repo')-> Path:
    """ Get customer's cluster-state-repo or  profile-repo directory path """
    repo_dirpath = Path(customer_dir).expanduser()

    # If the customer_dir is not a full path to csr or pr git repo
    if not repo_dirpath.is_absolute():
        repo_dirpath = Path(f'{Path.home()}/pingcloud/customers/{customer_dir}/{repo}')

    if repo_dirpath.is_dir() and repo_dirpath.name in ['cluster-state-repo', 'profile-repo']:
        return repo_dirpath

    secho(f"\nError: The customer Git repository '{repo}' does not exist at: {repo_dirpath}", fg='bright_red')
    raise Abort()

def ensure_repo_fresh(repo_path: Path, branch: str | None = None, prune: bool = True) -> dict:
    """Sync a local git repo with its remote — read-only fetch, never modifies the working tree.

    Run this at the entry of any tool that reads from or writes to a git repo, so that
    decisions are made against the latest remote state rather than stale local refs.

    Args:
        repo_path: path to the local git clone
        branch: if provided, fetch only that branch (faster for large repos);
                if None, fetch all branches
        prune: prune deleted remote branches from local refs (default True)

    Returns:
        Dict with `status` ('ok'/'error'), `repo_path`, `fetched` (what was fetched),
        and `error` on failure. The working tree is never modified — this only updates
        remote-tracking refs.
    """
    if not repo_path.is_dir():
        return {"status": "error", "repo_path": str(repo_path), "error": f"repo path does not exist: {repo_path}"}

    target = branch if branch else "all branches"
    cmd_parts = ["git", "-C", str(repo_path), "fetch"]
    if prune:
        cmd_parts.append("--prune")
    if branch:
        cmd_parts.extend(["origin", branch])
    else:
        cmd_parts.extend(["--all"])
    try:
        run_cmd(command=" ".join(cmd_parts), abort_on_error=False, timeout=60)
        return {"status": "ok", "repo_path": str(repo_path), "fetched": target}
    except Exception as e:
        return {"status": "error", "repo_path": str(repo_path), "error": str(e)}


def checkout_branch(repo_path: Path, environment: str, new_branch: str=None, debug: bool=False)-> None:
    """" Checkout a Git branch """

    echo(f"\nℹ️ Checkout {style(environment, fg='green')} branch in {style(repo_path.name, fg='green')} ...")
    is_vpn_connected()  # Check if user is connected to VPN

    parent_branch = get_config('BranchTypes', key=environment)
    feature_branch = new_branch or parent_branch

    if new_branch and new_branch not in get_config('BranchTypes'):
        echo(f"ℹ️ Create {style(feature_branch, fg='green')} new branch from {style(parent_branch, fg='green')} in {repo_path.name}\n")

    run_cmd(command=f'git -C {repo_path} fetch origin', debug=debug)
    run_cmd(command=f'git -C {repo_path} reset --hard origin/{parent_branch}', debug=debug)
    run_cmd(command=f'git -C {repo_path} checkout -B {feature_branch} --track origin/{parent_branch}', debug=debug)
    run_cmd(command=f'git -C {repo_path} pull', debug=debug)

def create_merge_request(repo_path: Path, environment: str, message: str, debug: bool=False)-> str:
    """" Create a merge request """

    is_vpn_connected()  # Check if user is connected to VPN

    # Stage changes for commit
    run_cmd(command=f'git -C {repo_path} add --all', debug=debug, abort_on_error=False)

    # Check if there are changes to commit, if not, raise an error to avoid creating empty merge request
    changes = run_cmd(command=f'git -C {repo_path} status --porcelain', debug=debug, abort_on_error=False)
    if not changes or not changes.strip():
        secho('\nError: No changes detected to commit or push!', fg='bright_red')
        raise Abort()

    # Commit changes
    run_cmd(command=f'git -C {repo_path} commit --message "{message}"', debug=debug, abort_on_error=False)

    # Create merge request
    branch = get_config('BranchTypes', key=environment)
    result = run_cmd(f'git -C {repo_path} push origin HEAD -o merge_request.create -o merge_request.target={branch} -o merge_request.remove_source_branch -o merge_request.squash', abort_on_error=False)
    return str(result[result.find('https'):result.find('\n', result.find('https'))]).strip() if result else None

def get_remote_branches(repo_path: Path)-> set[str]:
    """ Get remote branches for a customer """

    is_vpn_connected()  # Check if user is connected to VPN

    remote_branches = run_cmd(command=f'git -C {repo_path} branch --remote')
    return {b.split('/')[-1] for b in remote_branches.split('\n')}

def cleanup_output_dir()-> None:
    """ Cleanup output directory """
    for file in Path('output/').glob('*'):
        if file.name != '.gitkeep':
            file.unlink()

def read_yaml(yaml_input: str | Path)-> CommentedMap | list[CommentedMap]:
    """ Load yaml from a str or filepath (Path) """

    y = YAML()
    y.preserve_quotes = True
    y.width = 1000

    try:
        return y.load(yaml_input)
    except ComposerError:
        return [d for d in y.load_all(yaml_input) if d is not None]

def write_yaml(yaml_input: dict | list, filepath: Path)-> None:
    """ Write a yaml file """
    y = YAML()
    y.preserve_quotes = True
    y.width = 1000

    return y.dump(yaml_input, filepath) if isinstance(yaml_input, dict) else y.dump_all(yaml_input, filepath)

def search_yaml(parent: list, child: list)-> dict:
    """ Search child yaml(s) in list of parent yaml(s) """
    if not isinstance(child, list):
        child = list([child])

    for p in parent:
        for c in child:
            if c['kind'] == p['kind'] and c['metadata']['name'] == p['metadata']['name']:
                return c

    return None

def merge_yaml(parent: list, child: list)-> list[dict]:
    """ Merge child yaml(s) into parent yaml """
    if not isinstance(child, list):
        child = list([child])

    for y in child:
        if y and y not in parent:
            parent.append(y)

    return parent

def get_password(length: int=16, encode: bool=False)-> str:
    """ Get a random password """
    punctuation: str = '@#%?^-_'
    alphabet: str = ascii_letters + digits + punctuation

    while True:
        password = ''.join(choice(alphabet) for i in range(length))
        if (
            password[0] not in punctuation and
            any(c.islower() for c in password) and
            any(c.isupper() for c in password) and
            any(c.isdigit() for c in password) and
            any(p in password for p in punctuation)
        ):

            return password if not encode else b64encode(password.encode('ascii'))


def get_config(config: str = None, key: str = None, value: str = None, default_value=None, filepath=PACKAGE_DIR / 'config' / 'config.yaml')-> str | list | dict:
    """ Get config from a yaml file """
    yaml = read_yaml(filepath)

    # If config is None, return the whole yaml
    if config is None:
        return yaml

    # config must be provided to filter key or value entries
    yaml = yaml.get(config)

    # If a specific key is requested e.g vpn from NetworkTypes config, filter the yaml
    if key:
        return yaml.get(key, default_value)

    # If a specific value is requested, find the key for that value
    if value:
        found_key = next(
            (k for k, v in yaml.items() if v == value or (isinstance(v, Mapping) and value in v.values())),
            None
        )
        return found_key if found_key is not None else default_value

    # If no specific config, key or value is requested, return the whole yaml
    return yaml if default_value is None else default_value


def get_props(filepath: Path, props: str | list = None) -> str | dict:
    """ Get properties from a env_vars file """
    # filters out empty and commented lines
    lines = [line for line in filepath.read_text().splitlines() if line and not line.strip().startswith('#')]

    # Create a dictionary of properties from the lines where each key-value pair corresponds to a property name and its value
    properties = {k: v.strip('"') for k, v in (line.split('=', 1) for line in lines)}

    # If props is a string, then returns the value of the property with the given key
    if isinstance(props, str):
        return properties.get(props)

    # If props is a list, then returns a dictionary of properties where the keys are the properties in the list
    if isinstance(props, list):
        return {k: properties[k] for k in props if k in properties}

    return properties

def update_prop(filepath: Path, prop: str, value: str, save_file: bool=True)-> str:
    """ Update a property value """
    data = sub(pattern=f'{prop}=.*', repl=f'{prop}={value}', string=filepath.read_text(encoding='utf-8'), flags=MULTILINE)
    return str(filepath.write_text(data, encoding='utf-8')) if save_file else data


def delete_prop(filepath: Path, prop: str, save_file: bool=True)-> str:
    """ Delete a property """
    data = [l for l in filepath.read_text().split('\n') if not l.startswith(prop)]
    return str(filepath.write_text('\n'.join(data), encoding='utf-8')) if save_file else data


def replace_text(file: Path | str, src: str, dst: str)-> str:
    """ Replace src text with dst text in a file or string """
    if isinstance(file, str):
        return sub(pattern=src, repl=dst, string=file, flags=MULTILINE)

    file.write_text(sub(src, dst, string=file.read_text(encoding='utf-8'), flags=MULTILINE), encoding='utf-8')


def is_vpn_connected()-> None:
    """ Check if user is connected to VPN """
    try:
        gethostbyname('gitlab.corp.pingidentity.com')
    except gaierror:
        secho('\nError: Please connect to the VPN!', fg='bright_red')
        raise Abort()

def get_environment_types(exclude: str=None, add_all: bool=False)-> list[str]:
    """ Get P1AS environment types """

    environments = get_config('EnvironmentTypes')
    if exclude in environments:
        environments.remove(exclude)

    if add_all:
        environments.insert(0, 'all')

    return environments


def get_product_types(exclude: list[str]=None)-> list[str]:
    """ Get P1AS product types """

    products = list(get_config('ProductTypes').keys())
    if exclude:
        for e in exclude:
            if e in products:
                products.remove(e)

    return products


def get_template(template: str | Path, **kwargs)-> str:
    """ Render a template """
    # By default load a template from the package's templates dir
    if isinstance(template, str):
        templates_subdir = get_config('TemplatesDir', key='templates')
        template = PACKAGE_DIR / templates_subdir / template

    return Environment(loader=FileSystemLoader(template.parent), trim_blocks=True, lstrip_blocks=True).get_template(template.name).render(**kwargs)


def get_template_variables(template: Path)-> set:
    """ Get a template variables """
    env = Environment(loader=FileSystemLoader(template.parent), trim_blocks=True, lstrip_blocks=True)
    return meta.find_undeclared_variables(env.parse(env.loader.get_source(env, template.name)))


def format_args(values: tuple[str])-> dict[str, str]:
    """ Convert key value pairs tuple into dict """
    try:
        return dict([v.split('=') for v in values])
    except ValueError as exc:
        secho(f'Error: Invalid patch argument(s) {values}', fg='bright_red')
        raise Abort() from exc

# Deprecated function, use add_entries_in_kust() instead
def update_custom_kust(kust_filepath: Path, filename: str) -> bool:
    """Add a resource into a k8s-configs/base/custom-resources/kustomization.yaml."""
    yaml = read_yaml(kust_filepath)

    # Initialize 'resources' as an empty list if it is None or missing
    if yaml.get('resources') is None:
        yaml['resources'] = [filename]
    elif filename not in yaml['resources']:
        yaml['resources'].append(filename)
    else:
        secho(f"ℹ️ The filename {style(filename, fg='yellow')} already EXISTS in the kustomization file: {kust_filepath}")
        return False

    # Write the updated YAML back to the file
    write_yaml(yaml, kust_filepath)
    secho(f"✅ The filename {style(filename, fg='green')} is added in the kustomization file: {kust_filepath}")
    return True

def add_entries_in_kust(kust_filepath: Path, key: str, values: str|list[str], before_key_comment: str=None, after_key_comment: str=None) -> bool:
    """Add entries (e.g., resources, components, patches) into kustomization.yaml under the specified key section."""

    # If values is str, then convert it into list[str]
    values = [values] if isinstance(values, str) else values

    kust = read_yaml(kust_filepath)

    # Initialize the key list if it's missing or empty
    if not kust.get(key):
        kust[key] = []

    # Identify missing entries
    missing = [v for v in values if v not in kust[key]]

    # If no entries are missing (i.e all values already exist), then return False
    if not missing:
        secho(f"{', '.join(values)} already exist under '{key}:' in the kustomization file: {kust_filepath}.", fg='yellow')
        return False

    # Add the missing entries
    kust[key].extend(missing)

    # Add a comment before or after key section if provided
    if before_key_comment or after_key_comment:
        kust.yaml_set_comment_before_after_key(key, before=before_key_comment, after=after_key_comment)

    # Write the updated YAML back to the file
    write_yaml(kust, kust_filepath)
    echo(f"The following value(s) {'is' if len(missing) == 1 else 'are'} added in {style(f'{key}:', fg='green')} into the kustomization file: {kust_filepath}")
    echo('- ' + '\n- '.join(missing))
    return True


def existing_files(dirpath: Path, files: list[str]) -> list[str]:
    """ Returns a list of files that exist in the given directory """
    return [file for file in files if dirpath.joinpath(file).exists()]


class ClickPathWithTilde(ClickPath):
    """ Extends click.Path to support tilde expansion """
    def convert(self, value, param, ctx):
        value = str(Path(value).expanduser())
        return super().convert(value, param, ctx)


class OptionalChoice(ParamType):
    """  A custom Click parameter type that allows an empty string or a choice from a predefined set. """
    name = 'choice'

    def __init__(self, choices):
        self.choices = choices

    def convert(self, value, param, ctx):
        if value.strip() == "":
            return ""

        if value in self.choices:
            return value

        self.fail(f"Invalid choice: {style(value, fg='yellow')}. Must be one of: {', '.join(self.choices)}", param, ctx)




def print_env_label(env_name: str, aws_account_id: int = None, message: str=None) -> None:
    """ Print environment info in the console. """

    # Set terminal title and clear screen
    run_cmd(command=f"echo '\\033]0;{env_name}\\007';", shell=True)
    clear()

    # Construct parts
    if aws_account_id:
        prefix = "Logged into AWS management server - " if message is None else message
        dynamic = f"{env_name} (Account id: {aws_account_id})"
    else:
        prefix = "Logged into Teleport kube cluster - " if message is None else message
        dynamic = env_name

    # Compute banner width using raw (unstyled) full message
    raw_msg = f"{prefix}{dynamic}"
    full_line = f"{style('|', fg='green')} {prefix}{style(dynamic, fg='yellow')} {style('|', fg='green')}"
    border = f"|{'=' * (len(raw_msg) + 2)}|"

    # Print banner
    secho(border, fg='green')
    echo(full_line)
    secho(border, fg='green')
    echo()
