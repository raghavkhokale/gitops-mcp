from json import loads, JSONDecodeError
from click import style
from gitops_mcp.utils.common import run_management_server_command

class SearchCluster:
    """ Search cluster """
    def __init__(self, profile_name: str, management_server_id: str, platform_version: str):
        self.cluster_name: str = 'Elasticsearch' if '1.18' in platform_version else 'OpenSearch'
        self.status: str = self._get_cluster_health(profile_name, management_server_id)
        self.is_healthy: bool = self.status == 'green'

    def __str__(self)-> str:
        return style(f"{self.status}", fg="red" if self.status == "NA" else self.status)

    def __repr__(self) -> str:
        return self.__str__()

    def _get_cluster_health(self, profile_name: str, management_server_id: str)-> dict:
        """" Get OpenSearch health """
        if self.cluster_name == 'OpenSearch':
            cmd = "kubectl get --namespace elastic-stack-logging OpenSearchCluster --ignore-not-found --output jsonpath='{.items[].status.health}'"
        else:
            cmd = "kubectl exec --namespace elastic-stack-logging sts/es-cluster-hot -- curl --silent http://localhost:9200/_cluster/health"

        output = run_management_server_command(profile_name, management_server_id, cmd)

        # If output is not empty and the cluster is OpenSearch, return the output directly
        if output and self.cluster_name == 'OpenSearch':
            return output

        # If output is empty or the cluster is Elasticsearch, parse the output
        try:
            return loads(output).get("status", "NA")
        except JSONDecodeError:
            return "NA"


class SearchClusterUnhealthyException(Exception):
    """ Search cluster unhealthy exception"""
