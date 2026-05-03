from . import k8s_operations as k8s
from . import repo_operations as ro
from . import teleport as tele


def disable_argocd_sync():
    """
    Description: Disable ArgoCD auto-sync and scale down ArgoCD controller in child regions
    Version: N/A
    """

    for region in ro.REGIONS:
        app_names = []

        profile = f"{ro.TENANT}-customer-hub-{ro.regions_all[region]['awsRegion']}"
        tele.cluster_login(profile)

        base_app_prefix = f"{ro.TENANT}-{region}-{ro.CDE}"

        app_names = get_matching_apps(base_app_prefix)

        print(
            f"\nChecking Sync Status for {ro.TENANT} {ro.CDE} Argo Apps in {region}..."
        )

        print("\nCurrent Sync Status:")

        argocd_sync_verif(app_names)

        print(
            f"\nDisabling Argo auto-sync for {ro.GREEN}{app_names} apps{ro.GREEN}{ro.RESET} ..."
        )

        cmds = get_argo_sync_disable_commands(app_names, region)

        for cmd in cmds:
            tele.run_command(cmd)

        print(
            f"\nSync Status (After Attempting to Disable) for {ro.TENANT} {ro.CDE} Argo Apps in {region}"
        )
        argocd_sync_verif(app_names)


def get_matching_apps(prefix: str) -> list[str]:
    """
    Description: Return ArgoCD app names matching prefix.
    Version: N/A

    """
    cmd = "kubectl get apps -n argocd -o name"
    output = tele.run_command(cmd)

    return [item.split("/")[1] for item in output.splitlines() if prefix in item]


def argocd_sync_verif(app_names):
    """
    Description: Verify if Argo Auto-Sync is enabled or disabled
    Check if RespectIgnoreDifferences is enabled
    Version: N/A
    """
    json_path = "'{.spec.syncPolicy}'"

    for app in app_names:

        cmd = f"kubectl get application {app} -n argocd -o jsonpath={json_path}"

        result = tele.run_command(cmd)

        auto_sync_enabled = "automated" in result and "null" not in result
        ignore_diffs_enabled = "RespectIgnoreDifferences=true" in result

        print(
            f"{app}: auto-sync="
            f"{ro.GREEN + 'ENABLED' + ro.RESET if auto_sync_enabled else ro.RED + 'DISABLED' + ro.RESET}, "
            f"RespectIgnoreDifferences="
            f"{ro.GREEN + 'ENABLED' + ro.RESET if ignore_diffs_enabled else ro.RED + 'DISABLED' + ro.RESET}"
        )


def get_argo_sync_disable_commands(app_names: list, region: str) -> list[str]:
    """
    Description: Get disable ArgoCD auto-sync / syncPolicy cmds for the given region.
    Version: N/A
    """
    commands = [
        'kubectl -n argocd patch --type=\'merge\' applicationset ping-cloud-all-cdes -p=\'{"spec":{"ignoreApplicationDifferences":[{"jsonPointers":["/spec/syncPolicy"]}]}}\'',
        'kubectl -n argocd patch --type=\'merge\' applicationset ping-cloud-all-cdes-per-app -p=\'{"spec":{"ignoreApplicationDifferences":[{"jsonPointers":["/spec/syncPolicy"]}]}}\'',
        'kubectl -n argocd patch --type=\'merge\' applicationset ping-cloud-all-cdes-per-app  -p \'{"spec":{"template":{"spec":{"syncPolicy":{"automated":{"prune":false}}}}}}\'',
    ]

    patch = '\'{"spec":{"syncPolicy":{"automated":null,"syncOptions":["RespectIgnoreDifferences=true"]}}}\''

    for app in app_names:
        commands.append(
            f"kubectl patch application {app} -n argocd --type merge -p {patch}"
        )

    # Scale down ArgoCD controller in secondary regions to prevent PD microservices app being updated at the same time as in primary region
    if region != ro.PRIMARY_REGION:
        commands.extend(
            [
                "kubectl scale deploy argocd-applicationset-controller --replicas=0 -n argocd",
                "kubectl scale sts argocd-application-controller --replicas=0 -n argocd",
            ]
        )
    return commands


def enable_argocd_sync(region):
    """
    Description: Enable argocd auto-sync
    Version: N/A
    """

    for region in ro.REGIONS:
        app_names = []

        base_app_prefix = f"{ro.TENANT}-{region}-{ro.CDE}"

        app_names = get_matching_apps(base_app_prefix)

        print(
            f"\nChecking Sync Status for {ro.TENANT} {ro.CDE} Argo Apps in {region}..."
        )

        print("\nCurrent Sync Status:")

        argocd_sync_verif(app_names)

        print(
            f"\nEnabling ArgoCD auto-sync for {ro.GREEN}{app_names} apps{ro.GREEN}{ro.RESET} ..."
        )

        enable_patch = '\'{"spec":{"syncPolicy":{"automated":{},"syncOptions":["RespectIgnoreDifferences=true"]}}}\''

        for app in app_names:

            enable_cmd = f"kubectl patch application {app} -n argocd --type merge -p {enable_patch}"

            tele.run_command(enable_cmd)

        print(
            f"\nSync Status (After Attempting to Enable) for {ro.TENANT} {ro.CDE} Argo Apps in {region}"
        )
        argocd_sync_verif(app_names)
