""" TLS secret class """
from pathlib import Path
from click import echo, secho, prompt, style, confirm, Abort
from cryptography.x509 import load_pem_x509_certificate, oid, DNSName
from gitops_mcp.utils.common import read_yaml, write_yaml, get_template, get_config, update_custom_kust, ClickPathWithTilde
from gitops_mcp.secret.utils import kubeseal_secret_to_file
from gitops_mcp.utils.environment import Environment
from gitops_mcp.secret.custom_secret import CustomSecret

class TlsSecret:
    """ Tls secret class """

    def __init__(self, environment: Environment, certificate: Path, key: Path):
        self.env: Environment = environment
        self.cert_filepath: Path = certificate
        self.key_filepath: Path = key

        self.common_name: str = self._get_common_name()
        self.san_names: list[str] = self._get_san()
        self.sealed_filepath: Path = self._get_sealed_filepath()
        self.secret_name: str = self._get_secret_name()

    def _get_sealed_filepath(self) -> Path:
        """ Get sealed secret filepath """
        sealed_filename = prompt(text='\nSealed secret filename', default=f'sealed-tls-cert-{self.common_name}.yaml').strip()
        return self.env.custom_resources_dir.joinpath(sealed_filename)

    def _get_ingress_filename(self, hosts: list, product: str) -> Path:
        """ Get ingress filepath """
        ingress_filename = f'{self.common_name}.yaml' if len(hosts) > 1 else f'{hosts[0]}.yaml'
        return prompt(text=f"{style(product, fg='green')} ingress filename", default=ingress_filename).strip()

    def _get_secret_name(self)-> str:
        """ Get secret name """

        # If sealed secret file exists, then reads secret name from it
        if self.sealed_filepath.is_file():
            return read_yaml(self.sealed_filepath)['metadata']['name']

        return prompt(text='Secret name', default=self.sealed_filepath.stem.replace('sealed-', 'tenant-b-')).strip()

    def _get_common_name(self) -> str:
        """ Get CN (common name) from the certificate """

        cert = load_pem_x509_certificate(self.cert_filepath.read_bytes())
        common_name = cert.subject.get_attributes_for_oid(oid.NameOID.COMMON_NAME)

        if not common_name:
            secho(f"Error: Common Name (CN) not found in the certificate file {self.cert_filepath}!", fg='bright_red')
            raise Abort()

        return common_name[0].value

    def _get_san(self) -> list[str]:
        """ Get Subject Alternative Names (SAN) from the certificate """
        cert = load_pem_x509_certificate(self.cert_filepath.read_bytes())
        try:
            ext = cert.extensions.get_extension_for_oid(oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            return ext.value.get_values_for_type(DNSName)
        except Exception as e:
            secho(f"Error: Failed to fetch Subject Alternative Names from the certificate file {self.cert_filepath}!\n{e}", fg='bright_red')
            raise Abort() from e

    def _get_ingress_hosts(self, product: str)-> list[str]:
        """ Get ingress virtual hosts """
        # Prompt user for ingress hostname if there's more than one DNS or its a wildcard certificate
        if len(self.san_names) > 1 or self.common_name.startswith('*'):
            vhosts = prompt(f"\n{style(product, fg='green')} virtual hosts (comma-separated)").strip()

            invalid_hosts = [host for host in vhosts.split(',') if host.strip() not in self.san_names]
            if invalid_hosts:
                secho(f"\nWarn: The virtual hosts '{', '.join(invalid_hosts)}' are NOT present in the certificate's SANs:", fg='yellow')
                secho(', '.join(self.san_names))
                confirm(text='\nWould you like to continue', abort=True)

            # returns a list of unique, non-empty hosts extracted from a comma-separated hostnames
            return list(dict.fromkeys([host.strip() for host in vhosts.split(',') if host.strip()]))

        return [self.common_name]

    def _save_ingress_file(self, ingress_filepath: Path, ingress: str, product: str)-> None:
        """ Save ingress file """

        # If ingress file doesn't exist, then create it
        if not ingress_filepath.is_file():
            ingress_filepath.write_text(ingress, encoding='utf-8')
            secho(f"\n✅ Ingress for {style(product, fg='green')} generated at: {ingress_filepath}")
            return

        # If ingress file exists, then add the new virtual hosts into it
        ingress_yaml = read_yaml(ingress_filepath)
        vhosts_yaml = read_yaml(ingress)

        # Skip hosts and rules that already exist
        existing_hosts = set(ingress_yaml['spec']['tls'][0]['hosts'])
        existing_rules = {rule['host'] for rule in ingress_yaml['spec']['rules']}
        new_hosts = [host for host in vhosts_yaml['spec']['tls'][0]['hosts'] if host not in existing_hosts]
        new_rules = [rule for rule in vhosts_yaml['spec']['rules'] if rule['host'] not in existing_rules]

        if new_hosts and new_rules:
            ingress_yaml['spec']['tls'][0]['hosts'].extend(new_hosts)
            ingress_yaml['spec']['rules'].extend(new_rules)
            write_yaml(ingress_yaml, ingress_filepath)
            secho(f"\n✅ Ingress for {style(product, fg='green')} updated at: {ingress_filepath}")
        else:
            secho(f"\nWarn: Provided host(s) already exist into {product} ingress {style(ingress_filepath.name, bold=True)}!", fg='yellow')

    def _generate_kubeseal_cmd(self)-> str:
        """ Generate kubeseal command """
        kubeseal_cmd = f'kubeseal --cert {self.env.sealing_key} --sealed-secret-file {self.sealed_filepath} --namespace <namespace> --scope namespace-wide --format yaml'
        secret_cmd = f'kubectl create secret tls {self.secret_name} --cert={self.cert_filepath} --key={self.key_filepath} --namespace=<namespace> --dry-run=client --output yaml'
        return f'{secret_cmd} | {kubeseal_cmd}'

    def _create_mtls_secret(self)-> None:
        """ Create CA sealed secret file """
        ca_cert = prompt('\nCA certificate file', type=ClickPathWithTilde(exists=True, dir_okay=False, path_type=Path))
        ca_secret_name = prompt('CA secret name', default='ca-secret').strip()
        ca_sealed_filename = prompt('CA secret filename', default=f'sealed-tls-cert-{ca_secret_name}.yaml').strip()
        CustomSecret(self.env, secrets={"ca.crt": ca_cert}, sealed_filename=ca_sealed_filename, secret_name=ca_secret_name, scope='namespace-wide').create_custom_secret()
        return ca_secret_name

    def create_sealed_secret(self)-> Path:
        """ Kubeseal certificate and key """
        # Create sealed secret file
        kubeseal_secret_to_file(command=self._generate_kubeseal_cmd(), sealed_filepath=self.sealed_filepath)

        # Add sealed secret filename into kustomization.yaml
        update_custom_kust(self.env.custom_resources_kust, self.sealed_filepath.name)

    def create_ingress(self, product: str, is_mtls: bool=False)-> None:
        """ Create ingress """
        # Create MTLS secret if required
        ca_secret_name = self._create_mtls_secret() if is_mtls else None

        # Prompt for ingress vhosts and port
        hosts = self._get_ingress_hosts(product)
        port = prompt(f"\n{style(product, fg='green')} backend service port", show_default=True, default=get_config('ProductPorts', key=product))

        # Create ingress template
        ingress = get_template(f'{product}-ingress.j2', secret_name=self.secret_name, ingress_name=hosts[0], hosts=hosts, port=port, ca_secret_name=ca_secret_name)
        ingress_filepath = self.env.custom_resources_dir.joinpath(self._get_ingress_filename(hosts, product))

        # Write ingress file
        self._save_ingress_file(ingress_filepath, ingress, product)

        # Add ingress filename into kustomization.yaml
        update_custom_kust(self.env.custom_resources_kust, ingress_filepath.name)

    def create_merge_request(self, product: str)-> str:
        """ Create merge request """
        git_message = "Update TLS cert"
        if product:
            git_message += f" for {get_config('ProductTypes', key=product).upper()} and add vhosts"

        mr = self.env.create_merge_request(self.env.csr_path, message=prompt("Merge request title", default=git_message))
        echo(f"\nMerge request: {style(mr, fg='green')}")
