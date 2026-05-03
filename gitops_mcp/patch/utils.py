from pathlib import Path
from packaging.version import Version, InvalidVersion
from iterfzf import iterfzf
from click import secho, Abort
from gitops_mcp.utils.common import read_yaml, get_config, PACKAGE_DIR

def get_patch_file(patch_filepath: Path, patch_type: str, platform_version: str=None)-> Path:
    """" Get custom patch file """

    # If the patch file is provided in the cmdline and it exists, then return it
    if patch_filepath and patch_filepath.is_absolute() and patch_filepath.exists():
        return patch_filepath

    # Otherwise, select a patch file from gitops_mcp/patches/ dir
    if patches := get_patches(patch_type, platform_version=platform_version):
        selected_patch = iterfzf(patches)
        return (PACKAGE_DIR / get_config('TemplatesDir', key='patches')).joinpath(selected_patch)

    secho(f"\nError: No patches found for type {patch_type!r} and platform version {platform_version!r}", fg='red')
    raise Abort()

def get_patches(patch_type: str, platform_version: str = None) -> list[str]:
    """List patches from gitops_mcp/patches/ dir"""

    patches_dir = PACKAGE_DIR / get_config('TemplatesDir', key='patches')
    patches = [f.name for f in patches_dir.glob(f"*-{patch_type}-patch*")]

    # Filter patches by platform version
    if platform_version:
        patches = [p for p in patches if is_compatible(p, platform_version)]

    return sorted(patches)

def is_compatible(patch_name: str, platform_version: str) -> bool:
    """Check if the patch is compatible with the platform version."""

    try:
        platform_version = Version(platform_version)
        patch_version = Version(Path(patch_name).stem.split('-')[-1].replace("v", ""))
        return patch_version.base_version in platform_version.base_version
    except InvalidVersion:
        return True         # If the patch version is not mentioned in the patch filename, then assume it's compatible

def get_patch_key_values(patch_filepath: Path) -> tuple[str, list[str]]:
    """Extract key and values from patch YAML file"""

    patch_yaml = read_yaml(patch_filepath)

    # Check if the patch YAML file is empty or invalid
    if not patch_yaml:
        secho(f"Error: The patch YAML file {patch_filepath} is empty or invalid", fg='red')
        raise Abort()

    # Check if the patch YAML file contains a single root key
    if len(patch_yaml) != 1:
        secho(f"Error: The patch YAML file {patch_filepath} must contain a single root key", fg='red')
        raise Abort()

    # Extract the root key and its values
    key, values = next(iter(patch_yaml.items()))

    # Check if values are a list
    if not isinstance(values, list):
        secho(f"Error: The root key {key!r} in {patch_filepath} must have a list of values", fg='red')
        raise Abort()

    return key, values
