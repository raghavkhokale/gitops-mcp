import os
import re
from pathlib import Path

from . import k8s_operations as k8s
from . import repo_operations as ro

## these are functions calling work that needs to be done to reconcile when kustomizations have been made to
## the config-repo and/or profile-repo but have been removed due to an upgrade. These set the state
## back to what it was originally intended to be.


def reconcile_artifacts():
    """
    Description: Move artifacts-list.json.old to artifacts-list.json
    CHUB only needs PA moved; The rest of the envs mv all product artifacts if they exist
    Version: N/A
    """
    print(
        "\nReconciling artifacts by moving artifacts-list.json.old to artifacts-list.json..."
    )
    products = ["pingaccess", "pingdirectory", "pingfederate", "pingdatasync"]

    for product in products:
        artifacts_old_file = Path(
            f"{ro.PROFILE_REPO_LOC}/profiles/{product}/artifacts/artifact-list.json.old"
        )
        artifacts_file = Path(
            f"{ro.PROFILE_REPO_LOC}/profiles/{product}/artifacts/artifact-list.json"
        )
        if artifacts_old_file.exists():
            if ro.CDE != "tenant-hub" or (
                ro.CDE == "tenant-hub" and product == "pingaccess"
            ):
                artifacts_old_file.replace(artifacts_file)


def add_logging_configs():
    """
    Description: If 99-outputs.conf or 02-filters.conf exists, update kustomization.yaml
    Version: N/A
    """
    logging_dir = f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/logging"
    logging_config = ro.read_yaml("input/logging-config.yaml")
    kustomization = ro.read_yaml(f"{logging_dir}/kustomization.yaml")
    config_map_generators = []
    flag = False

    for i in range(len(kustomization[0]["configMapGenerator"])):
        config_map_generators.append(kustomization[0]["configMapGenerator"][i]["name"])

    if "logstash-pipeline-tenant" not in config_map_generators:
        if os.path.exists(f"{logging_dir}/99-outputs.conf") or os.path.exists(
            f"{logging_dir}/02-filters.conf"
        ):
            kustomization[0]["configMapGenerator"].append(logging_config[0])
            flag = True
            index = len(kustomization[0]["configMapGenerator"]) - 1

            if not os.path.exists(f"{logging_dir}/99-outputs.conf"):
                kustomization[0]["configMapGenerator"][index]["files"].remove(
                    "99-outputs.conf"
                )

            if not os.path.exists(f"{logging_dir}/02-filters.conf"):
                kustomization[0]["configMapGenerator"][index]["files"].remove(
                    "02-filters.conf"
                )

    if flag == True:
        ro.write_yaml(
            kustomization,
            f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/logging/kustomization.yaml",
        )


def update_ssm_params():
    """
    Description: Update IRSA ARN role values in regional env_vars and values.yaml files
    Version: N/A
    """

    prefix = "eks.amazonaws.com/role-arn"
    param_path = f"/pcpt/config/k8s-config/accounts/{ro.CDE}/irsa-role"
    param_names = [
        f"{param_path}/bootstrap/arn",
        f"{param_path}/pingfederate/arn",
    ]

    for region in ro.REGIONS:
        print(
            f"\nUpdating IRSA role ARN values in env_vars and values.yaml files for {ro.GREEN}{region}{ro.RESET} ...\n"
        )
        env_vars_filepath = f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/{region}/env_vars"

        profile_name = f"{ro.CDE}-{ro.TENANT}@{ro.REGION_TO_PING[region]}"
        ssm_params = {
            name: f"arn:aws:iam::{ro.AWS_ACCOUNTS[profile_name]}:role/pcpt/irsa-roles/irsa-{name.split('/')[-2]}"
            for name in param_names
        }

        for param in ssm_params.values():

            if "bootstrap" in param:
                ro.replace_text(
                    env_vars_filepath,
                    "IRSA_BOOTSTRAP_ANNOTATION_KEY_VALUE=.*",
                    f'IRSA_BOOTSTRAP_ANNOTATION_KEY_VALUE="{prefix}: {param}"',
                )
                bootstrap_filepath = (
                    f"{ro.CLUSTER_STATE_REPO_LOC}/values-files/{region}/values.yaml"
                )
                ro.replace_text(
                    bootstrap_filepath,
                    "irsaBootstrapAnnotationKeyValue:.*",
                    f'irsaBootstrapAnnotationKeyValue: "{prefix}: {param}"',
                )

            if "pingfederate" in param:
                # TODO(phase-4): hardcoded microservice path; replace with config-driven adapter.
                from gitops_mcp.manifest.generator import _MICROSERVICE_PREFIX
                pf_filepath = f"{ro.CLUSTER_STATE_REPO_LOC}/{_MICROSERVICE_PREFIX}pingfederate/{region}/values.yaml"
                ro.replace_text(
                    pf_filepath,
                    "irsaPfAnnotationKeyValue:.*",
                    f'irsaPfAnnotationKeyValue: "{prefix}: {param}"',
                )
                ro.replace_text(
                    pf_filepath,
                    "irsaAnnotationKeyValue:.*",
                    "",
                )


