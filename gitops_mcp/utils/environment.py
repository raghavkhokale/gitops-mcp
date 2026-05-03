""" Environment """
from getpass import getuser
from pathlib import Path
import re
from iterfzf import iterfzf
from click import secho, prompt, Abort
from gitops_mcp.utils.profile import AwsProfile
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.utils.argocd import ArgoCD
from gitops_mcp.utils.search import SearchCluster
from gitops_mcp.utils.logstash import Logstash
from gitops_mcp.utils.eks import EksCluster
from gitops_mcp.utils.pods import Pods
from gitops_mcp.utils.common import get_config, get_props, get_repo_path, create_merge_request, checkout_branch, get_remote_branches, get_environment_types, run_management_server_command, ensure_repo_fresh

class Environment:
    """ P1AS customer environment """
    def __init__(self, customer_dir: str=None, environment_type: str=None, new_branch: str=None, aws_profile: AwsProfile=None, dry_run: bool=False, read_only: bool=False):
        # If customer_dir and environment_type not provided, then aws_profile must be provided
        self.customer_dir: str = customer_dir or aws_profile.customer_name
        self.environment_type: str = environment_type or aws_profile.environment_type

        # Create new branch if new_branch is not provided and dry_run is False
        self.dry_run: bool = dry_run
        self.read_only: bool = read_only
        self.new_branch: str = None if (dry_run or read_only) else (new_branch or f'{self.environment_type}-{getuser()}')

        # CSR path
        self.csr_path: Path = get_repo_path(self.customer_dir, repo=get_config('RepoTypes', key='csr'))

        # In read_only mode, NEVER touch the working tree. The legacy checkout_branch
        # does `git reset --hard origin/<env>` which silently destroys uncommitted work
        # — unsafe for any operation that's just reading state. Read-only callers should
        # use read_at_env_branch() to read files at the env branch ref via `git show`,
        # which doesn't modify the working tree at all.
        #
        # However, ALWAYS sync the local repo with origin before reading or writing —
        # decisions on stale refs are silent footguns. ensure_repo_fresh() does a
        # read-only `git fetch --prune` and never touches the working tree.
        ensure_repo_fresh(self.csr_path)
        if not read_only:
            self.checkout_branch(self.csr_path)

        # Set paths for base and custom resources
        self.k8s_configs_dir: Path = self.csr_path / "k8s-configs"
        self.base_dir: Path = self.k8s_configs_dir / "base"
        self.custom_resources_dir: Path = self.base_dir / 'custom-resources/'

        self.base_env_vars_filepath: Path = self.base_dir / 'env_vars'
        self.custom_patches: Path = self.base_dir / 'custom-patches.yaml'
        self.sealed_secrets: Path = self.base_dir / 'sealed-secrets.yaml'
        self.base_kust: Path = self.base_dir / 'kustomization.yaml'
        self.custom_resources_kust: Path = self.custom_resources_dir / 'kustomization.yaml'
        self.sealing_key: Path = self.k8s_configs_dir / "sealingkey.pem"

        # base env_vars key-values
        self.base_env_vars: dict[str, str] = get_props(self.base_env_vars_filepath)

        # Is multi-cluster, PGO and Karpenter enabled
        self.is_multi_cluster: bool = self.base_env_vars.get('IS_MULTI_CLUSTER', 'false') == 'true'
        self.is_pgo_enabled: bool = self.base_env_vars.get('PF_PROVISIONING_ENABLED', 'false') == 'true'
        self.is_karpenter_enabled: bool = self._is_karpenter_enabled()

        # Customer regions
        self.primary_region: str = self.base_env_vars['PRIMARY_REGION']
        self.primary_region_p1as: str = self.base_env_vars['PRIMARY_TENANT_DOMAIN'].split('.')[1].strip()

        # First element would be primary region for multi-regions customer
        self.aws_regions: list[str] = self._get_aws_regions()
        self.p1as_regions: list[str] = self._get_p1as_regions()
        self.secondary_regions: list[str] = self.aws_regions[1:]
        self.secondary_regions_p1as: list[str] = self.p1as_regions[1:]

        # AWS account ids
        self.aws_account_ids: dict[str, str] = self._get_aws_account_id()
        self.aws_account_id_primary: str = self.aws_account_ids[self.primary_region]

        # AWS config profile
        self.customer_name: str = self.base_env_vars['PRIMARY_TENANT_DOMAIN'].split('.')[0].strip()

        # First element would be primary profile for multi-regions customer
        self.profile_names: list[str] = [f'{self.environment_type}-{self.customer_name}@{p1as_region}' for p1as_region in self.p1as_regions]
        self.profile_name_primary: str = self.profile_names[0]
        self.profile_names_secondary: list[str] = self.profile_names[1:]

        self.chub_profile_names: list[str] = [f'customer-hub-{self.customer_name}@{p1as_region}' for p1as_region in self.p1as_regions]
        self.chub_profile_name_primary: str = self.chub_profile_names[0]
        self.chub_profile_names_secondary: list[str] = self.chub_profile_names[1:]

        # P1AS platform version
        self.platform_version: str = self.base_env_vars['K8S_GIT_BRANCH']
        self.platform_version_short: str = '.'.join(self.platform_version.split('.')[:2])

        # Microservices directories in CSR repo
        self.microservices: dict[str, str] = {
            d.name.removeprefix("p1as-"): d for d in self.csr_path.iterdir()
            if d.is_dir() and d.name not in ["k8s-configs", "values-files", ".git"]
        }

        # Stage
        self.stage: str = self._get_stage()

        # Environment size
        self.size: str = self.base_env_vars['KUSTOMIZE_BASE'].split('/')[-1] if len(self.base_env_vars['KUSTOMIZE_BASE'].split('/')) == 2 else ''

        # profile-repo would be checkout, when it would be accessed
        self._pr_path: Path = None

        # AWS profile
        self._aws_profile: AwsProfile = aws_profile

        # Saml2AWS login session
        self._session: AwsSession = None

        # Search cluster
        self._search: SearchCluster = None

        # Logtash
        self._logstash: Logstash = None

        # ArgoCD
        self._argocd: ArgoCD = None

        # EKS
        self._eks: EksCluster = None

        # Pods
        self._pods: Pods = None


    def __str__(self)-> str:
        """ Return environment as 'Customer [environment] / US1, US2' """
        return f"{self.customer_name.capitalize()} [{self.environment_type}] / {', '.join([r.upper() for r in self.p1as_regions])}"

    def __repr__(self) -> str:
        return self.__str__()

    @property
    def pr_path(self)-> Path:
        """ Customer's profile repo Path """
        if self._pr_path is None:
            self._pr_path = get_repo_path(self.customer_dir, repo=get_config('RepoTypes', key='pr'))
            self.checkout_branch(self._pr_path)

        return self._pr_path

    @property
    def aws_profile(self)-> AwsProfile:
        """ AWS profile (If None then create a new one with primay region) """
        if self._aws_profile is None:
            self._aws_profile = AwsProfile(self.profile_name_primary)

        return self._aws_profile

    @property
    def session(self)-> AwsSession:
        """ Saml2aws login session """
        if self._session is None:
            self._session = AwsSession(profile=self.aws_profile)

        return self._session

    @property
    def search(self)-> SearchCluster:
        """ Search cluster """
        if self._search is None:
            self._search = SearchCluster(self.aws_profile.profile_name, self.session.management_server_id, self.platform_version)

        return self._search

    @property
    def logstash(self)-> Logstash:
        """ Logstash """
        if self._logstash is None:
            self._logstash = Logstash(self.aws_profile.profile_name, self.session.management_server_id)

        return self._logstash

    @property
    def eks(self)-> EksCluster:
        """ EKS cluster """
        if self._eks is None:
            self._eks = EksCluster(eks_client=self.session.client('eks'), environment_type=self.environment_type)

        return self._eks

    @property
    def argocd(self)-> ArgoCD:
        """ ArgoCD """
        if self._argocd is None:
            self._argocd = ArgoCD(self.aws_profile.profile_name)

        return self._argocd

    @property
    def pods(self)-> Pods:
        """ pods """
        if self._pods is None:
            self._pods = Pods(self.aws_profile.profile_name, self.session.management_server_id)

        return self._pods

    @classmethod
    def get_environment(cls, customer_dir: str=None, environment_type: str=None, jira_ticket: str=None, dry_run: bool=False)-> 'Environment':
        """ Get environment """
        customer_dir = Environment.get_customer_dir(customer_dir)
        environment_type = environment_type or Environment.get_environment_type()
        if not dry_run:
            new_branch = jira_ticket or prompt("\nJira ticket (Git new branch)", default=f'{environment_type}-{getuser()}', show_default=True).strip()
        else:
            new_branch = None
        return cls(customer_dir=customer_dir, environment_type=environment_type, new_branch=new_branch, dry_run=dry_run)

    @staticmethod
    def get_valid_environments(customer_dir: Path, environment_types: set[str]=None)-> set[str]:
        """ Get valid environments """
        environments = environment_types or get_environment_types()
        environments = set(map(lambda e: e.replace('prod', 'master'), environments))

        repo_path = get_repo_path(customer_dir, repo=get_config('RepoTypes', key='csr'))
        remote_branches = get_remote_branches(repo_path)
        environments = environments.intersection(remote_branches)

        return set(map(lambda e: e.replace('master', 'prod'), environments))

    @staticmethod
    def get_customer_dir(customer_dir: str=None, base_customer_dir: str="~/pingcloud/customers/")-> Path:
        """ Get customer directory """
        if base_customer_dir and not Path(base_customer_dir).expanduser().exists():
            secho(f"Error: Customer directory '{base_customer_dir}' not found!", fg='bright_red')
            raise Abort()

        # If customer_dir is provided and it exists, then return it, otherwise select from ~/pingcloud/customers/
        customer_dirs = [d.name for d in Path(base_customer_dir).expanduser().iterdir() if d.is_dir()]
        if customer_dir and customer_dir in customer_dirs:
            return customer_dir

        return iterfzf(customer_dirs, prompt="Select the customer directory: ")

    @staticmethod
    def get_environment_type(exclude: str=None)-> Path:
        """ Get environment type """
        return iterfzf(get_environment_types(exclude=exclude), prompt='Select the customer environment: ')

    def _get_stage(self)-> str:
        """" Get customer stage """
        domain = get_props(filepath=self.base_env_vars_filepath, props="PRIMARY_TENANT_DOMAIN")
        return domain.split('.')[-2].split('-')[-1] if '-' in domain.split('.')[-2] else 'ga'

    def _get_aws_account_id(self)-> str:
        """ Get AWS account id(s) """
        aws_account_ids = {}
        for region in self.aws_regions:
            prop = get_props(filepath=self.k8s_configs_dir / f"{region}/env_vars", props="IRSA_PING_ANNOTATION_KEY_VALUE")
            aws_account_ids[region] = prop.split(':')[-2] if prop and prop != '""' else None

        return aws_account_ids

    def _get_p1as_regions(self)-> list[str]:
        """ Get p1as regions [primary, secondary(s)] """
        p1as_regions = [self.primary_region_p1as]
        if self.is_multi_cluster:
            p1as_regions.extend([r.split('.')[1] for r in self.base_env_vars['SECONDARY_TENANT_DOMAINS'].split(',')])

        return p1as_regions

    def _get_aws_regions(self)-> list[str]:
        """ Get aws regions [primary, secondary(s)] """
        aws_regions = [self.primary_region]
        if self.is_multi_cluster:
            aws_regions.extend([d.name for d in self.k8s_configs_dir.iterdir() if d.is_dir() and d.name not in ('base', self.primary_region)])
        return aws_regions

    def _is_karpenter_enabled(self) -> bool:
        """ Check if Karpenter is enabled in the environment """

        kust = self.base_dir / "cluster-tools/karpenter/kustomization.yaml"
        if not kust.is_file():
            return False

        # Check if 'disable-karpenter.yaml' line is commented out (which means Karpenter is enabled, e.g. '# - disable-karpenter.yaml' )
        pattern = re.compile(r'^\s*#\s*-+\s*disable-karpenter\.yaml', re.IGNORECASE)
        for line in kust.read_text(encoding='utf-8').splitlines():
            if pattern.match(line):
                return True

        return False

    def get_custom_resources_dir(self, microservice: str=None)-> Path:
        """ Get custom-resources dir path for a microservice """

        # If microservice exists in the CSR repo, then return its custom-resources dir path, otherwise return base/custom-resources dir path
        return self.microservices.get(microservice, self.k8s_configs_dir) / "base/custom-resources"

    def checkout_branch(self, repo_path: Path)-> None:
        """" Checkout a environment Git branch """
        checkout_branch(repo_path, self.environment_type, self.new_branch)

    @property
    def env_branch(self) -> str:
        """The git branch name corresponding to this environment (per BranchTypes config).

        E.g. dev → 'dev', prod → 'master'. This is the *parent* branch from which working
        branches are forked, and the target of merge requests.
        """
        return get_config('BranchTypes', key=self.environment_type)

    def read_at_env_branch(self, relative_path: str | Path, repo_path: Path | None = None) -> str:
        """Read a file from the env branch (origin/<env-branch>) without modifying the working tree.

        Uses `git fetch origin <env-branch>` (read-only) followed by `git show
        origin/<env-branch>:<relative_path>`. The working tree is NOT touched — no
        checkout, no reset, no pull. Safe for read-only operations regardless of what
        the user has currently checked out, including when the working tree has
        uncommitted changes.

        Args:
            relative_path: path inside the repo (e.g. "k8s-configs/base/custom-patches.yaml")
            repo_path: which repo to read from (defaults to the CSR)

        Returns:
            File content as a string. Raises if the file doesn't exist at that ref.
        """
        from gitops_mcp.utils.common import run_cmd

        repo = repo_path or self.csr_path
        rel = str(relative_path)
        # Strip leading '/' or absolute prefix matching repo path
        if rel.startswith(str(repo)):
            rel = str(Path(rel).relative_to(repo))
        rel = rel.lstrip("/")

        # Fetch the latest from origin for this env branch (read-only — no working tree change)
        run_cmd(command=f'git -C {repo} fetch origin {self.env_branch}', abort_on_error=False)
        # Read the file at the env branch ref via git show
        return run_cmd(command=f'git -C {repo} show origin/{self.env_branch}:{rel}')

    def create_merge_request(self, repo_path: Path, message: str)-> str:
        """" Create a merge request """

        # Create merge request if new branch is provided and not dry run
        if self.new_branch and self.new_branch not in get_config('BranchTypes') and not self.dry_run:
            return create_merge_request(repo_path, self.environment_type, message)

        return None

    def run_management_server_command(self, cmd_or_script: str | Path, debug: bool=False)-> str | list[str]:
        """ Run command on management server """
        return run_management_server_command(self.aws_profile.profile_name, self.session.management_server_id, cmd_or_script, debug=debug)
