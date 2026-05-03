""" CMDB (state-tracker) DynamoDB utility class for fetching tenant data """

from json import loads, JSONDecodeError
from boto3.dynamodb.types import TypeDeserializer
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.ssm.ssm_param import SsmParameter
from gitops_mcp.utils.common import easy_paginator

class DynamoDB:
    """ DynamoDB utility class for fetching tenant data """

    def __init__(self, session: AwsSession=None, table_name: str=None):
        self.session = session or AwsSession()
        self.table_name = table_name or SsmParameter(self.session.client("ssm")).get_parameter_by_name("/pcpt/state-tracker/table/name")
        self.dynamodb = self.session.client('dynamodb')

    def get_tenant_by_id(self, tenant_id: str) -> list[dict]:
        """ Get a tenant by ID from the CMDB DynamoDB table. """

        # Use easy_paginator to fetch tenant environments using tenant_id
        items = easy_paginator(
            client=self.dynamodb,
            method="scan",
            result_selector="Items",
            kwargs_dict={
                "TableName": self.table_name,
                "FilterExpression": "tenant_id = :tenant_id AND #state = :state AND begins_with(environment_id, :environment_id)",
                "ExpressionAttributeNames": {"#state": "state"},
                "ExpressionAttributeValues": {":tenant_id": {"S": tenant_id}, ":state": {"S": "available"}, ":environment_id": {"S": "$root#"}}
            }
        )

        # Deserialize the items from DynamoDB format to plain Python dicts
        return [self._deserialize_item(item) for item in items]

    def get_tenant_by_dnsname(self, tenant_dnsname: str) -> list[dict]:
        """ Get a tenant by DNS name from the CMDB DynamoDB table. """

        # Use easy_paginator to fetch tenant environments using tenant_dns_safe_name
        items = easy_paginator(
            client=self.dynamodb,
            method="scan",
            result_selector="Items",
            kwargs_dict={
                "TableName": self.table_name,
                "FilterExpression": "tenant_dns_safe_name = :dnsname AND #state = :state AND begins_with(environment_id, :environment_id)",
                "ExpressionAttributeNames": {"#state": "state"},
                "ExpressionAttributeValues": {":dnsname": {"S": tenant_dnsname}, ":state": {"S": "available"}, ":environment_id": {"S": "$root#"}}
            }
        )

        # Deserialize the items from DynamoDB format to plain Python dicts
        return [self._deserialize_item(item) for item in items]

    def get_tenants(self) -> list[dict]:
        """ Get all tenants from the CMDB DynamoDB table. """

        # Use easy_paginator to fetch all items from the CMDB table with a filter for environment_id
        items = easy_paginator(
            client=self.dynamodb,
            method="scan",
            result_selector="Items",
            kwargs_dict={
                "TableName": self.table_name,
                "FilterExpression": 'contains(environment_id, :id)',
                "ExpressionAttributeValues": {':id': {'S': 'root#tenant-hub'}}
            }
        )

        # Deserialize the items from DynamoDB format to plain Python dicts
        return [self._deserialize_item(item) for item in items]

    def _deserialize_item(self, item: dict) -> dict:
        """ Convert a DynamoDB item from attribute format to dict """

        deserializer = TypeDeserializer()
        deserialized = {k: deserializer.deserialize(v) for k, v in item.items()}

        # Parse the config string as JSON
        config = deserialized.get("config")

        # If config key doesn't exist, initialize it as an empty dict
        if config is None:
            deserialized["config"] = {}
        # If config is a str, convert it to a dict
        elif isinstance(config, str):
            try:
                deserialized["config"] = loads(config)
            except JSONDecodeError:
                deserialized["config"] = {}

        return deserialized
