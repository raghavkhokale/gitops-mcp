#!/usr/bin/env python3

import os
import re
import subprocess
from pathlib import Path

import boto3
from kubernetes import client, config
from kubernetes.client import V1Ingress, V1IngressList, V1Secret, V1SecretList

from . import repo_operations as ro


def initialize_kube_clients():
    config.load_kube_config()
    global core_client, network_client
    core_client = client.CoreV1Api()
    network_client = client.NetworkingV1Api()


def saml2login(profile):
    ROLES = {
        "us1-ga": "arn:aws:iam::711203063378:role/ping-pingcloud-beluga",
        "us2-ga": "arn:aws:iam::155110520689:role/ping-pingcloud-beluga",
        "eu1-ga": "arn:aws:iam::635392325194:role/ping-pingcloud-beluga",
        "eu2-ga": "arn:aws:iam::639067534637:role/ping-pingcloud-beluga",
        "au1-ga": "arn:aws:iam::029879541091:role/ping-pingcloud-beluga",
        "au2-ga": "arn:aws:iam::590184030580:role/ping-pingcloud-beluga",
        "sg1-ga": "arn:aws:iam::771891480626:role/ping-pingcloud-beluga",
        "ca1-ga": "arn:aws:iam::022522666862:role/ping-pingcloud-beluga",
        "us1-field": "arn:aws:iam::109601314657:role/ping-pingcloud-beluga",
        "us1-preview": "arn:aws:iam::339804011417:role/ping-pingcloud-beluga",
        "eu1-preview": "arn:aws:iam::783514465272:role/ping-pingcloud-beluga",
    }

    command = f"aws configure get source_profile --profile {profile}"
    p = subprocess.Popen(
        command.split(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )
    (output, err) = p.communicate()
    source_profile = output.strip()
    role = ROLES.get(source_profile)

    command = f"aws configure get region --profile {profile}"
    p = subprocess.Popen(
        command.split(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    )
    (region, err) = p.communicate()
    region = region.strip()

    if "root" in os.environ["HOME"]:
        print(
            f"{ro.RED}\nCheck for MFA if session does not exist for {source_profile}\n{ro.RESET}"
        )
        cmdLogin = f"saml2aws login --username {os.environ['USER']}@pingidentity.com --password {os.environ['CORP_PASSWORD']} --role {role} --skip-prompt -a {source_profile}"
    else:
        cmdLogin = f"saml2aws login -a {source_profile}"
    os.system(cmdLogin)
    return region


# resolve management server name
def get_mgt_server(curr_env):
    separator = "@"
    if separator in curr_env:
        curr_env = curr_env.split(separator, 1)[0]
        if curr_env[-1] == "-":
            curr_env = curr_env[:-1]

    client = boto3.client("ec2")
    response = client.describe_instances(
        Filters=[
            {"Name": "tag:Name", "Values": [f"{curr_env}-management-server"]},
            {"Name": "instance-state-name", "Values": ["running"]},
        ],
    )["Reservations"]
    instanceid = response[0]["Instances"][0]["InstanceId"]
    return instanceid


# preferred way of runnng command as this returns stdout of commands being run
def run_aws_command(environment, mgtserver, command):
    aws_command = f'aws --profile {environment} ssm start-session --target {mgtserver} --document-name "AWS-StartNonInteractiveCommand" --parameters command="{command}"'
    output = re.sub(r".*botocore-session.*", "", os.popen(aws_command).read()).strip()
    return output


def run_commands(profile: str, mgmt_node: str, commands: list[str]) -> list:
    command_outputs = []
    for command in commands:
        output = run_aws_command(profile, mgmt_node, command)
        command_outputs.append(output)
    return command_outputs


def initialize(profile: str):
    global mgmt_node, region
    boto3.setup_default_session(profile_name=profile)

    # authenticate user against aws
    region = saml2login(profile)

    if "customer-hub" in profile:
        environment = f'{profile.split("-")[0]}-{profile.split("-")[1]}'
    else:
        environment = profile.split("-")[0]

    mgmt_node = get_mgt_server(profile)

    # kubeconfig commands need some work as the cluster name and region are currently hard coded. Would need a way to grab that info
    kubeconfig_setup_commands = [
        f"sudo chown -R ssm-user:ssm-user /home/ssm-user/",
        f"aws eks update-kubeconfig --name {environment} --region {region}",
    ]
    run_commands(profile, mgmt_node, kubeconfig_setup_commands)


def run_cluster_commands(profile: str, commands: list[str]) -> list:
    command_outputs = run_commands(profile, mgmt_node, commands)
    return command_outputs


def initialize_k8s(tenant, cde, ping_region) -> str:
    profile = f"{cde}-{tenant}@{ping_region}"
    try:
        initialize(profile)
    except:
        print(
            f"\n\nCould not connect to {profile}\nCheck your configs and try again\n\n"
        )
        exit(1)

    return profile


def start_port_forwarding(
    local_port, remote_port, instance_id, aws_profile, aws_region
):
    command = f"""aws ssm start-session --target {instance_id} \
        --document-name AWS-StartPortForwardingSession \
        --parameters 'localPortNumber={local_port},portNumber={remote_port}' \
        --region {aws_region} --profile {aws_profile} &"""

    # print(f"Running command: \n{command}")
    subprocess.Popen(
        command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )


def start_service(aws_profile):
    encoded_content = """
IyEvdXNyL2Jpbi9lbnYgcHl0aG9uMwppbXBvcnQgb3MKaW1wb3J0IHRocmVhZGluZwppbXBv
cnQgdGltZQpmcm9tIGZsYXNrIGltcG9ydCBGbGFzaywgcmVxdWVzdAoKYXBwID0gRmxhc2so
X19uYW1lX18pCgpkZWYgc2h1dGRvd25fc2VydmVyKCk6CiAgICB0aW1lLnNsZWVwKDE4MCkK
ICAgIHRyeToKICAgICAgICBvcy5yZW1vdmUoIi9ob21lL3NzbS11c2VyL3NlcnZlci5weSIp
CiAgICAgICAgb3MucmVtb3ZlKCIvaG9tZS9zc20tdXNlci9iYXNlNjRfZW5jb2RlZC5weSIp
CiAgICBleGNlcHQgRXhjZXB0aW9uIGFzIGU6CiAgICAgICAgcHJpbnQoZiJFcnJvciB3aGVu
IGRlbGV0aW5nIGZpbGVzOiB7ZX0iKQogICAgb3MuX2V4aXQoMCkKCmRlZiBzY2hlZHVsZV9z
aHV0ZG93bigpOgogICAgc2h1dGRvd25fdGhyZWFkID0gdGhyZWFkaW5nLlRocmVhZCh0YXJn
ZXQ9c2h1dGRvd25fc2VydmVyKQogICAgc2h1dGRvd25fdGhyZWFkLnN0YXJ0KCkKCkBhcHAu
cm91dGUoJy91cGxvYWQnLCBtZXRob2RzPVsnUE9TVCddKQpkZWYgdXBsb2FkX2ZpbGUoKToK
ICAgIGlmICdmaWxlJyBub3QgaW4gcmVxdWVzdC5maWxlczoKICAgICAgICByZXR1cm4gJ05v
IGZpbGUgcGFydCcKICAgIAogICAgZmlsZSA9IHJlcXVlc3QuZmlsZXNbJ2ZpbGUnXQogICAg
aWYgZmlsZS5maWxlbmFtZSA9PSAnJzoKICAgICAgICByZXR1cm4gJ05vIHNlbGVjdGVkIGZp
bGUnCgogICAgZmlsZS5zYXZlKCcvdG1wLycgKyBmaWxlLmZpbGVuYW1lKQogICAgcmV0dXJu
ICdGaWxlIHVwbG9hZGVkIHN1Y2Nlc3NmdWxseScKCmlmIF9fbmFtZV9fID09ICdfX21haW5f
Xyc6CiAgICBzY2hlZHVsZV9zaHV0ZG93bigpCiAgICBhcHAucnVuKGhvc3Q9JzAuMC4wLjAn
LCBwb3J0PTgxNTgpCg==
""".replace(
        "\n", ""
    )

    run_aws_command(
        aws_profile,
        mgmt_node,
        f"\\\"bash -c 'echo {encoded_content} > {WORK_DIR}/base64_encoded.py' \\\"",
    )
    run_aws_command(
        aws_profile,
        mgmt_node,
        f"\\\"bash -c 'base64 -d {WORK_DIR}/base64_encoded.py > {WORK_DIR}/server.py' \\\"",
    )
    run_aws_command(
        aws_profile, mgmt_node, f"\\\"bash -c 'chmod +x {WORK_DIR}/server.py' \\\""
    )
    run_aws_command(
        aws_profile,
        mgmt_node,
        f"\\\"bash -c 'nohup {WORK_DIR}/server.py > /dev/null 2>&1 &' \\\"",
    )
    # print("Starting session...")
    start_port_forwarding(
        local_port_number, remote_port_number, mgmt_node, aws_profile, region
    )
    # print("Waiting for session to start...")
    # time.sleep(10)


def upload_file():
    url = f"http://localhost:{local_port_number}"
    upload_files = {"file": open(f"{export_file_path}", "rb")}

    # print(f"Uploading file {export_file_path}")
    # response = requests.post(f"{url}/{endpoint}", files = upload_files)

    # if response.status_code == 200:
    #     print("POST request successful.")
    #     print("Response: ", response.text)
    # else:
    #     print("POST request failed!")
    #     print("Status code: ", response.status_code)


def cleanup(aws_profile):
    # print("Cleaning up")
    run_aws_command(
        aws_profile,
        mgmt_node,
        f"\\\"bash -c 'rm {WORK_DIR}/base64_encoded.py {WORK_DIR}/server.py' \\\"",
    )
    run_aws_command(
        aws_profile, mgmt_node, f"\\\"bash -c 'pkill -f {WORK_DIR}/server.py' \\\""
    )
    # print("Process complete.")


def file_exporter(aws_profile, export_file):
    global local_port_number, remote_port_number, WORK_DIR, mgmt_node, region, export_file_path
    export_file_path = export_file
    local_port_number = 8157
    remote_port_number = 8158
    WORK_DIR = "/tmp"

    # aws_instance_id, aws_region = initialize(aws_profile)
    start_service(aws_profile)
    upload_file()
    cleanup(aws_profile)


def get_commands_from_script(script_file: str = None, cmds: list = None) -> list:
    """Encode script file and cmds in base64, return the cmds list to run it in management server"""

    script_filepath = f"/tmp/{script_file}" if script_file else "/tmp/run_cmds.sh"
    script = (
        Path(f"input/{script_file}").read_text(encoding="utf-8") + "\n"
        if script_file
        else ""
    )

    # Append cmds to the script if provided
    if cmds:
        script += "\n".join(cmds)

    # Encode the script in base64
    base64_script = ro.encode_base64(script)

    # Empty /tmp/{base64_script,k8s_output} files before writing to them
    commands = []
    base64_script_file = "/tmp/base64_script"
    k8s_output_file = "/tmp/k8s_output"

    commands.append(f"> {k8s_output_file}")
    commands.append(f"> {base64_script_file}")

    # Append the cmds to run on management server
    commands.append(f'echo "{base64_script}" > {base64_script_file}')
    commands.append(f"base64 -d {base64_script_file} > {script_filepath}")
    commands.append(f"chmod 755 {script_filepath}")
    commands.append(f"{script_filepath} > {k8s_output_file} 2>&1 || true")
    commands.append(f"cat {k8s_output_file}")
    cluster_commands = " && ".join(commands)

    return cluster_commands


def list_ingresses(namespace: str):
    res: V1IngressList = network_client.list_namespaced_ingress(namespace=namespace)
    return res.items


def list_secrets(namespace: str):
    res: V1SecretList = core_client.list_namespaced_secret(namespace=namespace)
    return res.items


def patch_ingress(namespace: str, name: str, body: V1Ingress, dry_run: bool = False):
    kawrgs = {}
    if dry_run:
        kawrgs["dry_run"] = "All"
    res = network_client.patch_namespaced_ingress(
        name=name,
        namespace=namespace,
        body=body,
        **kawrgs,
    )
    return res


def patch_secret(namespace: str, name: str, body: V1Secret, dry_run: bool = False):
    kwargs = {}
    if dry_run:
        kwargs["dry_run"] = "All"
    res = core_client.patch_namespaced_secret(
        name=name,
        namespace=namespace,
        body=body,
        **kwargs,
    )
    return res
