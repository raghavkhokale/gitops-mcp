"""" AWS config profile """
from pathlib import Path
from configparser import ConfigParser, MissingSectionHeaderError, ParsingError
from iterfzf import iterfzf
from click import secho, Abort
from gitops_mcp.utils.common import get_environment_types

class AwsProfile:
    """ AWS config profile """
    def __init__(self, profile_name: str = None, debug: bool = False):
        self.debug = debug
        self.aws_config = AwsConfigParser()
        self.profile_name = self._get_profile_name(profile_name)

        # Pull from aws config
        self.aws_region = self.aws_config.get(self.profile_name, "region")
        self.source_profile = self.aws_config.get(self.profile_name, "source_profile")
        self.role_arn = self.aws_config.get(self.profile_name, "role_arn")

        # Parse metadata
        self.role_name = self.role_arn.split('/')[-1] if self.role_arn else ""
        self.aws_account_id = self.role_arn.split(':')[4] if self.role_arn else ""
        self.p1as_region = self.source_profile.split('-', 1)[0] if self.source_profile else ""
        self.stage = self.source_profile.split('-', 1)[1] if "-" in self.source_profile else ""
        self.environment_type = "customer-hub" if "customer-hub" in self.profile_name else self.profile_name.split("-")[0]
        self.customer_name = self.profile_name.split("@")[0][len(self.environment_type)+1:]

    def __str__(self) -> str:
        """ String representation of the AWS profile """
        return self.profile_name

    def _get_profile_name(self, profile_name: str) -> str:
        """ Get the profile name, either from the provided name or by selecting from available profiles """
        all_profiles = self.aws_config.list_profiles()
        if profile_name and profile_name in all_profiles:
            return profile_name

        return iterfzf(all_profiles, prompt="Select the customer AWS profile: ")

    @staticmethod
    def get_profiles(dns_name: str = None, p1as_regions: list[str] = None, environments: list[str] = None) -> set[str]:
        """ Get AWS profiles, optionally filtered by customer DNS name, P1AS regions, and environments."""

        all_profiles = AwsConfigParser().list_profiles()

        def match(profile: str) -> bool:
            dns_match = dns_name == AwsProfile.get_dns_name(profile) if dns_name else True
            region_match = profile.split('@')[-1] in p1as_regions if p1as_regions else True
            env_match =  any(env in profile.split('@')[0] for env in environments) if environments else True
            return dns_match and region_match and env_match

        return set(sorted((p for p in all_profiles if match(p))))

    @staticmethod
    def get_p1as_regions(customer_name: str) -> set[str]:
        """ Get P1AS regions for a customer """
        return {p.split('@')[1] for p in AwsProfile.get_profiles(customer_name)}

    @staticmethod
    def get_environments(customer_name: str, p1as_region: str) -> set[str]:
        """ Get environments for a customer in a specific P1AS region """
        profiles = AwsProfile.get_profiles(customer_name)
        envs = {p.split('-')[0] for p in profiles if p.split('@')[1] == p1as_region and p.split('-')[0] != 'customer-hub'}
        return {'customer-hub' if e == 'customer' else e for e in envs}

    @staticmethod
    def get_dns_name(profile_name: str) -> str:
        """ Extract the customer dns name from the profile name """
        part = profile_name.split('@')[0]
        envs = [env for env in get_environment_types() if env in part]
        return part.replace(f"{envs[0]}-", "") if envs else part

class AwsConfigParser:
    """ Parses the AWS config file to extract profiles and their configurations """
    def __init__(self, config_filepath: Path = Path.home() / ".aws/config"):
        self.config = ConfigParser()
        try:
            self.config.read(config_filepath)
        except FileNotFoundError as err:
            secho(f"❌ Error: AWS config file not found at: {config_filepath}", fg="red")
            raise Abort() from err
        except (MissingSectionHeaderError, ParsingError) as err:
            secho(f"❌ Error: Syntax error in AWS config file: {config_filepath}", fg="red")
            raise Abort() from err

        self.profiles = {
            section.replace("profile ", "", 1): dict(self.config[section])
            for section in self.config.sections()
            if section.startswith("profile ")
        }

    def get(self, profile: str, key: str) -> str:
        """" Get a specific key from the aws profile """
        return self.profiles.get(profile, {}).get(key, "")

    def list_profiles(self) -> set[str]:
        """" Get all AWS profiles from the aws config file """
        return set(self.profiles.keys())
