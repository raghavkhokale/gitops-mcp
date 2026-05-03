""" Getter/Setter for ssm params """
from base64 import b64decode
import boto3
from click import secho, Abort
from gitops_mcp.utils.common import easy_paginator

class SsmParameter:
    """ SSM Parameters """
    def __init__(self, ssm_client: boto3.client) -> None:
        self.client = ssm_client

    def get_parameter_by_name(self, name: str, default: str=None, decrypt: bool=True)-> str:
        """ Get a ssm parameter by name """
        try:
            response = self.client.get_parameter(Name=name, WithDecryption=decrypt)
            return SsmParameter.base64_decode(response['Parameter']['Value'])
        except (self.client.exceptions.ParameterNotFound, KeyError) as ex:
            if default:
                return default

            secho(f'Unable to fetch value for SSM parameter {name} and no default supplied')
            raise Abort() from ex

    def get_ssm_parameters_by_path(self, path: str, decrypt: bool=True, recursive: bool=True)-> tuple[str, str]:
        """ Get ssm parameters by path """
        results = easy_paginator(
            client=self.client,
            method='get_parameters_by_path',
            result_selector='Parameters',
            kwargs_dict={'Path': path, 'Recursive': recursive, 'WithDecryption': decrypt}
        )

        for result in results:
            yield (result['Name'], SsmParameter.base64_decode(result['Value']))

    def get_all_parameter_names(self)-> list[str]:
        """ Get all parameter names """
        response = easy_paginator(client=self.client, method='describe_parameters', result_selector='Parameters')
        return [res['Name'] for res in response]

    def put_ssm_parameter(self, name: str, value: str, param_type: str=None, tier: str=None)-> None:
        """ Update a ssm parameter """
        try:
            self.client.put_parameter(
                Name=name,
                Value=value,
                Overwrite= True,
                Type=param_type or 'String',
                Tier=tier or 'Standard'
            )

        except self.client.exceptions.ClientError as client_error:
            secho(f'A client error occurred while trying to put an SSM parameter: {client_error}')
            raise Abort() from client_error
        except Exception as unknown_error:
            secho(f'An unknown error occurred while trying to put an SSM parameter: {unknown_error}')
            raise Abort() from unknown_error

    @staticmethod
    def base64_decode(value: str)-> str:
        """ If value is base64 encoded, then return a decoded value, otherwise pass value as it is """
        try:
            return b64decode(value).decode("utf-8")
        except Exception:
            return value

    @staticmethod
    def print_param(name: str, value: str)-> None:
        """ Print ssm param """
        secho('*' * len(name) + f'\n{name}\n' + '*' * len(name), fg='yellow')
        secho(value + '\n', fg='cyan')
