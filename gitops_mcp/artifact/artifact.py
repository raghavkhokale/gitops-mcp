""" S3 Artifact """
from pathlib import Path
from boto3 import client
from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import ClientError
from click import Abort, echo, secho, confirm, style, prompt
from gitops_mcp.utils.common import easy_paginator, get_config, ClickPathWithTilde
from gitops_mcp.utils.profile import AwsProfile
from gitops_mcp.utils.aws_session import AwsSession

class Artifact:
    """ S3 Artifact """
    def __init__(self, s3_client: client, bucket_name: str):
        self.s3_client = s3_client
        self.bucket_name: str = bucket_name

    @classmethod
    def get_artifact(cls, profile: str):
        """ Get Artifact object """
        roles = get_config('RoleTypes')
        aws_profile = AwsProfile(profile)
        # Profile must be either customer-hub-<customer_name> or csg-beluga-super-admin
        if not aws_profile.profile_name.startswith('customer-hub') and aws_profile.role_name != roles['csg_admin']:
            secho(f"Error: Invalid aws profile '{aws_profile.profile_name}'!", fg='bright_red')
            secho("Select 'csg-beluga-super-admin' profile for public artifact and for private artifact choose 'customer-hub-<customer-name>' profile.", fg='yellow')
            raise Abort()

        session = AwsSession(profile=aws_profile, assume_role=roles['platform'] if aws_profile.profile_name.startswith('customer-hub') else None)
        s3_client = session.client('s3')
        bucket_name = get_config('ArtifactBucket', key='csg-beluga') if session.role_name == roles['csg_admin'] else cls._get_pingbinarybucket_name(s3_client)
        return cls(s3_client=s3_client, bucket_name=bucket_name)

    @classmethod
    def _get_pingbinarybucket_name(cls, s3_client)-> str:
        """ Get pingbinarybucket name in customer-hub account """
        bucket_name = get_config('ArtifactBucket', key='customer-hub')
        response = s3_client.list_buckets()

        for bucket in response['Buckets']:
            if bucket_name in bucket['Name']:
                return bucket['Name']

        secho(f'{bucket_name} not found in the customer environment account!', fg='bright_red')
        secho("Check aws account id of the customer's customer-hub environment is correctly defined in the profile.", fg='yellow')
        raise Abort()

    def _artifact_exists(self, key: str)-> bool:
        """ Check if artifact already exists """
        try:
            self.s3_client.head_object(Bucket=self.bucket_name, Key=key)
            return True
        except ClientError:
            return False

    def _get_key(self, filename: str)-> str:
        """ Get artifact path """

        product = get_config('ProductTypes', value=filename.split('-')[0])
        name = filename[:[c.isdigit() for c in filename].index(True)-1]
        version = filename[len(name)+1: filename.index('-', len(name)+1)]
        dirname = f'{product}/{name}/{version}'
        return f'{dirname}/{filename}'

    def iter_bucket(self, prefix: str='')-> list[str]:
        """ Iterate over bucket directories """
        response = easy_paginator(
            client=self.s3_client, method='list_objects_v2', result_selector='CommonPrefixes',
            kwargs_dict={'Bucket': self.bucket_name, 'Prefix': prefix, 'Delimiter': '/'}
        )

        return [res.get('Prefix').split('/')[prefix.count('/')] for res in response]

    def get_artifact_versions(self, prefix: str)-> list[str]:
        """ Get all versions for an artifact from S3 bucket """
        response = easy_paginator(
            client=self.s3_client, method='list_objects_v2', result_selector='Contents',
            kwargs_dict={'Bucket': self.bucket_name, 'Prefix': prefix}
        )
        return [res['Key'].split('/')[-1] for res in response if not res['Key'].endswith('/')]

    def download_artifact(self, key: str)-> None:
        """ Download an artifact """
        filename = key.split('/')[-1]
        download_dir = prompt(text=f"\nDownload the artifact {style(filename, fg='green')}", default=Path.home(), type=ClickPathWithTilde(exists=True, path_type=Path))
        download_path = f'{Path(download_dir).expanduser()}/{filename}'
        self.s3_client.download_file(self.bucket_name, Key=key, Filename=download_path)
        echo(f"The artifact is downloaded at: {style(download_path, fg='green')}")

    def upload_artifact(self, file: Path, name: str=None, version: str=None, product: str=None)-> None:
        """ Upload artifact into the bucket """
        key = f'{product}/{name}/{version}/{file.name}' if all((product, name, version)) else self._get_key(filename=file.name)
        key_uri = f"s3://{self.bucket_name}/{key}"
        try:
            if confirm(text=f"\nUpload the artifact at {style(key_uri, fg='green')}", abort=True):
                # If artifact already exists, then ask user to override or abort
                if self._artifact_exists(key) and not confirm(text=style('The artifact already exist, override?', fg='red'), abort=True):
                    raise Abort()

                self.s3_client.upload_file(Filename=file, Bucket=self.bucket_name, Key=key)
                echo(f"The artifact is uploaded at: {style(key_uri, fg='green')}")
        except (ClientError, S3UploadFailedError) as error:
            secho(error, fg='bright_red')
