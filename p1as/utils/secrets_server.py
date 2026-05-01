#!/usr/bin/env python3

import base64
import getpass
import json
import os

import requests

global SECRET_SERVER_BASE_URL
SECRET_SERVER_BASE_URL = "https://pingidentity.secretservercloud.com"


def initialize():
    global token, TOP_FOLDER_ID, PING_CLOUD_PASSWORD_TEMPLATE_ID

    TOP_FOLDER_ID = "185"
    PING_CLOUD_PASSWORD_TEMPLATE_ID = 6070

    secret_server_credentials_prompt_user()
    token = get_access_token()


def secret_server_credentials_prompt_user():
    global secret_server_username
    global secret_server_password

    if "root" in os.environ["HOME"]:
        secret_server_username = f"CORP\\{os.environ['USER']}"
        secret_server_password = os.environ["CORP_PASSWORD"]
    else:
        secret_server_username = input(
            f"\n\nEnter the Secret Server username [CORP\\{os.environ['USER']}]: "
        )
        if secret_server_username == "":
            secret_server_username = f"CORP\\{os.environ['USER']}"

        secret_server_password = getpass.getpass(f"Enter the Secret Server password: ")


def get_access_token():
    global access_token

    # if (access_token is not None):
    #     return access_token

    path = f"{SECRET_SERVER_BASE_URL}/oauth2/token"

    response = requests.post(
        path,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "grant_type": "password",
            "username": secret_server_username,
            "password": secret_server_password,
        },
    )

    if response.status_code != 200:
        return None
        # raise IOError(f'{response.status_code} - {responses[response.status_code]}  path: {path}')

    access_token_json = response.json()
    access_token = access_token_json["access_token"]

    return access_token


def get_secret(token, secretId):
    headers = {"Authorization": "Bearer " + token, "content-type": "application/json"}
    resp = requests.get(
        f"{SECRET_SERVER_BASE_URL}/api/v1" + "/secrets/" + str(secretId),
        headers=headers,
    )

    if resp.status_code not in (200, 304):
        raise Exception("Error retrieving Secret. %s %s" % (resp.status_code, resp))
    return resp.json()


def get_item_by_slug(secretItems, slug):
    for x in secretItems["items"]:
        if x["slug"] == slug:
            return x
    raise Exception("Item not found for slug: %s" % slug)


def get_secret_id(token, folder_id, secret_name):
    # params = {'filter.searchText': secret_name
    #         , 'take': 1000
    #          }

    params = {"filter.folderId": folder_id, "filter.searchText": secret_name}
    path = f"{SECRET_SERVER_BASE_URL}/api/v1/secrets?{filter}"
    response = requests.get(
        path,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        },
        params=params,
    )

    if response.status_code not in (200, 304):
        raise Exception(
            "Error retrieving Secret. %s %s" % (response.status_code, response)
        )
    # return response.json()

    secret_json = response.json()

    secret_id = None

    for secret in secret_json["records"]:
        if secret["name"] == secret_name:
            secret_id = secret["id"]
            break

    return secret_id


def get_folder_id(token, folder_name, parent_folder_id):
    params = {
        "filter.parentFolderId": parent_folder_id,
        "filter.searchText": folder_name,
    }

    path = f"{SECRET_SERVER_BASE_URL}/api/v1/folders?{filter}"
    response = requests.get(
        path,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        },
        params=params,
    )

    if response.status_code != 200:
        return None
        # raise IOError(f'{response.status_code} - {responses[response.status_code]}  path: {path}')

    folder_json = response.json()

    folder_id = None

    for folder in folder_json["records"]:
        if folder["folderName"] == folder_name:
            folder_id = folder["id"]
            break

    return folder_id


