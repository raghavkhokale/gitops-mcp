from pathlib import Path
from cryptography.hazmat.primitives.serialization import load_pem_private_key, pkcs12, PublicFormat, PrivateFormat, Encoding, NoEncryption
from cryptography.x509 import load_pem_x509_certificate
from cryptography.hazmat.primitives.asymmetric import rsa, ec
from click import secho, style, prompt, confirm, Abort
from gitops_mcp.utils.common import run_cmd, read_yaml, get_template, cleanup_output_dir, ClickPathWithTilde

# Constants for certificate formats
PKCS = 'PKCS'
PEM = 'PEM'

def kubeseal_secret_to_file(command: str, sealed_filepath: Path, debug: bool=False)-> None:
    """ Seal secrets using kubeseal and write them to a file. """

    run_cmd(command=f'{command}', debug=debug, shell=True)
    if sealed_filepath.stat().st_size == 0:
        secho(f"Error: An error occurred when creating kubeseal file {sealed_filepath}", fg='bright_red')
        raise Abort()

    secho(f"\n✅ Sealed secret generated in the file: {sealed_filepath}")

def kubeseal_secret_to_dict(secrets: dict, secret_name: str, namespace: str, scope: str, sealing_key: Path, debug: bool=False) -> dict:
    """ Seal key-value secrets using kubeseal and return them as a dictionary. """

    sealed_secrets = {}
    for key, value in secrets.items():
        kubeseal_cmd = f"kubeseal --raw --cert {sealing_key} --namespace {namespace} --name {secret_name} --scope {scope}"
        if is_valid_cert(value):
            sealed_secrets[key] = run_cmd(command=f"{kubeseal_cmd} --from-file {Path(value).expanduser()}", debug=debug)
        else:
            sealed_secrets[key] = run_cmd(command=kubeseal_cmd, cmd_input=value, debug=debug)

    return sealed_secrets

def get_cert_type(certificate: Path)-> str:
    """ Get certificate file type (extension) """
    if certificate.suffix in ['.pfx', '.p12']:
        return PKCS

    cert = certificate.read_text(encoding='utf-8')
    if 'BEGIN CERTIFICATE' in cert and 'END CERTIFICATE' in cert:
        return PEM

    secho('\nError: Invalid certificate type.', fg='bright_red')
    raise Abort()

def get_key(key_filepath: Path)-> Path:
    """ Get private key file path from user input and decrypt it if it's encrypted. """

    key_filepath = key_filepath or prompt('Key file', type=ClickPathWithTilde(exists=True, dir_okay=False, path_type=Path))
    key_bytes = key_filepath.read_bytes()
    password = None

    try:
        # Try loading the private key without password first to check if it's encrypted or not
        load_pem_private_key(key_bytes, password=None)
        return key_filepath
    except TypeError:
        password = prompt(f"The private key is encrypted, provide password for {style(key_filepath.name, fg='green')}", default='', hide_input=True, show_default=False).strip()
    except ValueError:
        secho(f"Error: {key_filepath.name!r} is not a valid private key!", fg="bright_red")
        raise Abort()

    try:
        private_key = load_pem_private_key(key_bytes, password=password.encode())
        decrypted_filepath = Path(f"{key_filepath.with_suffix('')}_decrypted.key")
        decrypted_filepath.write_bytes(private_key.private_bytes(encoding=Encoding.PEM, format=PrivateFormat.PKCS8, encryption_algorithm=NoEncryption()))
        secho(f"\n✅ Decrypted private key is saved at: {decrypted_filepath!r}")

        return decrypted_filepath
    except Exception as e:
        secho(f"Error: Failed to decrypt the private key {key_filepath.name!r}: {e}", err=True, fg='bright_red')
        raise Abort() from e

def extract_cert_key(pfx_filepath: Path) -> tuple[Path, Path]:
    """ Extract certificate and key from PKCS12 file """

    # Prompt for password and load the certificate
    password = prompt(f"Password for {style(pfx_filepath.name, fg='green')}", default='', hide_input=True, show_default=False).strip()
    try:
        private_key, certificate, additional_certs = pkcs12.load_key_and_certificates(data=pfx_filepath.read_bytes(), password=password.encode())

        # Extract cert to PEM file
        pem_parts = []
        if certificate:
            pem_parts.append(certificate.public_bytes(Encoding.PEM))
        if additional_certs:
            for ca in additional_certs:
                pem_parts.append(ca.public_bytes(Encoding.PEM))

        cert_filepath = pfx_filepath.with_suffix(".pem")
        cert_filepath.write_bytes(b''.join(pem_parts))
        secho(f"\n✅ Certificate is extracted into: {cert_filepath}")

        # Extract key to PEM file
        key_pem = private_key.private_bytes(encoding=Encoding.PEM, format=PrivateFormat.PKCS8, encryption_algorithm=NoEncryption())
        key_filepath = pfx_filepath.with_suffix(".key")
        key_filepath.write_bytes(key_pem)
        secho(f"\n✅ Private key is extracted into: {key_filepath}")

        return cert_filepath, key_filepath
    except Exception as e:
        secho(f"\nError: Failed to extract certificate and key from '{pfx_filepath.name}': {e}", err=True, fg='red')
        raise Abort() from e

