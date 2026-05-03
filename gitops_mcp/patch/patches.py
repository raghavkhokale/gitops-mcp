""" Patch """

from pathlib import Path
from re import sub
from shutil import copy2
from click import secho, echo, style, confirm, Abort
from gitops_mcp.utils.environment import Environment
from gitops_mcp.utils.common import get_config, add_entries_in_kust, update_prop, PACKAGE_DIR
from gitops_mcp.patch.utils import get_patch_file, get_patch_key_values, is_compatible

class Patch:
    """ Patch class to add patch in custom-patches.yaml and kustomization.yaml """

    ALL_CHECKS = ["platform_version", "argocd", "pods", "opensearch"]

    """ Patch """
    def __init__(self, environment: Environment, patch_filepath: Path)-> None:
        self.env: Environment = environment
        self.patch_filepath: Path = patch_filepath

    def get_checks(self, skip_checks: tuple[str]) -> list[str]:
        """ Get checks to run for the patch """

        if not skip_checks:
            return Patch.ALL_CHECKS

        if 'all' in skip_checks:
            return []

        return [check for check in Patch.ALL_CHECKS if check not in skip_checks]

    def run_checks(self, checks: list[str])-> bool:
        """ Run patch pre-checks """

        secho(f"\nRunning pre-checks [{', '.join(checks)}] for {self.env} ...", fg='cyan')

        if "platform_version" in checks and is_compatible(self.patch_filepath, self.env.platform_version):
            echo(f"\n✅ Platform version {self.env.platform_version!r} is compatible with the patch {self.patch_filepath.name!r}")
        else:
            confirm(f"\n⚠️ Is platform version {self.env.platform_version!r} compatible with the patch {self.patch_filepath.name!r}?", abort=True)

        if "argocd" in checks and self.env.argocd.is_healthy:
            echo(f"\n✅ Argocd status is {self.env.argocd!r}")
        else:
            confirm(f"\n⚠️ Argocd status is {self.env.argocd!r}, continue?", abort=True)

        if "opensearch" in checks and self.env.search.is_healthy:
            echo(f"\n✅ Opensearch status is {self.env.search!r}")
        else:
            confirm(f"\n⚠️ Opensearch status is {self.env.search!r}, continue?", abort=True)

        if "pods" in checks and self.env.pods.is_healthy:
            echo(f"\n✅ {self.env.pods}")
        else:
            confirm(f"\n⚠️ {self.env.pods}, continue?", abort=True)

    def add_custom_patch(self, patch_args: tuple[str]=None)-> Path:
        """DEPRECATED — bundled template path has been removed.

        The legacy template-rendering codepath (Jinja2 variable substitution via
        get_template / get_template_variables) is no longer supported. Bundled patch
        templates under gitops_mcp/patches/ have been deleted as part of the Phase 2
        refactor (see docs/historical-patch-recipes/ for preserved reference docs).

        To apply a custom patch, use the /gitops:patch workflow which constructs patches
        from actual CSR state (config_read → construct → Edit). Do NOT pass a template
        filename to patch_custom; instead write the final YAML directly via the Edit
        tool inside a working branch from Workflow B Phase B2.

        See CLAUDE.md Workflow B + Source-of-Truth matrix for the correct approach.
        """
        raise NotImplementedError(
            "The bundled-template codepath has been removed. "
            "Use the /gitops:patch workflow: read CSR state with config_read, construct "
            "the patch YAML from actual state + user intent, then write it directly "
            "via the Edit tool. See CLAUDE.md Workflow B and the Source-of-Truth "
            "matrix. Reference: docs/historical-patch-recipes/ for historical snippets."
        )

    def add_kust_patch(self, skip_checks: tuple[str]=None, git_message: str=None, dry_run: bool=False)-> None:
        """ Add a patch into base kustomization.yaml """

        # Get patch filepath
        self.patch_filepath = get_patch_file(self.patch_filepath, patch_type='kust', platform_version=self.env.platform_version)

        # Extract key and values from patch YAML file
        key, values = get_patch_key_values(self.patch_filepath)

        # Run patch pre-checks
        if checks := self.get_checks(skip_checks):
            self.run_checks(checks)

        echo(f"\nApplying the patch {style(self.patch_filepath.name, fg='green')} into the environment {style(self.env, fg='green')} ...\n")

        # Default kustomization.yaml filepath is k8s-configs/base/kustomization.yaml
        kust_filepath = self.env.base_kust

        # For observability-opensearch-kust-patch patch, use k8s-configs/<primary_region>/kustomization.yaml
        if self.patch_filepath.name.startswith("observability-opensearch-kust-patch"):
            kust_filepath = self.env.csr_path/"k8s-configs"/self.env.primary_region/"kustomization.yaml"

        # Add patch(s) into base kustomization.yaml
        add_entries_in_kust(kust_filepath=kust_filepath, key=key, values=values)

        # Do specific operations based on the patch
        self._do_patch_ops(self.patch_filepath, git_message=git_message, dry_run=dry_run)

        # Create merge request for CSR repo
        self.create_merge_request(repo_path=self.env.csr_path, git_message=git_message, dry_run=dry_run)

        echo(f"\n✅ The patch {style(self.patch_filepath.name, fg='green')} is added into {style(kust_filepath, fg='green')}")

    def _do_patch_ops(self, patch_filepath: Path, git_message: str=None, dry_run: bool=False) -> None:
        """ Do specific operations based on the patch file name """

        # If the patch is observability-opensearch-kust-patch, then add env vars
        if patch_filepath.name.startswith("observability-opensearch-kust-patch"):
            key = "OS_BOOTSTRAP_IMAGE_TAG"
            value = "v1.19.2.1" if "v1.19.2" in self.env.platform_version else "v2.0.2"
            update_prop(filepath=self.env.base_env_vars_filepath, prop=key, value=value)
            echo(f"\nThe environment variable {style(f'{key}={value}', fg='green')} is added/updated in {style(self.env.base_env_vars_filepath, fg='green')}")

        # Add PA cert validation hook in profile-repo for pa-cert-validation-kust-patch.yaml
        if patch_filepath.name.startswith("pa-cert-validation-kust-patch"):
            hook = "engine-utils.sh"
            src_path = str(PACKAGE_DIR / get_config('TemplatesDir', key='scripts') / hook)
            dst_path = self.env.pr_path.joinpath(f"profiles/pingaccess/hooks/util/{hook}")
            dst_path.parent.mkdir(parents=True, exist_ok=True)  # Create parent directory if it doesn't exist
            copy2(src_path, dst_path)
            echo(f"\nThe hook {style(hook, fg='green')} is copied to {style(dst_path, fg='green')}")
            self.create_merge_request(repo_path=self.env.pr_path, git_message=git_message, dry_run=dry_run) # Create merge request for PR repo

    def create_merge_request(self, repo_path: Path, git_message: str=None, dry_run: bool=False) -> str:
        """ Create a merge request for the patch in CSR or PR repos """

        if not dry_run:
            git_message = git_message or sub(r'-v1\..*$', '', self.patch_filepath.stem).replace('-', ' ').title()
            mr_url = self.env.create_merge_request(repo_path=repo_path, message=git_message)
            echo(f"\n{style(f'Merge request ({repo_path.stem}):', fg='green')}\n{mr_url}")
