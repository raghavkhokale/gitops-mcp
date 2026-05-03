"""Secret tools — TLS certificates and custom sealed secrets.

Wraps the beops TlsSecret and CustomSecret classes.
All secret creation is destructive (modifies CSR, runs kubeseal) and
returns a preview for user approval.
"""

from __future__ import annotations

from . import _approval


def secret_list(tenant: str, environment: str) -> dict:
    """List sealed secrets for a tenant environment.

    Reads the sealed-secrets.yaml and custom-resources/ directory in the
    tenant's config-repo.
    """
    try:
        import io
        import subprocess
        from ruamel.yaml import YAML

        from ..utils.environment import Environment

        # read_only=True: skip the legacy fetch+reset+checkout that would
        # otherwise destroy any uncommitted local work in the CSR.
        env = Environment(tenant, environment, read_only=True)
        yaml = YAML()
        secrets = []

        def _read_at_env(rel_path):
            try:
                return yaml.load(io.StringIO(env.read_at_env_branch(rel_path)))
            except Exception:
                return None

        # Read sealed-secrets.yaml at the env branch ref
        sealed_yaml = _read_at_env(env.sealed_secrets.relative_to(env.csr_path))
        if isinstance(sealed_yaml, list):
            for item in sealed_yaml:
                if isinstance(item, dict) and item.get("kind") == "SealedSecret":
                    secrets.append({
                        "name": item.get("metadata", {}).get("name"),
                        "namespace": item.get("metadata", {}).get("namespace"),
                        "source": "sealed-secrets.yaml",
                    })
        elif isinstance(sealed_yaml, dict) and sealed_yaml.get("kind") == "SealedSecret":
            secrets.append({
                "name": sealed_yaml.get("metadata", {}).get("name"),
                "namespace": sealed_yaml.get("metadata", {}).get("namespace"),
                "source": "sealed-secrets.yaml",
            })

        # List custom-resources/ entries on the env branch via git ls-tree
        custom_dir_rel = env.custom_resources_dir.relative_to(env.csr_path)
        try:
            files_out = subprocess.run(
                ["git", "-C", str(env.csr_path), "ls-tree", "--name-only",
                 f"origin/{env.env_branch}", f"{custom_dir_rel}/"],
                capture_output=True, text=True, check=False,
            )
            for line in filter(None, files_out.stdout.strip().split("\n")):
                fname = line.split("/")[-1]
                if not fname.startswith("sealed-") or not fname.endswith(".yaml"):
                    continue
                content = _read_at_env(line)
                if isinstance(content, dict) and content.get("kind") == "SealedSecret":
                    secrets.append({
                        "name": content.get("metadata", {}).get("name"),
                        "namespace": content.get("metadata", {}).get("namespace"),
                        "source": f"custom-resources/{fname}",
                    })
        except Exception:
            pass

        return {
            "tenant": tenant,
            "environment": environment,
            "branch_read": f"origin/{env.env_branch}",
            "csr_path": str(env.csr_path),
            "secrets": secrets,
            "count": len(secrets),
        }
    except Exception as e:
        return {"error": str(e)}