# not removing for 2.3, but probably needs to be reworked for microservice
def ck_karpenter():
    """
    Description: Check if karpenter is enabled
    For use in 01-pre-upgrade-checks, 03-upgrade, and post-upgrade-checks
    Version: N/A
    """
    print("\nChecking if karpenter pod is running..")

    profile = k8s.initialize_k8s(
        ro.TENANT, ro.CDE, ro.regions_all[ro.PRIMARY_REGION]["pingRegion"]
    ).strip()

    result = k8s.run_cluster_commands(
        profile,
        [
            "kubectl get pods -n kube-system -l app.kubernetes.io/name=karpenter --no-headers -o custom-columns=:status.phase"
        ],
    )

    is_enabled = "Running" in result[0]

    return is_enabled


def toggle_karpenter():
    """
    Description: Toggle Karpenter to enable if enabled
    Version: N/A
    """
    is_enabled = ck_karpenter()
    print(f"Karpenter Enabled: {is_enabled}")

    pod_name = "karpenter"
    namespace = "kube-system"
    if is_enabled:

        print(f"Pod '{pod_name}'found in namespace '{namespace}' , enabling karpenter")

        uncomment = "- karpenter"
        kustomization_file = f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/kustomization.yaml"
        ro.replace_text(kustomization_file, f".*{uncomment}", uncomment)
    else:
        print(f"Pod '{pod_name}' not found in namespace '{namespace}'.")


