""" Enable PF Provisioning / PGO. """

from click import echo, secho, style, Abort
from gitops_mcp.utils.environment import Environment
from gitops_mcp.utils.common import run_cmd, get_bucket_name, update_prop, replace_text

class Provisioning:
    """ Enable PF Provisioning / PGO """
    def __init__(self, environment: Environment):
        self.environment: Environment = environment

    def _set_pgobucket_name(self)-> str:
        """ Get PGO backup bucket name """

        # Check if PGO bucket name is already set in env_vars
        pgobucket_name = self.environment.base_env_vars.get('PGO_BACKUP_BUCKET_NAME')
        if pgobucket_name and "-pgobucket-" in pgobucket_name:
            return

        # If PGO bucket name is not defined in env_vars, then get it from S3
        secho('The PGO backup bucket name is not set in base/env_vars. Fetching the bucket name from S3 and set it ...', fg='yellow')
        pgo_bucket = get_bucket_name(s3_client=self.environment.session.client('s3'), bucket_name='pgobucket')
        update_prop(filepath=self.environment.base_env_vars_filepath, prop='PGO_BACKUP_BUCKET_NAME', value=pgo_bucket)

    def enable(self)-> None:
        """ Enable PF Provisioning (PGO) """

        if self.environment.is_pgo_enabled:
            secho(f"PF Provisioning (PGO) is already enabled for {style(self.environment, bold=True)}!", fg='yellow')
            raise Abort()

        # PGO is only supported on AMD64 architecture
        if self.environment.eks.arch == "amd64":
            echo(f"✅ The kubernetes nodes in {style(self.environment, fg='green')} are using PGO supported architecture {style(self.environment.eks.arch.upper(), fg='green')}")
        else:
            secho(f"Error: PF Provisioning (PGO) is not supported on {self.environment.eks.arch.upper()!r} architecture!", fg='red')
            echo(f"Please raise a Jira ticket for SRE to switch the nodes to {style('AMD64 (x86_64)', fg='green')}.")
            raise Abort()

        echo(f"\nEnabling PF Provisioning (PGO) for {style(self.environment, fg='green')}...\n")

        # Update PF_PROVISIONING_ENABLED and SLACK_CHANNEL in k8s-configs/base/env_vars
        update_prop(filepath=self.environment.base_env_vars_filepath, prop='PF_PROVISIONING_ENABLED', value='true')

        # Set PGO_BACKUP_BUCKET_NAME in k8s-configs/base/env_vars if it's not already there
        self._set_pgobucket_name()

        # Uncomment k8s-configs/base/cluster-tools/pgo/kustomization.yaml
        run_cmd(command=f"sed -i '' -E 's/^#( )?//g' {self.environment.csr_path}/k8s-configs/base/cluster-tools/pgo/kustomization.yaml")

        # Uncomment k8s-configs/base/ping-cloud/pingfederate/provisioning/kustomization.yaml
        run_cmd(command=f"sed -i '' -E 's/^#( )?//g' {self.environment.csr_path}/k8s-configs/base/ping-cloud/pingfederate/provisioning/kustomization.yaml")

        # Uncomment k8s-configs/base/cluster-tools/monitoring/pgo/kustomization.yaml
        run_cmd(command=f"sed -i '' -E 's/^#( )?//g' {self.environment.csr_path}/k8s-configs/base/cluster-tools/monitoring/pgo/kustomization.yaml")

        # Update LAST_UPDATE_REASON
        update_prop(self.environment.csr_path.joinpath(f'k8s-configs/{self.environment.primary_region}/pingfederate/admin/env_vars'), prop='LAST_UPDATE_REASON', value='"Enable PF Provisioning - PGO"')
        update_prop(self.environment.csr_path.joinpath(f'k8s-configs/{self.environment.primary_region}/pingfederate/engine/env_vars'), prop='LAST_UPDATE_REASON', value='"Enable PF Provisioning - PGO"')

        # Remove PGO from secondary regions
        for region in self.environment.secondary_regions:
            replace_text(self.environment.csr_path.joinpath(f'k8s-configs/{region}/kustomization.yaml'),
                src='#- ../base/ping-cloud/pingfederate/provisioning/remove-from-secondary-patch.yaml',
                dst='- ../base/ping-cloud/pingfederate/provisioning/remove-from-secondary-patch.yaml'
            )

        if self.environment.is_karpenter_enabled:
            echo(
                f"{style('Warn: Karpenter is enabled for this environment', fg='yellow')}. Pls apply the karpenter patches from the following url:\n" +
                "https://pingidentity.atlassian.net/wiki/spaces/PDA/pages/251527376/Patch+the+PGO+manifest+to+deploy+on+nodes+provisioned+by+Karpenter.\n"
            )

            raise Abort()
