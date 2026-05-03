from click import style
from gitops_mcp.utils.common import run_management_server_command

class Pods:
    """ Pods status """
    def __init__(self, profile_name: str, management_server_id: str):
        self.pods: list[str] = self._get_all_pods(profile_name, management_server_id)
        self.unhealthy_pods: list[str] = self._get_unhealthy_pods()
        self.is_healthy: bool = not bool(self.unhealthy_pods)

    def __str__(self)-> str:
        if self.is_healthy:
            return style("All pods are healthy", fg="green")

        displayed_pods = ', '.join(self.unhealthy_pods[:3])  # Show only the first 3 pods
        more_pods = f", and {len(self.unhealthy_pods) - 3} more" if len(self.unhealthy_pods) > 3 else ""
        return f"{style('Unhealthy pod(s) detected:', fg='yellow')} [{displayed_pods}{more_pods}]"

    def __repr__(self) -> str:
        return self.__str__()

    def _get_all_pods(self, profile_name: str, management_server_id: str)-> dict:
        """" Get all pods """

        # 1st column is pod name, 2nd is status, 3rd is container readiness
        cmd = "kubectl get pods --all-namespaces --no-headers --output custom-columns=':.metadata.name,:.status.phase,:.status.containerStatuses[*].ready'"
        output = run_management_server_command(profile_name, management_server_id, cmd)
        return output.split('\n')

    def _get_unhealthy_pods(self)-> list[str]:
        """ Get unhealthy pods """
        return [
            pod_parts[0] for p in self.pods
            if (pod_parts := p.split())[1] not in ['Running', 'Succeeded'] or   # When pod is not running or succeeded
            (pod_parts[1] == 'Running' and 'false' in pod_parts[2])             # When pod is running but not all containers are ready
        ]