def check_stage_vals():
    """
    Description: Make sure stage values are ga in GA envs
    Version: N/A
    """
    pattern = r"(stage[:=]\s?)(.+)"

    if ro.IS_GA:
        for region in ro.REGIONS:
            filepaths = [
                Path(f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/{region}/env_vars"),
                Path(f"{ro.CLUSTER_STATE_REPO_LOC}/teleport/{region}/values.yaml"),
            ]
            for path in filepaths:
                text = path.read_text(encoding="utf-8")
                match = re.search(pattern, text, re.IGNORECASE)
                if "ga" not in match.group(2):
                    new_string = f"{match.group(1)}ga"
                    path.write_text(
                        text.replace(match.group(0), new_string), encoding="utf-8"
                    )


def update_variables():
    """
    Description: Update env vars in k8s-configs/base/env_vars and values-files/base/values.yaml
    Version: N/A
    """
    account_type = (
        "non-ga" if re.findall(r"field|preview", ro.PRIMARY_TENANT_DOMAIN) else "ga"
    )

    ro.replace_text(
        ro.BASE_ENV_VARS_FILE, "ACCOUNT_TYPE=.*", f"ACCOUNT_TYPE={account_type}"
    )
    ro.replace_text(ro.BASE_VALUES_FILE, "isBelugaEnv:.*", "isBelugaEnv: false")
    if account_type == "ga":
        ro.replace_text(ro.BASE_ENV_VARS_FILE, "DEFAULT_CLUSTER_UPTIME=.*", "")


def sre_app_alerts():
    """
    Description: SRE SNS Topic Updates for Alerting
    Ref: https://pingidentity.atlassian.net/wiki/spaces/PDA/pages/93162801/SRE+SNS+Topic+Updates+for+Alerting
    Version: N/A (Added to all upgrades)
    """
    sreappalerts_sns_topics = {
        "us-east-2": "arn:aws:sns:us-east-2:748150891607:sreappalerts",
        "us-west-2": "arn:aws:sns:us-west-2:039013785856:sreappalerts",
        "eu-central-1": "arn:aws:sns:eu-central-1:035724133494:sreappalerts",
        "eu-west-1": "arn:aws:sns:eu-west-1:924338004175:sreappalerts",
        "ap-southeast-2": "arn:aws:sns:ap-southeast-2:714224456509:sreappalerts",
        "ap-southeast-1": "arn:aws:sns:ap-southeast-1:877258179770:sreappalerts",
        "ca-central-1": "arn:aws:sns:ca-central-1:692281391428:sreappalerts",
    }

    sns_file = f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/logging/notifications/sns.json"
    placeholder_val = f"arn:aws:sns:{ro.PRIMARY_REGION}:000000000000:PLACEHOLDER"
    alerts = ro.read_json(sns_file)
    for idx, item in enumerate(alerts):

        if "config_id" in item:
            value = item["config_id"]
            if "sns_sreappalerts" in value:
                topic_val = item["config"]["sns"]["topic_arn"]

                if "PLACEHOLDER" not in topic_val:
                    alerts[idx]["config"]["sns"]["topic_arn"] = sreappalerts_sns_topics[
                        ro.PRIMARY_REGION
                    ]
                else:
                    alerts[idx]["config"]["sns"]["topic_arn"] = placeholder_val
            elif "sns_tenanthub" in value:
                chub_topic_value = item["config"]["sns"]["topic_arn"]

                if "PLACEHOLDER" in chub_topic_value:
                    alerts[idx]["config"]["sns"]["topic_arn"] = placeholder_val

    ro.write_json(alerts, sns_file)


def reconcile_old_files():
    """
    Description: As the last function run in repo_updates,
    this function removes any .old files found in the CSR
    Version: Unknown (until PDO-9369 resolved)
    """
    print("\nReconciling old values-files...")
    root_path = Path(ro.CLUSTER_STATE_REPO_LOC)

    for file_path in root_path.rglob("*.old"):
        if file_path.is_file():
            file_path.unlink()
            print(f"Deleted: {file_path}")


def rm_teleport_updater_deploy():
    """
    Description: Remove teleport-updater deployment in the cluster to prevent
    teleport updates from occurring while the upgrade script is running.
    ** Delete patch function needed from v2.1-dev-branch
    Version: N/A
    """

    if ro.has_microservice_migrated(microservice="teleport"):

        for region in ro.REGIONS:

            profile = k8s.initialize_k8s(
                ro.TENANT, ro.CDE, ro.regions_all[region]["pingRegion"]
            )

            print(
                f"Disabling teleport-updater deployment in {ro.regions_all[region]['pingRegion']}"
            )
            cmd = "kubectl delete deploy teleport-updater -n teleport"
            output = k8s.run_cluster_commands(profile, [f"\\\"bash -c '{cmd}'\\\""])
            if output:
                print(
                    f"Output from disabling teleport-updater in {ro.regions_all[region]['pingRegion']}: {output}"
                )
            else:
                print(
                    f"Teleport-updater deployment removed in {ro.regions_all[region]['pingRegion']}."
                )


def sre_app_ck():
    """
    Description: Check for non-PLACEHOLDER values in sns.json before running wrapper script
    Version: N/A
    """
    global SNS_SRE, SNS_CHUB, chub_topic_value
    SNS_SRE = False
    SNS_CHUB = False
    chub_topic_value = ""

    sns_file = f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/logging/notifications/sns.json"
    alerts = ro.read_json(sns_file)
    for item in alerts:

        if "config_id" in item:
            value = item["config_id"]
            if "sns_sreappalerts" in value:
                topic_val = item["config"]["sns"]["topic_arn"]

                if "PLACEHOLDER" not in topic_val:
                    SNS_SRE = True
            elif "sns_tenanthub" in value:
                chub_topic_value = item["config"]["sns"]["topic_arn"]

                if "PLACEHOLDER" not in chub_topic_value:
                    SNS_CHUB = True


def rm_service_points_conf_from_pr() -> None:
    """
    Description: Remove service-points.conf from PR if it exists, except for chub
    Version: N/A
    """
    # chub CDE doesn't have PF, so no need to remove service-points.conf
    target_file = Path(
        f"{ro.PROFILE_REPO_LOC}/profiles/pingfederate/instance/server/default/conf/service-points.conf"
    )
    target_file.unlink(missing_ok=True)


def new_passthrough_auth_plugin():
    """
    Description: If pta dssample exists, delete pta dsconfig,
    cp pta dssample to pta dsconfig, delete pta dssample
    Version: Expected implementation in v2.3 (PDO-5739) - Will remove PTA
    """
    print("Replacing old PTA plugin with PD v10 PTA plugin")
    pta_path = Path(
        f"{ro.PROFILE_REPO_LOC}/profiles/pingdirectory/pd.profile/dsconfig/03-passthrough-auth-plugin.dsconfig"
    )
    pta_dssample = Path(
        f"{ro.PROFILE_REPO_LOC}/profiles/pingdirectory/pd.profile/dsconfig/03-passthrough-auth-plugin.dssample"
    )

    if pta_dssample.exists():
        pta_dssample.replace(pta_path)


def pds_update_trust_manager_provider():
    """
    Description: Modifies PDS Trust Manager Provider to JVM-Default
    This will be run before .sample is changed to .dssample
    Version: N/A
    """

    dsconfig_loc = f"{ro.PROFILE_REPO_LOC}/profiles/pingdatasync/pd.profile/dsconfig"
    try:
        ro.replace_text(
            f"{dsconfig_loc}/01-p1as-server-endpoint.dsconfig",
            '--provider-name "Blind Trust"',
            '--provider-name "JVM-Default"',
        )
        ro.replace_text(
            f"{dsconfig_loc}/01-p1as-server-endpoint.dsconfig",
            "trust-manager-provider:Blind Trust",
            "trust-manager-provider:JVM-Default",
        )
        ro.replace_text(
            f"{dsconfig_loc}/02-ext-server-endpoint.dsconfig.sample",
            '--provider-name "Blind Trust"',
            '--provider-name "JVM-Default"',
        )
        ro.replace_text(
            f"{dsconfig_loc}/02-ext-server-endpoint.dsconfig.sample",
            "trust-manager-provider:Blind Trust",
            "trust-manager-provider:JVM-Default",
        )
    except:
        pass


def check_dsconfig_sample_files():
    """
    Description: For PD/PDS: Removes any files with extension .sample or .dssample
    that have the same filename with extension .dsconfig
    Renames any files with the extensions .dsconfig.sample, .dsconfig.dssample,
    .sample to the extension .dssample
    Version: N/A? - Checking with Calvin on the extension and process ofusing a custom dsconfig with these sample files
    """

    dssample_files = []
    dsconfig_sample_files = []
    dsconfig_files = []

    for product in ["pingdatasync", "pingdirectory"]:

        for root, dirs, files in os.walk(
            f"{ro.PROFILE_REPO_LOC}/profiles/{product}/pd.profile/dsconfig"
        ):
            for file in files:
                if file.endswith(".sample") or file.endswith(".dssample"):
                    dsconfig_sample_files.append(file)
                if file.endswith(".dsconfig"):
                    dsconfig_files.append(file)

        for sample_file in dsconfig_sample_files:
            sample_file_split = sample_file.split(".")
            if len(sample_file_split) > 2:
                if ".dsconfig.sample" in sample_file:
                    dssample_file = sample_file.replace(".dsconfig.sample", ".dssample")
                else:
                    dssample_file = sample_file.replace(".dsconfig", "")
            elif sample_file_split[1] == "sample":
                dssample_file = sample_file.replace(".sample", ".dssample")
            else:
                dssample_file = sample_file
            dssample_files.append(dssample_file)
            os.system(
                f"mv -f {ro.PROFILE_REPO_LOC}/profiles/{product}/pd.profile/dsconfig/{sample_file} {ro.PROFILE_REPO_LOC}/profiles/{product}/pd.profile/dsconfig/{dssample_file} > /dev/null 2>&1"
            )

            for dssample_filename in dssample_files:
                dssample_file_noext = os.path.splitext(f"{dssample_filename}")
                for dsconfig_file in dsconfig_files:
                    dsconfig_file_noext = os.path.splitext(f"{dsconfig_file}")
                    if dsconfig_file_noext[0] == dssample_file_noext[0]:
                        os.system(
                            f"rm -f {ro.PROFILE_REPO_LOC}/profiles/{product}/pd.profile/dsconfig/{dssample_filename}"
                        )