def is_valid_cert(value: str) -> bool:
    """Validate if the given value is a valid cert file (and not a literal secret)."""
    try:
        file = Path(value).expanduser()
        if file.is_file():
            # If file is a valid cert file, and it's not empty, then return True
            if file.stat().st_size > 0:
                return True

            # If file is a valid cert file, but it's empty, then abort
            secho(f"Error: Cert file {file} exists but is empty!", fg='bright_red')
            raise Abort()
    except RuntimeError:
        pass

    return False

def validate_cert_key(cert_filepath: Path, key_filepath: Path) -> None:
    """ Validate certificate and private key """

    # Validate that the cert file does not contain a private key (common mistake when using .pem files)
    if b"PRIVATE KEY-----" in cert_filepath.read_bytes():
        secho(f"\nError: PRIVATE KEY detected in certificate chain file, remove it before use: '{cert_filepath}'", fg='bright_red')
        raise Abort()

    # Validate certificate chain
    if is_valid_chain(cert_filepath):
        secho(f"\n✅ Certificate chain is valid for the cert {style(cert_filepath.name, fg='green')}")
    else:
        secho(f"\nWarn: Certificate chain is INVALID for the cert {style(cert_filepath.name, bold=True)}", fg='yellow')
        confirm(text='Would you like to continue', prompt_suffix='? ', abort=True)

    # Validate certificate and private key md5
    if is_valid_cert_key(cert_filepath, key_filepath):
        secho(f"✅ Certificate {style(cert_filepath.name, fg='green')} and private key {style(key_filepath.name, fg='green')} files are valid")
    else :
        secho(f"\nError: Certificate '{cert_filepath.name}' and private key '{key_filepath.name}' files doesn't match!", fg='red')
        raise Abort()

def is_valid_cert_key(cert_filepath: Path, key_filepath: Path) -> bool:
    """ Verify certificate and private key match using public key modulus or byte comparison (supports RSA and EC). """

    try:
        # Load certificate public key
        cert_pub_key = load_pem_x509_certificate(cert_filepath.read_bytes()).public_key()

        # Load private key public key
        key_pub_key = load_pem_private_key(key_filepath.read_bytes(), password=None).public_key()

        # For RSA, compare modulus
        if isinstance(cert_pub_key, rsa.RSAPublicKey) and isinstance(key_pub_key, rsa.RSAPublicKey):
            cert_modulus = cert_pub_key.public_numbers().n
            key_modulus = key_pub_key.public_numbers().n

            if cert_modulus == key_modulus:
                return True

        # For EC, compare public numbers
        elif isinstance(cert_pub_key, ec.EllipticCurvePublicKey) and isinstance(key_pub_key, ec.EllipticCurvePublicKey):
            cert_nums = cert_pub_key.public_numbers()
            key_nums = key_pub_key.public_numbers()

            if cert_nums.x == key_nums.x and cert_nums.y == key_nums.y and cert_nums.curve.name == key_nums.curve.name:
                return True

        # Fallback: Compare public key bytes
        cert_pub_bytes = cert_pub_key.public_bytes(encoding=Encoding.PEM, format=PublicFormat.SubjectPublicKeyInfo)
        key_pub_bytes = key_pub_key.public_bytes(encoding=Encoding.PEM, format=PublicFormat.SubjectPublicKeyInfo)

        if cert_pub_bytes == key_pub_bytes:
            return True

    except Exception as e:
        secho(f"Error validating the certificate and key: {e}")
        raise Abort() from e

    return False

