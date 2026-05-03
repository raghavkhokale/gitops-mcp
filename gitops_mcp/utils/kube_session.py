""" Kube session management for gitops-mcp clusters. """
from iterfzf import iterfzf
from click import confirm, style
try:
    from gitops_mcp.utils.pingone import SSO  # noqa: F401  P1AS-specific; see examples/p1as/utils/pingone.py
except ImportError:
    SSO = None  # type: ignore[assignment]
from gitops_mcp.utils.common import run_cmd, print_env_label, get_config
from gitops_mcp.tenant.port_forward import PortForward
from gitops_mcp.utils.tsh_session import TshSession

class KubeSession:
    """ Manage connection to a gitops-mcp Kubernetes environment via Teleport. """

    def __init__(self, cluster_name: str = None, tsh_session: TshSession = None, debug: bool=False):

        self.debug: bool = debug
        self.tsh_session = tsh_session or TshSession()
        self.cluster: dict = self._select_cluster(cluster_name)

        # Set attributes based on the selected cluster
        self.cluster_name: str = self.cluster.get('kube_cluster_name')
        self.environment: str = self.cluster.get('environment')
        self.tenant_name: str = self.cluster.get('tenant')
        self.aws_region: str = self.cluster.get('region')
        self.region_code: str = get_config('RegionTypes', value=self.aws_region)
        self.stage: str = self.cluster.get('stage')

    def _select_cluster(self, cluster_name: str = None) -> str:
        """Select a cluster from available ones, either directly or via fuzzy finder."""

        # If a cluster name is provided and exists in the platform then return it
        if cluster_name in self.tsh_session.cluster_names:
            return self.tsh_session.get_cluster(cluster_name)

        # Otherwise, prompt the user to select a cluster from available ones
        selected_cluster = iterfzf(self.tsh_session.cluster_names, prompt="🛰️  Select a kubernetes cluster: ")
        return self.tsh_session.get_cluster(selected_cluster)

    def login_cluster(self) -> None:
        """Login to the selected Kubernetes cluster using tsh."""

        print_env_label(self.cluster_name)
        run_cmd(command=f"tsh kube login {self.cluster_name}")

    def port_forward_to_kube_cluster(self, service: str = None, local_port: int = 8443, namespace: str = "ping-cloud") -> None:
        """ Port-forward from laptop → Kube (teleport) cluster → Kubernetes service. """

        print_env_label(self.cluster_name)

        # Optionally set user population
        if confirm(f"\n💡 Set the population to {style(self.tenant_name, fg='green')}?"):
            pingone = SSO(env_name=f"GA-CAP-{self.region_code.upper()}")
            sso.update_user_population(population=self.tenant_name)

        port_forward = PortForward(service=service, local_port=local_port, namespace=namespace)
        port_forward.port_forward_to_kube_cluster(self.cluster_name)
