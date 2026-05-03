import os

from . import repo_operations as ro


def add_pgo_karp_kustomization_patch(karpenter_enabled):
    """Add PGO Karpenter patches"""
    if not karpenter_enabled:
        return
    # TODO(phase-4): hardcoded microservice path; replace with config-driven adapter.
    from gitops_mcp.manifest.generator import _MICROSERVICE_PREFIX
    kustomization_file = f"{ro.CLUSTER_STATE_REPO_LOC}/{_MICROSERVICE_PREFIX}pingfederate/{ro.PRIMARY_REGION}/kustomization.yaml"

    with open(kustomization_file, "a") as f:
        f.write("\n\n")

    kustomization = ro.read_yaml(kustomization_file)
    pgo_karp_patch = ro.read_yaml("input/pgo-karp-patch.yaml")

    if "patchesJson6902" in list(kustomization[0].keys()):
        kustomization[0]["patchesJson6902"].extend(pgo_karp_patch[0]["patchesJson6902"])
    else:
        kustomization[0]["patchesJson6902"] = pgo_karp_patch[0]["patchesJson6902"]

    ro.write_yaml(kustomization, kustomization_file)


def update_pgo_child_patches():
    """Disable Provisioning and Monitoring from child regions"""
    for region in ro.REGIONS:
        if region != ro.PRIMARY_REGION:
            two_spaces = "  "
            uncomment = "- ../base/ping-cloud/pingfederate/provisioning/remove-from-secondary-patch.yaml"
            uncomment_dashb = "- ../base/cluster-tools/monitoring/remove-pgo-dashboard-from-secondary-patch.yaml"
            kustomization_file = (
                f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/{region}/kustomization.yaml"
            )
            comment = "#"
            ro.replace_text(
                kustomization_file, f"{comment}.*{uncomment}", f"{uncomment}"
            )
            ro.replace_text(
                kustomization_file,
                f".*{uncomment_dashb}",
                f"{two_spaces}{uncomment_dashb}",
            )


def remove_pgo_from_secondary(location):
    os.system(f"rm -f {location}/remove-pgo-from-secondary.yaml")
    try:
        with open(f"{location}/kustomization.yaml", "r") as f:
            lines = f.readlines()
        with open(f"{location}/kustomization.yaml", "w") as f:
            for line in lines:
                if "remove-pgo-from-secondary.yaml" not in line:
                    f.write(line)
    except Exception:
        pass


def enable_pgo():
    remove_pgo_from_secondary(
        f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/custom-resources"
    )

    if len(ro.REGIONS) > 1:
        os.system(
            f"cp input/remove-from-secondary-patch.yaml {ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/ping-cloud/pingfederate/provisioning"
        )

    for region in ro.REGIONS:
        if region != ro.PRIMARY_REGION:
            remove_pgo_from_secondary(
                f"{ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/{region}"
            )

    os.system(
        f"mv output/pgo-kustomization.yaml {ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/pgo/kustomization.yaml"
    )
    os.system(
        f"mv output/monitoring-kustomization.yaml {ro.CLUSTER_STATE_REPO_LOC}/k8s-configs/base/cluster-tools/monitoring/pgo/kustomization.yaml"
    )

    # Enable PGO Provisioning in CSR/values-files/base/values.yaml
    ro.replace_text(
        ro.BASE_VALUES_FILE, "pfProvisioningEnabled:.*", "pfProvisioningEnabled: true"
    )