def secret_cert_host(
    tenant: str,
    environment: str,
    cert_path: str,
    key_path: str | None = None,
    hosts: list[str] | None = None,
) -> dict:
    """Create or update a TLS sealed secret from a certificate.
    Returns preview for user approval — does NOT execute directly.

    Args:
        tenant: Tenant directory name
        environment: Environment type (dev, test, stage, prod)
        cert_path: Path to certificate file (PEM or PKCS12)
        key_path: Path to private key file (required for PEM certs)
        hosts: Virtual hostnames for ingress (optional)
    """
    from pathlib import Path

    cert = Path(cert_path).expanduser()
    if not cert.is_file():
        return {"error": f"Certificate file not found: {cert_path}"}

    if key_path:
        key = Path(key_path).expanduser()
        if not key.is_file():
            return {"error": f"Key file not found: {key_path}"}

    # Read certificate info for the preview
    try:
        from cryptography.x509 import load_pem_x509_certificate, oid, DNSName

        cert_bytes = cert.read_bytes()
        x509 = load_pem_x509_certificate(cert_bytes)
        cn = x509.subject.get_attributes_for_oid(oid.NameOID.COMMON_NAME)
        common_name = cn[0].value if cn else "unknown"

        try:
            ext = x509.extensions.get_extension_for_oid(oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            san_names = ext.value.get_values_for_type(DNSName)
        except Exception:
            san_names = []
    except Exception:
        common_name = "unknown"
        san_names = []

    preview = {
        "description": f"Create TLS sealed secret for {tenant}/{environment}",
        "certificate": {
            "common_name": common_name,
            "san_names": san_names,
            "file": cert_path,
        },
        "actions": [
            f"Create sealed TLS secret from certificate (CN: {common_name})",
            "Update kustomization.yaml in custom-resources/",
            *([f"Create ingress for hosts: {', '.join(hosts)}"] if hosts else []),
            "Changes will be made to the config-repo (not pushed until MR)",
        ],
        "warning": "This will modify files in the config-repo and run kubeseal.",
    }

    # Capture for closure
    _tenant = tenant
    _environment = environment
    _cert_path = cert_path
    _key_path = key_path
    _hosts = hosts

    def _do_cert_host() -> dict:
        try:
            from ..utils.environment import Environment
            from ..secret.secrets import TlsSecret

            env = Environment.get_environment(
                tenant_dir=_tenant,
                environment_type=_environment,
                dry_run=False,
            )
            secret_obj = TlsSecret(env, cert_path=_cert_path, key_path=_key_path, hosts=_hosts)
            secret_obj.create()
            return {
                "status": "created",
                "tenant": _tenant,
                "environment": _environment,
                "cert_path": _cert_path,
            }
        except Exception as e:
            return {"error": str(e)}

    exec_id = _approval.register_pending(_do_cert_host, preview)

    return {
        "status": "awaiting_approval",
        "execution_id": exec_id,
        **preview,
    }


def secret_custom(
    tenant: str,
    environment: str,
    name: str,
    data: dict[str, str],
    namespace: str = "default",
    product: str | None = None,
) -> dict:
    """Create or update a custom sealed secret.
    Returns preview for user approval — does NOT execute directly.

    Args:
        tenant: Tenant directory name
        environment: Environment type (dev, test, stage, prod)
        name: Secret name
        data: Key-value pairs for the secret (e.g. {"username": "admin", "password": "..."})
        namespace: Kubernetes namespace (default: default)
        product: Product to mount the secret into
    """
    # Redact values in the preview
    redacted_data = {k: "***" if len(v) > 3 else v for k, v in data.items()}

    actions = [
        f"Create sealed secret '{name}' in namespace '{namespace}'",
        "Update kustomization.yaml in custom-resources/",
    ]
    if product:
        actions.append(f"Add mount patch in custom-patches.yaml for {product}")

    preview = {
        "description": f"Create custom sealed secret '{name}' for {tenant}/{environment}",
        "secret": {
            "name": name,
            "namespace": namespace,
            "keys": list(data.keys()),
            "values_preview": redacted_data,
        },
        "product": product,
        "actions": actions,
        "warning": "This will modify files in the config-repo and run kubeseal.",
    }

    # Capture for closure
    _tenant = tenant
    _environment = environment
    _name = name
    _data = data
    _namespace = namespace
    _product = product

    def _do_custom_secret() -> dict:
        try:
            from ..utils.environment import Environment
            from ..secret.secrets import CustomSecret

            env = Environment.get_environment(
                tenant_dir=_tenant,
                environment_type=_environment,
                dry_run=False,
            )
            secret_obj = CustomSecret(
                env,
                name=_name,
                data=_data,
                namespace=_namespace,
                product=_product,
            )
            secret_obj.create()
            return {
                "status": "created",
                "tenant": _tenant,
                "environment": _environment,
                "name": _name,
            }
        except Exception as e:
            return {"error": str(e)}

    exec_id = _approval.register_pending(_do_custom_secret, preview)

    return {
        "status": "awaiting_approval",
        "execution_id": exec_id,
        **preview,
    }


def secret_reconcile(tenant: str, environment: str) -> dict:
    """Compare sealed secrets between git and the live cluster.

    Returns a report of secrets that exist in git but not in the cluster
    and vice versa.
    """
    try:
        from ..utils.common import run_cmd

        # Get secrets from git (sealed-secrets.yaml + custom-resources/)
        git_result = secret_list(tenant, environment)
        if "error" in git_result:
            return git_result

        git_entries = git_result.get("secrets", [])
        git_secret_names = {s["name"] for s in git_entries if s.get("name")}
        git_namespaces = {s["namespace"] for s in git_entries if s.get("namespace")}

        # Query the cluster for each namespace the git side targets, then
        # union the results. There's no single tenant-level namespace — each
        # SealedSecret declares its own.
        cluster_secrets: set[str] = set()
        for ns in git_namespaces:
            ns_output = run_cmd(
                f"kubectl get secrets -n {ns} -o jsonpath='{{.items[*].metadata.name}}'",
                abort_on_error=False,
            )
            if ns_output and ns_output.strip():
                cluster_secrets.update(ns_output.strip().split())

        only_in_git = sorted(git_secret_names - cluster_secrets)
        only_in_cluster = sorted(cluster_secrets - git_secret_names)
        in_both = sorted(git_secret_names & cluster_secrets)

        return {
            "tenant": tenant,
            "environment": environment,
            "in_sync": len(in_both),
            "only_in_git": only_in_git,
            "only_in_cluster": only_in_cluster,
            "total_git": len(git_secret_names),
            "total_cluster": len(cluster_secrets),
        }
    except Exception as e:
        return {"error": str(e)}
