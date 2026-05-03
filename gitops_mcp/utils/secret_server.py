from getpass import getuser
from requests import post, get
from click import secho, prompt, Abort

class SecretServer:
    """Get secrets from a secret server."""

    def __init__(self):
        self.timeout: int = 30
        self.base_url: str = "https://pingidentity.secretservercloud.com"
        self.token: str = self._get_access_token()

    def _get_access_token(self) -> str:
        """Get an access token from the secret server."""

        url = f"{self.base_url}/oauth2/token"
        headers = {"Content-Type": "application/x-www-form-urlencoded"}

        username: str = f"CORP\\{getuser()}"
        password: str = prompt("\n🔐 Secret server password", hide_input=True)
        data: dict = {"grant_type": "password", "username": username, "password": password}

        response = post(url, headers=headers, data=data, timeout=self.timeout)
        if response.status_code != 200:
            secho(f"Error: Failed to get access token: {response.status_code} - {response.text}", fg='red')
            raise Abort()

        return response.json().get("access_token")

    def get_secret(self, secret_id: str) -> dict:
        """ Retrieve a secret from the secret server by its ID."""

        url = f"{self.base_url}/api/v1/secrets/{secret_id}"
        headers = {"Authorization": f"Bearer {self.token}", "content-type": "application/json"}

        resp = get(url, headers=headers, timeout=self.timeout)

        if resp.status_code not in (200, 304):
            secho(f"Error: Failed to retrieve secret: {resp.status_code} - {resp.text}", fg='red')
            raise Abort()

        return resp.json()