def create_folder(token, folder_name, parent_folder_id):
    folder_id = get_folder_id(token, folder_name, parent_folder_id)

    if folder_id is not None:
        return folder_id

    # token = get_access_token()
    # if token == None:
    #     return None

    path = f"{SECRET_SERVER_BASE_URL}/api/v1/folders"

    post_data = {
        "folderName": folder_name,
        "folderTypeId": "1",
        "parentFolderId": parent_folder_id,
        "inheritPermissions": "true",
        "inheritSecretPolicy": "true",
        "secretPolicyId": "-1",
    }
    response = requests.post(
        path,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        },
        data=json.dumps(post_data),
    )

    if response.status_code != 200:
        return None
        # raise IOError(f'{response.status_code} - {responses[response.status_code]}  path: {path}')

    response_json = response.json()
    folder_id = response_json["id"]

    return folder_id


def create_secret_password(token, folder_id, name, password):
    secret_id = get_secret_id(token, folder_id, name)

    if secret_id is not None:
        print(f"   skipping creation, secret: {name} already exists")
        return None
        # raise RuntimeError(f'secret {name} already exists')

    path = f"{SECRET_SERVER_BASE_URL}/api/v1/secrets"

    post_data_password = {
        "fieldName": "Password",
        "isPassword": "true",
        "itemValue": password,
    }

    post_data_created_by = {
        "fieldName": "Created By",
        "isNotes": "true",
        "itemValue": getpass.getuser(),
    }

    post_data = {
        "name": name,
        "secretTemplateId": PING_CLOUD_PASSWORD_TEMPLATE_ID,
        "folderId": folder_id,
        "siteId": 1,
        "items": [post_data_password, post_data_created_by],
    }

    response = requests.post(
        path,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        },
        data=json.dumps(post_data),
    )

    if response.status_code != 200:
        return None
        # raise IOError(f'{response.status_code} - {responses[response.status_code]}  path: {path}')

    response_json = response.json()
    secret_id = response_json["id"]

    return secret_id


def lookup_folders(token, parent_folder_id):
    if token == None:
        return None

    params = {
        "filter.parentFolderId": parent_folder_id,
        "take": 200,
        "filter.limitToDirectDescendents": True,
    }

    path = f"{SECRET_SERVER_BASE_URL}/api/v1/folders/lookup?{filter}"

    response = requests.get(
        path,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer " + token,
        },
        params=params,
    )

    if response.status_code != 200:
        return
        # raise IOError(f'{response.status_code} - {responses[response.status_code]}  path: {path}')

    return response.json()


def add_secret(token, customer, environment, primary_region, secrets):
    print(f'\nAdding {secrets["metadata"]["name"]} secrets to secrets server')

    environments = ["dev", "test", "stage", "prod", "customer-hub"]
    folders = lookup_folders(token, TOP_FOLDER_ID)
    folder_names = [ob["value"] for ob in folders["records"] if customer in ob["value"]]

    if f"{customer}-{primary_region}" in folder_names:
        customer_folder = f"{customer}-{primary_region}"
    elif customer in folder_names:
        customer_folder = customer
    else:
        customer_folder = f"{customer}-{primary_region}"

    customer_folder_id = create_folder(token, customer_folder, TOP_FOLDER_ID)

    folders = lookup_folders(token, customer_folder_id)
    folder_names = [ob["value"] for ob in folders["records"]]

    environment_folder = ""
    for folder in folder_names:
        if environment == "customer-hub":
            if "customer" in folder.lower() and "hub" in folder.lower():
                environment_folder = folder
        elif environment in folder.lower():
            environment_folder = folder

    if environment_folder == "":
        environment_folder = (
            f"{environments.index(environment)+1}. {environment.capitalize()}"
        )

    environment_folder_id = create_folder(token, environment_folder, customer_folder_id)

    server_folder_id = create_folder(
        token, secrets["metadata"]["name"], environment_folder_id
    )

    for secret in secrets["data"]:
        create_secret_password(
            token,
            server_folder_id,
            secret,
            base64.b64decode(secrets["data"][secret]).decode("ascii"),
        )
