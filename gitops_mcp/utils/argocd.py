from click import style
from gitops_mcp.utils.common import run_management_server_command
from gitops_mcp.utils.aws_session import AwsSession

class ArgoCD:
    """ ArgoCD status """
    def __init__(self, profile_name: str):
        # Login to chub profile
        self.environment_type: str = 'customer-hub' if 'customer-hub' in profile_name else profile_name.split('-')[0]
        self.chub_profile: str = profile_name if 'customer-hub' in profile_name else profile_name.replace(self.environment_type, 'customer-hub')
        self.session: AwsSession = AwsSession(profile_name=self.chub_profile)

        # Set properties
        self.sync, self.health = self._get_argocd_status(self.chub_profile, self.environment_type)
        self.is_healthy: bool = self.health == 'Healthy' and self.sync == 'Synced'

    def __str__(self)-> str:
        return style(f"{self.health} ({self.sync})", fg="green" if self.is_healthy else "yellow")

    def __repr__(self) -> str:
        return self.__str__()

    def _get_argocd_status(self, chub_profile: str, environment_type: str)-> list[str, str]:
        """" Get ArgoCD health and sync status """
        argocd_app = f'{self.session.profile.customer_name}-{self.session.profile.aws_region}-{environment_type}'

        cmd = f"kubectl get app {argocd_app} -n argocd -o jsonpath='{{range}}{{@.status.sync.status}},{{@.status.health.status}}{{end}}'"
        output = run_management_server_command(chub_profile, self.session.management_server_id, cmd)
        return output.split(',')


class ArgoCDUnhealthyException(Exception):
    """ ArgoCD unhealthy exception"""
