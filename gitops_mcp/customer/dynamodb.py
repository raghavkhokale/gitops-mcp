""" CMDB (state-tracker) DynamoDB utility class for fetching customer data """

from json import loads, JSONDecodeError
from boto3.dynamodb.types import TypeDeserializer
from gitops_mcp.utils.aws_session import AwsSession
from gitops_mcp.ssm.ssm_param import SsmParameter
from gitops_mcp.utils.common import easy_paginator

class DynamoDB:
    """ DynamoDB utility class for fetching customer data """

    def __init__(self, session: AwsSession=None, table_name: str=None):
        self.session = session or AwsSession()
        self.table_name = table_name or SsmParameter(self.session.client("ssm")).get_parameter_by_name("/pcpt/state-tracker/table/name")
        self.dynamodb = self.session.client('dynamodb')

    def get_customer_by_id(self, customer_id: str) -> list[dict]:
        """ Get a customer by ID from the CMDB DynamoDB table. """

        # Use easy_paginator to fetch customer environments using customer_id
        items = easy_paginator(
            client=self.dynamodb,
            method="scan",
            result_selector="Items",
            kwargs_dict={
                "TableName": self.table_name,
                "FilterExpression": "customer_id = :customer_id AND #state = :state AND begins_with(environment_id, :environment_id)",
                "ExpressionAttributeNames": {"#state": "state"},
                "ExpressionAttributeValues": {":customer_id": {"S": customer_id}, ":state": {"S": "available"}, ":environment_id": {"S": "$root#"}}
            }
        )

        # Deserialize the items from DynamoDB format to plain Python dicts
        return [self._deserialize_item(item) for item in items]

    def get_customer_by_dnsname(self, customer_dnsname: str) -> list[dict]:
        """ Get a customer by DNS name from the CMDB DynamoDB table. """

        # Use easy_paginator to fetch customer environments using customer_dns_safe_name
        items = easy_paginator(
            client=self.dynamodb,
            method="scan",
            result_selector="Items",
            kwargs_dict={
                "TableName": self.table_name,
                "FilterExpression": "customer_dns_safe_name = :dnsname AND #state = :state AND begins_with(environment_id, :environment_id)",
                "ExpressionAttributeNames": {"#state": "state"},
                "ExpressionAttributeValues": {":dnsname": {"S": customer_dnsname}, ":state": {"S": "available"}, ":environment_id": {"S": "$root#"}}
            }
        )

        # Deserialize the items from DynamoDB format to plain Python dicts
        return [self._deserialize_item(item) for item in items]

    def get_customers(self) -> list[dict]:
        """ Get all customers from the CMDB DynamoDB table. """

        # Use easy_paginator to fetch all items from the CMDB table with a filter for environment_id
        items = easy_paginator(
            client=self.dynamodb,
            method="scan",
            result_selector="Items",
            kwargs_dict={
                "TableName": self.table_name,
                "FilterExpression": 'contains(environment_id, :id)',
                "ExpressionAttributeValues": {':id': {'S': 'root#customer-hub'}}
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
