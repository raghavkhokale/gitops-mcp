""" Customer version """
from json import loads
from tabulate import tabulate
from requests import get, RequestException
from click import echo
from gitops_mcp.utils.common import get_config

class Version:
    """ EKS and Beluga versions for customer environments """
    def __init__(self, customer_name: str, p1as_region: str, environment_types: list[str]=None)-> None:
        self.customer_name: str = customer_name
        self.p1as_region: str = p1as_region
        self._metadata: dict = self.get_metadata(environment_types=environment_types or get_config('EnvironmentTypes'))
        self.environment_types: list[str] = list(self.metadata.keys())

    @property
    def metadata(self) -> dict[str: dict]:
        """ Get customer environment(s) metadata """
        return self._metadata

    def get_metadata(self, environment_types: list)-> dict:
        """" Get metadata for a customer environment """
        metadata = {}
        for env in environment_types:
            url = f'https://metadata.{self.customer_name}.{self.p1as_region}.ping.cloud' if env == "customer-hub" \
                else f'https://metadata.{env}-{self.customer_name}.{self.p1as_region}.ping.cloud'

            try:
                response = get(url, timeout=3)
                metadata[env] = loads(response.content)
            except RequestException:
                continue

        return metadata

    def get_versions(self, component: str, environment_types: list[str]=None)-> list[str]:
        """ Get component versions for given environments """
        environments = environment_types or self.environment_types
        versions = []
        for env in environments:
            versions.append(self.metadata[env]['version'][component]['version'] if component in self.metadata[env]['version'] else None)

        return versions

    def get_component_names(self)-> list[str]:
        """ Get all component names """
        components: set[str] = set()
        for value in self.metadata.values():
            components.update(value['version'].keys())

        return sorted(components)

    def get_data(self, is_all: bool=False)-> list:
        """ Get formated componnent versions """
        data: list = []
        components = self.get_component_names() if is_all else ['k8s', 'ping-cloud-base']
        for comp in components:
            data.append([comp, *self.get_versions(comp)])

        return data

    def print_versions(self)-> None:
        """ Print component versions in a table format """
        echo(tabulate(tabular_data=self.get_data(), headers=['', *self.metadata.keys()], tablefmt='mixed_grid'))
