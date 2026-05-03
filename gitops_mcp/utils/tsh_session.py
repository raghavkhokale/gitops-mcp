from json import loads, JSONDecodeError
from click import secho, Abort
from gitops_mcp.utils.common import run_cmd

class TshSession:
    """Handles TSH login and kube cluster metadata."""

    def __init__(self, debug: bool = False):

        self.debug: bool = debug
        self.ensure_session()
        self.kube_clusters: list[dict] = self.load_clusters()
        self.cluster_names: list[str] = sorted([cluster['kube_cluster_name'] for cluster in self.kube_clusters])

    def ensure_session(self):
        """Ensure a valid TSH session exists, re-authenticating if necessary."""

        if not self._is_session_valid():
            secho("🔐 TSH session expired or missing. Re-authenticating...", fg='yellow')
            self.login()

    def _is_session_valid(self) -> bool:
        """Check if the current TSH session is valid."""

        output, code = run_cmd("tsh status", include_code=True, abort_on_error=False, debug=self.debug)
        return code == 0 and "logged in as" in output.lower() and "error" not in output

    def login(self):
        """ Login to the TSH proxy using PingOne authentication. """
        run_cmd("tsh login --proxy=teleport.auth.forgeblocks.com:443 teleport.auth.forgeblocks.com --auth=PingOne", debug=self.debug)

    def logout(self):
        """ Logout from the TSH proxy. """
        run_cmd("tsh logout", debug=self.debug)

    def load_clusters(self) -> list[dict]:
        """Load all available Kubernetes clusters via TSH."""
        try:
            output = run_cmd("tsh kube ls --format json", debug=self.debug)
            kube_list = loads(output)

            # Flatten the labels into the main dictionary
            return [{
                **{k: v for k, v in item.items() if k != 'labels'},
                **item.get('labels', {})
            } for item in kube_list]

        except JSONDecodeError as err:
            secho("❌ Failed to parse TSH clusters JSON output.", fg='red')
            raise Abort() from err

    def get_clusters(self, dns_name: str = None, aws_regions: list[str] = None, environments: list[str] = None) -> set[str]:
        """ Return filtered list of cluster names based on optional filters."""

        # clusters = self.load_clusters()
        def match(cluster: str) -> bool:
            env_match =  any(f"-{env}-" in cluster for env in environments) if environments else True
            region_match = any(cluster.endswith(r) for r in aws_regions) if aws_regions else True
            dns_match = cluster.startswith(dns_name) if dns_name else True
            return dns_match and region_match and env_match

        return set(sorted(name for name in self.kube_clusters if match(name)))

    def get_cluster(self, cluster_name: str) -> dict:
        """Return the cluster metadata for a given cluster name."""

        for cluster in self.kube_clusters:
            if cluster.get('kube_cluster_name') == cluster_name:
                return cluster

        secho(f"❌ Cluster '{cluster_name}' not found.", fg='red')
        raise Abort()
