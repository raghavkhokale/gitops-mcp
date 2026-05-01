"""Artifact tools — download and upload S3 artifacts.

Wraps the beops Artifact class to provide MCP-compatible tool functions.
Upload is destructive and returns a preview for user approval.
"""

from __future__ import annotations

from . import _approval


def artifact_download(product: str, name: str, version: str, filename: str, profile: str | None = None) -> dict:
    """Download an artifact from S3 (ping-artifacts or pingbinarybucket).

    Args:
        product: Ping product type (e.g. pingfederate, pingaccess, pingdirectory)
        name: Artifact name (e.g. pf-config-archive)
        version: Artifact version (e.g. 11.3.0)
        filename: Exact filename to download
        profile: AWS config profile name (optional)
    """
    try:
        from ..artifact.artifact import Artifact
        from pathlib import Path

        obj = Artifact.get_artifact(profile)
        key = f"{product}/{name}/{version}/{filename}"

        # Verify the artifact exists
        if not obj._artifact_exists(key):
            # List available versions to help the user
            versions = obj.get_artifact_versions(prefix=f"{product}/{name}/")
            return {
                "error": f"Artifact not found: {key}",
                "available_files": versions[:20] if versions else [],
            }

        # Download to home directory
        download_path = Path.home() / filename
        obj.s3_client.download_file(obj.bucket_name, Key=key, Filename=str(download_path))

        return {
            "status": "downloaded",
            "key": key,
            "bucket": obj.bucket_name,
            "local_path": str(download_path),
        }
    except Exception as e:
        return {"error": str(e)}


def artifact_list(product: str | None = None, name: str | None = None, profile: str | None = None) -> dict:
    """List available artifacts in S3. Optionally filter by product and name."""
    try:
        from ..artifact.artifact import Artifact

        obj = Artifact.get_artifact(profile)

        if not product:
            products = sorted(obj.iter_bucket())
            return {"bucket": obj.bucket_name, "products": products}

        if not name:
            artifacts = sorted(obj.iter_bucket(prefix=f"{product}/"))
            return {"bucket": obj.bucket_name, "product": product, "artifacts": artifacts}

        versions = sorted(obj.get_artifact_versions(prefix=f"{product}/{name}/"))
        return {"bucket": obj.bucket_name, "product": product, "name": name, "files": versions}

    except Exception as e:
        return {"error": str(e)}


def artifact_upload(
    filepath: str,
    product: str | None = None,
    name: str | None = None,
    version: str | None = None,
    profile: str | None = None,
) -> dict:
    """Upload an artifact to S3. Returns preview for user approval — does NOT execute directly.

    Args:
        filepath: Local path to the artifact file
        product: Ping product type (optional if filename follows naming convention)
        name: Artifact name (optional if filename follows naming convention)
        version: Artifact version (optional if filename follows naming convention)
        profile: AWS config profile name (optional)
    """
    from pathlib import Path

    file_path = Path(filepath).expanduser()
    if not file_path.is_file():
        return {"error": f"File not found: {filepath}"}

    if product and name and version:
        key = f"{product}/{name}/{version}/{file_path.name}"
    else:
        # Try to infer from filename
        try:
            from ..artifact.artifact import Artifact
            obj = Artifact.get_artifact(profile)
            key = obj._get_key(file_path.name)
        except Exception:
            return {
                "error": "Cannot infer artifact path from filename. Provide --product, --name, and --version.",
            }

    preview = {
        "description": f"Upload {file_path.name} to S3",
        "s3_key": key,
        "local_file": str(file_path),
        "warning": "This will upload the file to the S3 artifact bucket.",
    }

    # Capture variables in closure
    _filepath = str(file_path)
    _key = key
    _profile = profile

    def _do_upload() -> dict:
        try:
            from ..artifact.artifact import Artifact

            obj = Artifact.get_artifact(_profile)
            obj.s3_client.upload_file(
                Filename=_filepath,
                Bucket=obj.bucket_name,
                Key=_key,
            )
            return {
                "status": "uploaded",
                "key": _key,
                "bucket": obj.bucket_name,
            }
        except Exception as e:
            return {"error": str(e)}

    exec_id = _approval.register_pending(_do_upload, preview)

    return {
        "status": "awaiting_approval",
        "execution_id": exec_id,
        **preview,
    }
