from getpass import getuser
from urllib.parse import quote
from requests import get, post, put, patch, Response, exceptions
from iterfzf import iterfzf
from click import echo, secho, style, Abort
from gitops_mcp.utils.secret_server import SecretServer

class PingOne:
    """ PingOne class to interact with P14C """

    # All the available environments (GA and Non-GA) in PingOne
    env_names: list[str] = [
        "GA-CAP-US1", "GA-CAP-US2", "GA-CAP-EU1", "GA-CAP-EU2", "GA-CAP-AU1", "GA-CAP-AU2", "GA-CAP-SG1", "GA-CAP-CA1",
        "FIELD-CAP-US1", "PREVIEW-CAP-EU1", "PREVIEW-CAP"
    ]

    def __init__(self, env_name: str):

        self.env_name: str = env_name
        self.secret_id: int = 986 if env_name.startswith("GA-CAP-") else 13251
        self.auth_url: str = "https://auth.pingone.com"
        self.api_url: str = "https://api.pingone.com/v1"

        self.token: str = self._get_pingone_access_token()
        self.auth_header: dict = {"Authorization": f"Bearer {self.token}"}

        self.environments: dict[str, str] = self._get_environments()
        self.env_id: str = self._get_environment_id(env_name)
        self.populations: dict[str, dict] = self._get_populations()

    def _get_pingone_credentials(self)-> tuple[str, str, str]:
        """ Get PingOne credentials from Secret Server. """

        response = SecretServer().get_secret(self.secret_id)
        items = response.get("items", [])
        if not items or len(items) < 3:
            secho("Invalid PingOne credentials format received from Secret Server.")
            raise Abort()

        # Extract Client ID, Client Secret, and Environment from the Server server response
        creds = dict.fromkeys(["Client ID", "Client Secret", "Environment"])
        for field in creds:
            value = next((item.get("itemValue") for item in items if item.get("fieldName") == field), None)
            if not value:
                secho(f"Error: The value {value!r} for the field {field!r} not found in Secret Server!", fg='red')
                raise Abort()

            creds[field] = value

        return (creds["Client ID"], creds["Client Secret"], creds["Environment"])

    def _get_pingone_access_token(self)-> str:
        """ Get PingOne API access token """

        # Get the PingOne credentials from Secret Server
        client_id, client_secret, env_id = self._get_pingone_credentials()

        url = f"{self.auth_url}/{env_id}/as/token"
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        data = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}

        response = post(url=url, headers=headers, data=data, timeout=10)
        return self._get_data(response, "access_token")

    def _get_data(self, response: Response, key: str)-> list[dict]:
        """ Get data from the response JSON. """

        try:
            response.raise_for_status()
            res_json = response.json()
            data = res_json.get("access_token") if key == "access_token" else res_json.get("_embedded", {}).get(key, [])

            if not data:
                raise ValueError(f"'{key}' not found in {self.env_name!r}\nResponse: {res_json}")

            return data

        except exceptions.HTTPError as http_err:
            secho(f"❌ HTTP error while retrieving {key!r} from {self.env_name!r}: {http_err}", fg='red')
        except ValueError as val_err:
            secho(f"❌ Data error: {val_err}", fg='red')
        except exceptions.RequestException as req_err:
            secho(f"❌ Request failed (network, DNS, timeout, etc): {req_err}", fg='red')
        except Exception as e:
            secho(f"❌ Unexpected error: {e}", fg='red')

        raise Abort()

    def _get_environments(self)-> dict[str, str]:
        """ Get all the environments in PingOne """

        response = get(url=f"{self.api_url}/environments", headers=self.auth_header, timeout=10)
        environments = self._get_data(response, "environments")
        return {env.get("name"): env.get("id") for env in environments}

    def _get_environment_id(self, env_name: str)-> str:
        """ Get environment ID by name. """

        if env_name not in self.environments:
            secho(f"Error: Environment {env_name!r} not found in PingOne environments.", fg='red')
            secho(f"Available environments: {', '.join(self.environments.keys())}", fg='yellow')
            raise Abort()

        return self.environments[env_name]

    def _get_populations(self)-> dict[str, dict]:
        """ Get all populations in a P1AS region. """

        url = f"{self.api_url}/environments/{self.env_id}/populations"
        response = get(url=url, headers=self.auth_header, timeout=30)
        populations = self._get_data(response, "populations")

        # Filter out Default, Platform, GA_CAP_*, and test populations
        prefix = ["Default", "Platform", "GA_", "deleted-", "temp-", "trial-", "c-", "20191104"]

        filtered = {
            name: {"id": _id, "customer": customer} for pop in populations
            if pop and (name := pop.get("name")) and (_id := pop.get("id")) and (customer := pop.get("description"))
            and not any(name.startswith(p) for p in prefix)
        }

        return dict(sorted(filtered.items()))

    def _get_user_prefix(self) -> str | tuple[str]:
        """ Get user prefix based on the environment name. """

        # Split the environment name to get stage and region (e.g., GA-CAP-US1, PREVIEW-CAP)
        parts = self.env_name.split('-')
        stage, region = (parts[0].lower(), parts[2].lower()) if len(parts) == 3 else (parts[0].lower(), "us1")

        # Handle field and preview user suffix (e.g., _field_us1_user, _field_us_user)
        if stage in ["field", "preview"]:
            return (f"_{stage}_{region}_user", f"_{stage}_{region[:-1]}_user")

        # Handle GA user suffix (e.g., _ga_us1_user, _ga_eu1_user)
        return f"_{stage}_{region}_user"

    def _select_user(self, username: str=None)-> dict:
        """ Select user to set population. """

        # If username is provided, use it to get the user, otherwise use the email to get the user
        email = f"{getuser()}@pingidentity.com"
        users = self.get_user(username=username) if username else self.get_user(email=email)

        # Return the user that matches the username suffix based on the environment name
        user_suffix = self._get_user_prefix()
        if user := next((u for u in users if user_suffix and u.get("username", "").endswith(user_suffix)), None):
            return user

        # If no username matches the suffix, prompt the user to select one
        selected_user = iterfzf([u.get("username") for u in users], prompt=f'[{self.env_name}] Select user: ')
        return next((u for u in users if u.get("username") == selected_user), None)

    def _select_population(self, population: str=None, current_population: str=None) -> str:
        """ Select population from the available populations in a PingOne env. """

        # If population is provided and if it exists in PingOne environment, then return it
        if population in self.populations:
            return population

        # Otherwise, prompt the user to select a population from a list of available populations in the PingOne environment
        prompt_msg = f"[{self.env_name}] Select population {style(f'[current: {current_population}]', fg='cyan')}: "
        return iterfzf(sorted(self.populations.keys()), prompt=prompt_msg)

    def _set_population(self, user_id: str, population_id: str) -> None:
        """ Set user population in a PingOne environment. """

        url = f"{self.api_url}/environments/{self.env_id}/users/{user_id}/population"
        response = put(url, headers=self.auth_header, json={"id": population_id}, timeout=30)
        response.raise_for_status()
        if response.json().get("id") != population_id:
            raise ValueError("Population ID mismatch in response.")

    def _set_customer_id(self, user_id: str, customer_id: str) -> None:
        """ Set customer Id for a user in a PingOne environment. """

        url = f"{self.api_url}/environments/{self.env_id}/users/{user_id}"
        response = patch(url, headers=self.auth_header, json={"customers": customer_id}, timeout=30)
        response.raise_for_status()
        if response.json().get("customers") != customer_id:
            raise ValueError("Customer ID mismatch in response.")

        return response

    def get_user(self, email: str=None, username: str=None)-> list[dict]:
        """ Get user by email or username. """

        query = "(enabled eq true)"
        if email:
            query = quote(f'({query} and (email eq "{email}"))', safe='()= "')
        elif username:
            query = quote(f'({query} and (username eq "{username}"))', safe='()= "')
        else:
            secho("Error: Either 'email' or 'username' must be provided to get user.", fg='red')
            raise Abort()

        url = f"{self.api_url}/environments/{self.env_id}/users?filter={query}"
        response = get(url=url, headers=self.auth_header, timeout=30)
        return self._get_data(response, "users")

    def get_population_name(self, key: str, value: str)-> str:
        """ Get population name by population id or customer id. """
        return next((name for name, val in self.populations.items() if val.get(key) == value), None)

    def update_user_population(self, username: str=None, population: str=None) -> None:
        """Update user population."""

        user = self._select_user(username=username)
        current_population = self.get_population_name(key="id", value=user.get("population", {}).get("id"))
        selected_population = self._select_population(population=population, current_population=current_population)

        try:
            # Update population and customer ID for the user
            self._set_population(user_id=user.get("id"), population_id=self.populations[selected_population]["id"])
            self._set_customer_id(user_id=user.get("id"), customer_id=self.populations[selected_population]["customer"])
            echo(f"\n✅ Population is updated to {style(selected_population, fg='green', bold=True)} for {style(user.get('username'), fg='green')} in {self.env_name}\n")

        except (exceptions.HTTPError, ValueError) as err:
            secho(f"❌ Failed to update population for {user.get('username')!r} in {self.env_name!r}: {err}", fg="red")
            raise Abort() from err
        except exceptions.RequestException as err:
            secho(f"❌ Network or connection error while updating population for {user.get('username')!r} in {self.env_name!r}: {err}", fg="red")
            raise Abort() from err
