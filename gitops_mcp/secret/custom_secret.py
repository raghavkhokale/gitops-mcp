"""" Custom secret class """
from pathlib import Path
from click import echo, secho, prompt, confirm, style, Choice
from gitops_mcp.utils.common import read_yaml, write_yaml, get_template, update_custom_kust, get_config, OptionalChoice
from gitops_mcp.secret.utils import kubeseal_secret_to_file, kubeseal_secret_to_dict, prompt_secrets, is_valid_cert, get_sealed_secret, create_sealed_secrets, update_sealed_secrets
from gitops_mcp.utils.environment import Environment

class CustomSecret:
    """ Custom secret class """
    def __init__(self, environment: Environment, secrets: dict=None, sealed_filename: str=None, secret_name: str=None, namespace: str=None, scope: str= None, product: str=None, debug: bool=False):
        self.env: Environment = environment
        self.secrets: dict[str, str] = secrets or prompt_secrets()
        self.product: str = product or self._get_product(sealed_filename)                      # Referenced by self._get_sealed_filepath(), custom_resources_dir

        self.custom_resources_dir: Path = self.env.get_custom_resources_dir(self.product)

        self.sealed_filepath: Path = self._get_sealed_filepath(sealed_filename)
        self.sealed_yaml: dict = self._get_sealed_yaml()
        self.secret_name: str = secret_name or self._get_secret_name()
        self.namespace: str = namespace or self._get_namespace()
        self.scope: str = scope or self._get_scope()
        self.debug: bool = debug

    def _get_product(self, sealed_filename: str)-> str:
        """ Get product where secret(s) will be mounted """

        # Skip mounting the secret into product, when the secret is a cert or custom secret(s) in sealed-secrets.yaml
        if is_valid_cert(value=next(iter(self.secrets.values()))) or sealed_filename == self.env.sealed_secrets.name:
            return None

        # Prompt for product to mount secret(s) into custom-patches.yaml
        choices = ['pingdirectory', 'pingdatasync', 'logstash']
        text = f"\nEnter the product to mount secret(s) [{style(', '.join(choices), fg='green')}] ({style('Enter to skip', fg='cyan')})"
        return prompt(text, type=OptionalChoice(choices), default="", show_default=False)

    def _get_sealed_filepath(self, sealed_filename: str)-> Path:
        """ Get sealed secret filepath """

        if sealed_filename:
            # If sealed secret file is sealed-secrets.yaml, then return the sealed secrets filepath
            if sealed_filename == self.env.sealed_secrets.name:
                return self.env.sealed_secrets

            # If sealed secret file is custom sealed secret file, then return its path by appending it to custom_resources dir
            return self.custom_resources_dir / sealed_filename

        default_filename = f'sealed-{self.env.customer_dir}-{self.product}-secrets.yaml' if self.product else f'sealed-{self.env.customer_dir}-secrets.yaml'
        sealed_filename = prompt(text='\nSealed secret filename', default=default_filename).strip()

        # If sealed secret file is sealed-secrets.yaml, then return its filepath else return the filepath by appending it to custom-resources dir
        return self.env.sealed_secrets if sealed_filename == self.env.sealed_secrets.name else self.custom_resources_dir / sealed_filename

    def _get_sealed_yaml(self)-> dict:
        """ Get sealed secret YAML content """

        # If sealed secret file doesn't exist, or it's sealed-secrets.yaml, then return empty dict
        if not self.sealed_filepath.is_file() or self.sealed_filepath.name == self.env.sealed_secrets.name:
            return {}

        # If sealed secret file exists, and its a custom sealed secret file, then read it
        return read_yaml(self.sealed_filepath)

    def _get_secret_name(self)-> str:
        """ Get sealed secret name """
        # If sealed secret file exists, then reads secret name from it
        if self.sealed_yaml:
            return self.sealed_yaml['metadata']['name']

        secret_name = f'{self.env.customer_dir}-{self.product}-secrets' if self.product else self.sealed_filepath.stem.replace('sealed-', 'acme-')
        return prompt(text='Secret name', default=secret_name).strip()

    def _get_namespace(self)-> str:
        """ Get sealed secret namespace """
        # If sealed secret file exists, then reads namespace from it
        if self.sealed_yaml:
            return self.sealed_yaml['metadata']['namespace']

        namespace = 'elastic-stack-logging' if self.product == 'logstash' else 'ping-cloud'
        return prompt(text='Sealed secret namespace', default=namespace).strip()

    def _get_scope(self)-> str:
        """ Get sealed secret scope """

        if self.sealed_yaml:
            annotations = self.sealed_yaml.get('metadata').get('annotations', {})
            if annotations.get('sealedsecrets.bitnami.com/namespace-wide') == 'true':
                return 'namespace-wide'

            return 'strict'

        # default scope is 'strict' if sealed secret file is sealed-secrets.yaml, otherwise it's 'namespace-wide'
        default_scope = 'strict' if self.sealed_filepath.name == self.env.sealed_secrets.name else 'namespace-wide'
        return prompt(text='Sealed secret scope', default=default_scope, type=Choice(['namespace-wide', 'strict']))

    def _is_merge_into(self)-> bool:
        """ Check if sealed secret file exists and the scope is 'namespace-wide', then merge secret into it """

        # If sealed secret file already exists
        if self.sealed_yaml:
            # If secret name and namespace match, then append secret into it
            if self.secret_name == self.sealed_yaml['metadata']['name'] and self.namespace == self.sealed_yaml['metadata']['namespace']:
                return True

            # If secret name and namespace don't match, then prompt user to override sealed file or abort
            confirm(style(f"\nWarn: Sealed secret file '{self.sealed_filepath.name}' already exists! Override it?", fg='yellow'), abort=True)
            self.scope = prompt(text='Sealed secret scope', default='namespace-wide', type=Choice(['namespace-wide', 'strict']))

        return False

    def _merge_patch(self, custom_patches: list[dict], patch: dict)-> list[dict]:
        """ Merge product patch into custom-patches.yaml """

        # If custom_patches is a single patch (dict), then convert it to a list
        if not isinstance(custom_patches, list):
            custom_patches = [custom_patches]

        for i, _ in enumerate(custom_patches):
            # If there's a custom patch with the same name, then merge it
            if custom_patches[i] and custom_patches[i]['metadata']['name'] == patch['metadata']['name']:

                patch_secrets = patch['spec']['template']['spec']['containers'][0]['env']
                if 'env' in custom_patches[i]['spec']['template']['spec']['containers'][0]:
                    existing_secrets = [n['name'] for n in custom_patches[i]['spec']['template']['spec']['containers'][0]['env']]
                    for sec in patch_secrets:
                        if sec['name'] not in existing_secrets:
                            custom_patches[i]['spec']['template']['spec']['containers'][0]['env'].append(sec)
                else:
                    custom_patches[i]['spec']['template']['spec']['containers'][0]['env'] = patch_secrets

                return custom_patches

        custom_patches.append(patch)
        return custom_patches

    def _generate_kubeseal_cmd(self)-> str:
        """ Generate kubeseal command """

        key_value: list[str] = []
        for key, value in self.secrets.items():
            flag = '--from-file' if is_valid_cert(value) else '--from-literal'
            formatted_value = Path(value).expanduser() if flag == '--from-file' else value
            key_value.append(f" {flag} {key}='{formatted_value}'")

        # If sealed secret file exists, and secret name and namespace matches, then use '--merge-into' flag
        flag = '--merge-into' if self._is_merge_into() else '--sealed-secret-file'
        kubeseal_cmd = f'kubeseal --cert {self.env.sealing_key} --namespace {self.namespace} --scope {self.scope} --format yaml {flag} {self.sealed_filepath}'
        secret_cmd = f'kubectl create secret generic {self.secret_name} --namespace={self.namespace} --dry-run=client --output yaml' + ''.join(key_value)

        cmd = f'{secret_cmd} | {kubeseal_cmd}'
        return cmd

    def add_custom_patch(self)-> None:
        """ Add a custom patch """

        custom_patches_filepath = self.custom_resources_dir.parent / 'custom-patches.yaml'

        patch = get_template(f'{self.product}-patch.j2', secret_name=self.secret_name, secrets=list(self.secrets.keys()))
        custom_patches = self._merge_patch(custom_patches=read_yaml(custom_patches_filepath), patch=read_yaml(patch))

        write_yaml(custom_patches, custom_patches_filepath)
        secho(f"\n✅ {style(self.product, fg='green')} patch added into the file: {custom_patches_filepath}")

    def create_merge_request(self)-> None:
        """ Create a merge request """

        git_message = "Add custom secrets"
        if self.product:
            git_message += f" for {get_config('ProductTypes', key=self.product).upper()}"

        mr = self.env.create_merge_request(self.env.csr_path, message=prompt("Merge request title", default=git_message))
        echo(f"\nMerge request: {style(mr, fg='green')}")

    def create_custom_secret(self)-> None:
        """ Add or update custom sealed secret(s) into a file in k8s-configs/base/custom-resources/ dir """

        # Create sealed secret file
        kubeseal_secret_to_file(command=self._generate_kubeseal_cmd(), sealed_filepath=self.sealed_filepath, debug=self.debug)

        # Add sealed secret filename into kustomization.yaml
        update_custom_kust(kust_filepath=self.custom_resources_dir / 'kustomization.yaml', filename=self.sealed_filepath.name)

        # Add sealed secret into custom-patches.yaml
        if self.product:
            self.add_custom_patch()

    def add_sealed_secret(self) -> None:
        """ Add or update a sealed secret into the sealed-secrets.yaml file. """

        # Seal the secret values using kubeseal
        sealed_values = kubeseal_secret_to_dict(self.secrets, self.secret_name, self.namespace, self.scope, self.env.sealing_key, self.debug)

        # Update the sealed secret if it already exists in the sealed-secrets.yaml file
        if is_secret_exist := bool(get_sealed_secret(self.sealed_filepath, self.secret_name, self.namespace)):
            sealed_secrets = update_sealed_secrets(sealed_values, self.sealed_filepath, self.secret_name, self.namespace)
        # Create and add a new sealed secret if it doesn't exist in the sealed-secrets.yaml file
        else:
            sealed_secrets = create_sealed_secrets(sealed_values, self.sealed_filepath, self.secret_name, self.namespace)

        write_yaml(sealed_secrets, self.sealed_filepath)
        secho(f"\n✅ Sealed secret {style(self.secret_name, fg='green')} {'updated' if is_secret_exist else 'created'} into the file: {self.sealed_filepath}")