def is_valid_chain(cert_filepath: Path, debug: bool=False) -> bool:
    """ Verify certificate chain using OpenSSL. """

    output_dir = Path('output')
    cmd_parts = ["openssl", "verify"]

    # Extract all certificates from the file
    start_line = '-----BEGIN CERTIFICATE-----'
    all_certs = [(start_line + cert) for cert in cert_filepath.read_text(encoding='utf-8').split(start_line)[1:]]

    # Extract leaf, intermediate, and root certificates based on the number of certificates
    match all_certs:
        case [leaf, intermediate, root]:                    # Leaf, intermediate, and root certificate
            intermediate = [intermediate]
        case [leaf, *intermediate, root] if intermediate:   # Leaf, multiple intermediates (list), and root certificate
            pass
        case [leaf, intermediate]:                          # Leaf and intermediate certificates only
            intermediate = [intermediate]
            root = None
        case _:
            return False

    # Write leaf, intermediate, and root certificates to output directory
    leaf_filepath = output_dir / "leaf.pem"
    leaf_filepath.write_text(leaf, encoding='utf-8')

    intermediate_filepath = output_dir / "intermediate.pem"
    intermediate_filepath.write_text(''.join(intermediate), encoding='utf-8')

    # Write root certificate if it exists
    if root:
        root_filepath = output_dir / "root.pem"
        root_filepath.write_text(root, encoding='utf-8')
        cmd_parts += ["-CAfile", str(root_filepath)]

    # Verify the leaf cert using intermediate certs (untrusted) and optional root CA
    cmd_parts += ["-untrusted", str(intermediate_filepath), str(leaf_filepath)]
    cmd = " ".join(cmd_parts)

    # Run the command to verify the certificate chain
    result = run_cmd(cmd, abort_on_error=False, debug=debug)

    # Remove the certs from the output directory
    cleanup_output_dir()

    return result.strip().endswith(": OK")

def prompt_secrets() -> dict[str, str]:
    """ Prompt user to enter secrets as key-value pairs. """
    secrets = {}

    while True:
        value = prompt(text=f"Enter secret as key=value (e.g. key1=value1 or ca.crt=~/ca.crt) [{style('Enter when done', fg='cyan')}]", default='', show_default=False).strip()

        # If no secrets were entered, then prompt user to enter at least one secret
        if not value:
            if secrets:
                break

            continue

        if '=' not in value:
            secho(f"Error: Invalid secret format '{value}'. Expected key=value!", fg='yellow')
            continue

        # Add secret key-value pair to the secrets dictionary
        secrets.update({k.strip(): v.strip().strip("'").strip('"') for k, v in [value.split('=', 1)]})

    return secrets

def get_sealed_secret(sealed_secrets_filepath: Path, secret_name: str, namespace: str)-> dict:
    """ Find a sealed secret by its name and namespace in sealed-secrets.yaml file. """

    sealed_secrets = read_yaml(sealed_secrets_filepath)
    if not sealed_secrets:
        return {}

    # If sealed secrets is a single dict, convert it to a list
    if not isinstance(sealed_secrets, list):
        sealed_secrets = [sealed_secrets]

    # If sealed secrets is a list, find the one with the matching name
    for secret in sealed_secrets:
        metadata = secret.get("metadata", {})
        if metadata.get("name") == secret_name and metadata.get("namespace") == namespace:
            return secret

    return {}

def create_sealed_secrets(sealed_values: dict, sealed_secrets_filepath: Path, secret_name: str, namespace: str)-> list:
    """ Create a sealed secrets and append to the sealed-secrets.yaml file. """

    sealed_secrets = get_sealed_secrets(sealed_secrets_filepath)

    # Create a new sealed secret from template and append it to sealed_secrets
    sealed_secret = get_template('sealed-secrets.j2', secret_name=secret_name, namespace=namespace, secrets=sealed_values)
    sealed_secrets.append(read_yaml(sealed_secret))

    return sealed_secrets

def update_sealed_secrets(sealed_values: dict, sealed_secrets_filepath: Path, secret_name: str, namespace: str) -> list:
    """ Merge sealed_values into the matching sealed secret's encryptedData block."""

    sealed_secrets = get_sealed_secrets(sealed_secrets_filepath)

    for i, secret in enumerate(sealed_secrets):
        if (secret_name == secret.get("metadata", {}).get("name") and namespace == secret.get("metadata", {}).get("namespace")):

            # Merge new values (preserve existing, override if already exists)
            encrypted_data = secret.get("spec", {}).get("encryptedData", {})
            encrypted_data.update(sealed_values)
            sealed_secrets[i]["spec"]["encryptedData"] = encrypted_data
            break

    return sealed_secrets

def get_sealed_secrets(sealed_secrets_filepath: Path)-> list:
    """ Get the sealed secrets from the sealed-secrets.yaml file. """

    sealed_secrets = read_yaml(sealed_secrets_filepath)

    # If there's no sealed secret, return an empty list
    if not sealed_secrets:
        return []

    # If sealed secrets is a single dict, convert it to a list
    if not isinstance(sealed_secrets, list):
        sealed_secrets = [sealed_secrets]

    return sealed_secrets
