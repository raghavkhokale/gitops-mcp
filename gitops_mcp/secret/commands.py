""" Auth module """
from pathlib import Path
import click
from gitops_mcp.utils.common import get_config, ClickPathWithTilde, OptionalChoice
from gitops_mcp.secret.tls_secret import TlsSecret
from gitops_mcp.secret.custom_secret import CustomSecret
from gitops_mcp.secret.utils import get_cert_type, get_key, extract_cert_key, PEM, validate_cert_key
from gitops_mcp.utils.environment import Environment

@click.group()
def secret():
    """ Custom secret and TLS certificate commands """

@secret.command()
@click.option('-c', '--customer-dir', help='Customer CSR directory name')
@click.option('-e', '--environment', help='Customer environment', type=click.Choice(get_config('EnvironmentTypes')))
@click.option('-t', '--ticket', help='Jira ticket')
@click.option('-f', '--certificate', help='Certificate file in PKCS or PEM format (pfx, p12, pem, crt, cer)', type=ClickPathWithTilde(exists=True, dir_okay=False, path_type=Path))
@click.option('-k', '--key', help='Key file [Required for PEM certificate]', type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Skip merge request")
def cert_host(customer_dir, environment, ticket, certificate, key, dry_run):
    """ add or update TLS secret and virtual host(s) """

    env = Environment.get_environment(customer_dir, environment, ticket, dry_run)
    click.echo(f"\nCreating or updating TLS secret(s) and virtual host(s) for {click.style(env, fg='green')} ...\n")

    while True:
        cert = certificate or click.prompt('\nCertificate file [PKCS or PEM format (pfx, p12, pem, crt, cer)]', type=ClickPathWithTilde(exists=True, dir_okay=False, path_type=Path))

        if get_cert_type(cert) == PEM:  # If the certificate is in PEM format, prompt for private key file (if not provided in the command)
            key = get_key(key)
        else:                           # If the certificate is in PKCS format, extract the cert and private key from the file
            cert, key = extract_cert_key(cert)

        # Validate certificate and private key files
        validate_cert_key(cert, key)

        tls_secret = TlsSecret(environment=env, certificate=cert, key=key)
        tls_secret.create_sealed_secret()

        # Prompt for creating or updating Ingress virtual host(s)
        choices = ['pingfederate', 'pingaccess', 'pingdirectory']
        text = f"\nEnter the product to add virtual host(s) [{click.style(', '.join(choices), fg='green')}] ({click.style('Enter to skip', fg='cyan')})"
        product = click.prompt(text, type=OptionalChoice(choices), default="", show_default=False)

        # If user chooses to add virtual host(s) for a product, create/update ingress
        if product in choices:
            tls_secret.create_ingress(product, is_mtls=click.confirm(text=f"Is {click.style(product, fg='green')} ingress MTLS", prompt_suffix='? ', abort=False))

        # If no more certificates to add/update, break the loop
        if not click.confirm('\nMore certificates to add/update', prompt_suffix='? ', abort=False):
            break

        # If user chooses to add more certificates, reset the certificate and key variables
        certificate = key = None
        click.echo('*' * 80)

    # Create merge request if not dry run and if the user confirms
    if not dry_run and click.confirm(text='\nCreate merge request', prompt_suffix='? ', abort=False):
        tls_secret.create_merge_request(product)
    else:
        click.secho("\nDone.", bold=True)

@secret.command()
@click.option('-c', '--customer-dir', help='Customer CSR directory name')
@click.option('-e', '--environment', help='Customer environment', type=click.Choice(get_config('EnvironmentTypes')))
@click.option('-t', '--ticket', help='Jira ticket')
@click.option('-s', '--literal', help='A key and literal value to insert in secret (e.g -s key1=value1 -s ca.crt=/tmp/ca.crt)', multiple=True)
@click.option('-f', '--sealed-filename', help='Sealed secret filename', type=ClickPathWithTilde(dir_okay=False, path_type=Path))
@click.option('-p', '--product', help='Mount secret(s) into the product', type=click.Choice(['pingdirectory', 'pingdatasync', 'logstash']))
@click.option('--dry-run', default=False, show_default=True, is_flag=True, help="Skip merge request")
@click.option('--debug', help='Print debug messages', is_flag=True)
def custom_secret(customer_dir, environment, ticket, literal, sealed_filename, product, dry_run, debug):
    """ add or update custom secret(s) """

    env = Environment.get_environment(customer_dir, environment, ticket, dry_run)
    click.echo(f"\nCreating or updating custom sealed secret(s) for {click.style(env, fg='green')} ...\n")

    custom_secret_obj = CustomSecret(environment=env, secrets=literal, sealed_filename=sealed_filename, product=product, debug=debug)

    # Add or update custom secret(s) in k8s-configs/sealed-secrets.yaml
    if custom_secret_obj.sealed_filepath.name == "sealed-secrets.yaml":
        custom_secret_obj.add_sealed_secret()

    # Add or update secret(s) in a sealed secret file in k8s-configs/base/custom-resources/
    else:
        custom_secret_obj.create_custom_secret()

    # Create merge request if not dry run and if the user confirms
    if not dry_run and click.confirm(text='\nCreate merge request', prompt_suffix='? ', abort=False):
        custom_secret_obj.create_merge_request()
    else:
        click.secho("\nDone.", bold=True)
