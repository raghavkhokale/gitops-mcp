# Author: Raghav

import json
import os

import requests


def initialize():
    global BASE_URL, USERNAME, API_TOKEN, auth

    BASE_URL = "https://pingidentity.atlassian.net/wiki/rest/api"
    USERNAME = os.environ.get("CONFLUENCE_USERNAME")
    API_TOKEN = os.environ.get("CONFLUENCE_API_TOKEN")

    # USERNAME = os.environ["USERNAME"]
    # API_TOKEN = os.environ["API_TOKEN"]
    auth = (USERNAME, API_TOKEN)


def get_page_info(page_id):
    url = f"{BASE_URL}/content/{page_id}?expand=version"
    response = requests.get(url, auth=auth)
    response.raise_for_status()
    return response.json()


def update_page(page_id, title, content, version):
    url = f"{BASE_URL}/content/{page_id}"
    headers = {"Content-Type": "application/json"}
    data = {
        "version": {"number": version + 1},
        "title": title,
        "type": "page",
        "body": {"storage": {"value": content, "representation": "storage"}},
    }
    response = requests.put(url, auth=auth, headers=headers, data=json.dumps(data))
    response.raise_for_status()
    return response.json()


def create_table_from_dataframe(df):
    table = "<table><thead><tr>"
    for header in df.columns:
        table += f"<th>{header}</th>"
    table += "</tr></thead><tbody>"
    for _, row in df.iterrows():
        table += "<tr>"
        for cell in row:
            table += f"<td>{cell}</td>"
        table += "</tr>"
    table += "</tbody></table>"
    return table


def get_attachments(page_id):
    url = f"{BASE_URL}/content/{page_id}/child/attachment"
    response = requests.get(url, auth=auth)
    response.raise_for_status()
    return response.json()["results"]


def delete_attachment(attachment_id):
    url = f"{BASE_URL}/content/{attachment_id}"
    response = requests.delete(url, auth=auth)
    response.raise_for_status()


def add_attachment(page_id, file_path):
    url = f"{BASE_URL}/content/{page_id}/child/attachment"
    headers = {"X-Atlassian-Token": "no-check"}
    with open(file_path, "rb") as file:
        files = {"file": (os.path.basename(file_path), file)}
        response = requests.post(url, headers=headers, files=files, auth=auth)
    response.raise_for_status()
    return response.json()
