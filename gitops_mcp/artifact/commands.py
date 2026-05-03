""" Misc module """
from pathlib import Path
import click
from iterfzf import iterfzf
from gitops_mcp.artifact.artifact import Artifact
from gitops_mcp.utils.common import get_config

@click.group()
def artifact():
    """ Upload or download artifacts from/into ping-artifacts or pingbinarybucket """

@artifact.command()
@click.option('-p', '--profile', help='AWS config profile name')
def download(profile):
    """ Download an artifact from ping-artifacts or pingbinarybucket """

    obj = Artifact.get_artifact(profile)
    products = sorted(obj.iter_bucket())
    if not products:
        click.secho(f"Error: No artifacts found under 'S3://{obj.bucket_name}/'!", fg="red")
        raise click.Abort()

    product = iterfzf(products)
    artifacts = sorted(obj.iter_bucket(prefix=f'{product}/'))
    if not artifacts:
        click.secho(f"Error: No artifacts found under 'S3://{obj.bucket_name}/{product}/'!", fg="red")
        raise click.Abort()

    artifact_name = iterfzf(artifacts)
    versions = sorted(obj.get_artifact_versions(prefix=f'{product}/{artifact_name}/'))
    if not versions:
        click.secho(f"Error: No artifacts found under 'S3://{obj.bucket_name}/{product}/{artifact_name}/'!", fg="red")
        raise click.Abort()

    filename = iterfzf(versions)
    try:
        version = filename[len(artifact_name)+1: filename.index('-', len(artifact_name)+1)]
    except ValueError as exc:
        click.secho(f"Error: Unable to extract version from '{filename}'. Unexpected format?", fg='red')
        raise click.Abort() from exc

    obj.download_artifact(key=f'{product}/{artifact_name}/{version}/{filename}')


@artifact.command()
@click.option('-f', '--file', help='Artifact file to upload', required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option('-n', '--name', help='Artifact name')
@click.option('-v', '--version', help='Artifact version')
@click.option('-s', '--product', help='Ping product', type=click.Choice(get_config('ProductTypes').keys()))
@click.option('-p', '--profile', help='AWS config profile name')
def upload(file, name, version, product, profile):
    """ Upload an artifact into ping-artifacts or pingbinarybucket """

    # Verify the artifact filename follow the standard naming convention
    if not file.name.startswith(('pf-', 'pa-', 'pd-')) and not all((name, version, product)):
        click.secho("Error: The artifact filename doesn't follow standard naming convention, so you need to provide the values for the parameters '--artifact, --version, --product'.", fg='bright_red')
        raise click.Abort()

    obj = Artifact.get_artifact(profile)
    obj.upload_artifact(file, name, version, product)
