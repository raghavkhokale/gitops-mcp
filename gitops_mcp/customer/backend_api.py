""" Backend API for customer query """
from requests import get, exceptions
from aws_requests_auth.aws_auth import AWSRequestsAuth
from click import secho, Abort
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.ssm.ssm_param import SsmParameter

class BackendAPI:
    """ Backend API for customer query """

    def __init__(self, session: AwsSession):
        self.session = session or AwsSession()
        self.ssm_param = SsmParameter(ssm_client=self.session.client("ssm"))
        self.api_hostname =  self.ssm_param.get_parameter_by_name(name="/pcpt/backend-api/hostname/current")
        self.api_waf_key = self.ssm_param.get_parameter_by_name(name="/pcpt/backend-api/secret/key")

        self.headers = {"x-bypass-secret": self.api_waf_key}
        self.url: str = f"https://{self.api_hostname}/v1"
        self.aws_region = self._execute(url=f"{self.url}/public/config", key="aws_region")

        self.auth = AWSRequestsAuth(self.session.access_key, self.session.secret_key, self.api_hostname, self.aws_region, 'execute-api', self.session.session_token)

    def _execute(self, url: str, key: str=None) -> str|dict:
        """ Execute a request to the backend API """

        # Fix for self.aws_region not using auth and needed to be called before auth is set
        auth = self.auth if hasattr(self, "auth") else None
        try:
            response = get(url=url, headers=self.headers, timeout=30, auth=auth)
            response.raise_for_status()

            # If key is provided, return the specific value, otherwise return the full response
            res_json = response.json()
            return res_json.get(key) if key else res_json

        except exceptions.HTTPError as http_err:
            secho(f"❌ HTTP error while fetching data from {url!r}: {http_err}", fg='red')
        except exceptions.RequestException as req_err:
            secho(f"❌ Request failed (network, DNS, timeout, etc): {req_err}", fg='red')
        except Exception as e:
            secho(f"❌ Unexpected error: {e}", fg='red')

        raise Abort()

    def get_customers(self, dnsname: str=None)-> list[dict]:
        """ Get all customers optionally filter by dnsname """

        # This method should be implemented to fetch and list all customers once the permissoins are fixed by SRE
        customers = self._execute(url=f"{self.url}/customers")

        # If a customer dnsname is provided, return that customer
        if dnsname:
            return [c for c in customers.get("customers", []) if c.get("customer_dns_safe_name") == dnsname]

        return customers.get("customers", [])

    def get_environments(self, dnsname: str, environments: list[str]=None)-> dict:
        """ Get a customer's environments """

        response = self._execute(url=f"{self.url}/customers/dnsname/{dnsname}")

        # Filter out inactive environment accounts from the response
        response['accounts'] = [acc for acc in response.get('accounts', []) if acc.get("account_state") == "available"]

        # If environment is provided, filter the accounts by given environments
        if environments:
            response['accounts'] = [acc for acc in response['accounts'] if acc.get('environment_type') in environments]

        return response
