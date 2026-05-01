import json
import os

from ruamel.yaml.comments import CommentedMap

from . import k8s_operations as k8s
from . import repo_operations as ro


def reconcile_secrets():
    print("\nReconciling secrets...")
    os.system(f"mv {ro.SECRETS_FILE}.old {ro.SECRETS_FILE}")
    os.system(f"mv {ro.SEALED_SECRETS_FILE}.old {ro.SEALED_SECRETS_FILE}")
    os.system(
        f"rm -f {ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/orig-secrets.yaml.old"
    )


def delete_old_secrets():
    all_secret_objs = ro.read_json("input/delete_old_secrets.json")
    secrets_to_delete = all_secret_objs["secrets_to_delete"]
    sealed_secrets_to_delete = all_secret_objs["sealed_secrets_to_delete"]
    secrets = ro.read_yaml(ro.SECRETS_FILE)
    new_secrets = secrets.copy()
    for secret in secrets:
        if secret["metadata"]["name"] in secrets_to_delete:
            new_secrets.remove(secret)
    ro.write_yaml(new_secrets, ro.SECRETS_FILE)

    sealed_secrets = ro.read_yaml(ro.SEALED_SECRETS_FILE)
    new_sealed_secrets = sealed_secrets.copy()
    for sealed_secret in sealed_secrets:
        if sealed_secret["metadata"]["name"] in sealed_secrets_to_delete:
            new_sealed_secrets.remove(sealed_secret)
    ro.write_yaml(new_sealed_secrets, ro.SEALED_SECRETS_FILE)


def add_empty_secrets():

    if (
        "customer-hub" not in ro.CDE
    ):  # since PDS secret is the only empty secret for now
        sealed_secrets = ro.read_yaml(ro.SEALED_SECRETS_FILE)
        empty_secrets = ro.read_yaml("input/empty_secrets.yaml")
        new_empty_secrets = empty_secrets.copy()

        # checks if sealed_secret already exists, if it does, removes from "empty_secrets" list
        for i in range(len(empty_secrets)):

            for j in range(len(sealed_secrets)):
                if (
                    empty_secrets[i]["metadata"]["name"]
                    == sealed_secrets[j]["metadata"]["name"]
                    and empty_secrets[i]["metadata"]["namespace"]
                    == sealed_secrets[j]["metadata"]["namespace"]
                ):
                    new_empty_secrets.remove(empty_secrets[i])

        ro.write_yaml(
            ro.merge_yaml(sealed_secrets, new_empty_secrets), ro.SEALED_SECRETS_FILE
        )


def add_delete_patches():
    sealed_secrets = ro.read_yaml(ro.SEALED_SECRETS_FILE)
    delete_patches = ro.read_yaml(ro.SECRETS_FILE)
    delete_patch_template = ro.read_yaml("input/delete-patch.yaml")
    exists = False

    for i in range(len(sealed_secrets)):
        for j in range(len(delete_patches)):
            # to bypass adding nr-license-key to secrets.yaml bc of gitops errors - PDO-8856
            if "nr-license-key" in sealed_secrets[i]["metadata"]["name"]:
                exists = True
            elif (
                sealed_secrets[i]["metadata"]["name"]
                == delete_patches[j]["metadata"]["name"]
                and sealed_secrets[i]["metadata"]["namespace"]
                == delete_patches[j]["metadata"]["name"]
            ):
                exists = True
        if exists == False:
            delete_patch_template[0]["metadata"]["name"] = sealed_secrets[i][
                "metadata"
            ]["name"]
            delete_patch_template[0]["metadata"]["namespace"] = sealed_secrets[i][
                "metadata"
            ]["namespace"]
            ro.write_yaml(
                ro.merge_yaml(ro.read_yaml(ro.SECRETS_FILE), delete_patch_template),
                ro.SECRETS_FILE,
            )
        exists = False


def get_secret_from_cluster(secret_name, profile):
    print(f"Retrieving secret {secret_name}")
    cluster_command = f"kubectl -n ping-cloud get secret {secret_name} -o jsonpath={{.data}} 2>/dev/null"
    output = k8s.run_cluster_commands(
        profile, [f"\\\"bash -c '{cluster_command}'\\\""]
    )[0]
    if output:
        json_output = json.loads(output)
    else:
        json_output = {}
    return json_output


def add_overrides(filepath, search_line, new_lines):
    with open(filepath, "r") as file:
        lines = file.readlines()

    for i, line in enumerate(lines):
        if search_line in line.lstrip():
            indentation = line[: line.index("#")]
            formatted_lines = [f"{indentation}{new_line}\n" for new_line in new_lines]
            print(formatted_lines)
            lines[i + 1 : i + 1] = formatted_lines
            break
    with open(filepath, "w") as file:
        file.writelines(lines)


