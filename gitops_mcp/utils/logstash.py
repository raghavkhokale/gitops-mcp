from json import loads
from gitops_mcp.utils.common import run_management_server_command

class Logstash:
    """ Logstash """
    def __init__(self, profile_name: str, management_server_id: str):
        self.pipelines: dict = self._get_health(profile_name, management_server_id)
        self.is_healthy: bool = self.pipelines['status'] == 'green'

    def _get_health(self, profile_name: str, management_server_id: str)-> dict:
        """" Get Logstash pipeline health """
        cmd = 'kubectl exec --namespace elastic-stack-logging --container logstash logstash-elastic-0 -- curl --silent http://localhost:9600/_node/pipelines'
        output = run_management_server_command(profile_name, management_server_id, cmd)
        return loads(output)


class LogstashUnhealthyException(Exception):
    """ Logstash pipeline unhealthy exception"""
