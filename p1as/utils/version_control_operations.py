from . import repo_operations as ro


# will likely need update when moving to github
def create_merge_requests():
    """
    Description: Create CSR and PR merge requests
    Version: N/A
    """

    print("\nCreating CSR and PR merge requests ...")

    commit_msg = f"Upgrade {ro.TENANT} {ro.CDE} to {ro.VERSION}"
    merge_requests = []

    if csr_mr := ro.create_merge_request(commit_msg, ro.CLUSTER_STATE_REPO_LOC):
        merge_requests.append(csr_mr)

    if pr_mr := ro.create_merge_request(commit_msg, ro.PROFILE_REPO_LOC):
        merge_requests.append(pr_mr)

    if merge_requests:
        ro.output_merge_requests(commit_msg, merge_requests)