def update_license(profile, secret_name, license_key, values_key):
    secret_data = get_secret_from_cluster(secret_name, profile)
    if not secret_data:
        print(f"Secret {secret_name} empty in this env, skipping...")
        return
    license = secret_data[license_key]
    add_overrides(ro.BASE_VALUES_FILE, f"{values_key}", [f"{values_key}: {license}\n"])


def annotate_secrets():
    sealed_secrets = ro.read_yaml(ro.SEALED_SECRETS_FILE)
    annotations = ro.read_yaml("input/annotations.yaml")

    for i in range(len(sealed_secrets)):
        try:
            sealed_secrets[i]["spec"]["template"]["metadata"]["annotations"]
        except:
            keys = list(sealed_secrets[i]["spec"]["template"]["metadata"].keys())
            # sealed_secrets[i]['metadata'].insert(len(keys), 'annotations', {"argocd.argoproj.io/sync-options": "Prune=false", "sealedsecrets.bitnami.com/managed": "true"})
            sealed_secrets[i]["spec"]["template"]["metadata"].insert(
                len(keys), "annotations", annotations[0]
            )
        else:
            sealed_secrets[i]["spec"]["template"]["metadata"]["annotations"][
                "argocd.argoproj.io/sync-options"
            ] = annotations[0]["argocd.argoproj.io/sync-options"]
            sealed_secrets[i]["spec"]["template"]["metadata"]["annotations"][
                "sealedsecrets.bitnami.com/managed"
            ] = annotations[0]["sealedsecrets.bitnami.com/managed"]

        if sealed_secrets[i]["metadata"]["name"] == "argocd-secret":
            sealed_secrets[i]["spec"]["template"]["metadata"]["annotations"][
                "sealedsecrets.bitnami.com/patch"
            ] = "true"

    ro.write_yaml(sealed_secrets, ro.SEALED_SECRETS_FILE)


def get_secrets_from_cluster(retrieve_secrets, profile):
    secrets = {}
    for secret in retrieve_secrets:
        json_secret = get_secret_from_cluster(secret, profile)
        secrets.update(json_secret)
    return secrets


def update_secrets_in_values(values, secrets, namespace, mappings):
    for key, value in mappings.items():
        if value in secrets.keys():
            print(f"Adding secret {value} to {key} in base/values.yaml")
            values["global"]["secrets"][namespace][key] = secrets[value]
    return values


def update_values_with_secrets(profile):
    config = ro.read_json("input/values_secrets_config.json")
    retrieve_secrets = config.get("retrieve_secrets", {})
    default_values_to_update = config.get("default_values_to_update", {})

    secrets = get_secrets_from_cluster(retrieve_secrets, profile)
    base_values = ro.read_yaml(ro.BASE_VALUES_FILE)[0]

    for namespace, key_map in default_values_to_update.items():
        base_values = update_secrets_in_values(base_values, secrets, namespace, key_map)

    ro.write_single_yaml(base_values, ro.BASE_VALUES_FILE)


def update_pd_trust_store(profile):
    pd_trust_certs_secret = "pingdirectory-truststore-certs"
    secret_data = get_secret_from_cluster(pd_trust_certs_secret, profile)

    if not secret_data:
        print(f"Secret {pd_trust_certs_secret} empty in this env, skipping...")
        return
    values_to_add = []
    for key, value in secret_data.items():
        # values.yaml expects each cert in truststore to be in the format pdTruststoreCert{Number}
        # creating that here from cert name in sealed secret
        split_key = key.split("_")
        # code to capture pd-truststore-certs whatever the format it is being stored in the secret or custom-resources
        if len(split_key) > 1:
            new_key = "".join(part.capitalize() for part in split_key)
        else:
            new_key = split_key[0].capitalize()
        values_to_add.append(f"pdTruststore{new_key}: {value}")
    add_overrides(
        ro.BASE_VALUES_FILE, "# pdTruststoreCertTwo: certTwoData\n", values_to_add
    )


def get_secret_names_from_custom_patches(
    custom_patches: list[CommentedMap], name="pingdirectory", kind="StatefulSet"
) -> set[str]:
    """Get secret names from a list of custom patches"""

    secret_names = set()

    for patch in custom_patches:
        # If the patch kind or name doesn't match, then skip it
        if patch.get("kind") != kind or patch.get("metadata", {}).get("name") != name:
            continue

        containers = (
            patch.get("spec", {})
            .get("template", {})
            .get("spec", {})
            .get("containers", [])
        )
        for cont in containers:
            for env in cont.get("env", []):
                value_from = env.get("valueFrom")
                if value_from and "secretKeyRef" in value_from:
                    secret_name = value_from["secretKeyRef"].get("name")
                    if secret_name:
                        secret_names.add(secret_name)

    return secret_names
