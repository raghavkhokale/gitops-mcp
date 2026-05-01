# Historical Patch Recipe: Cluster Autoscaler Hotfixes (EKS + AZ Balance)

> **This is reference documentation, NOT tool input.**
> Use the patch workflow's read-then-construct pattern (see CLAUDE.md Workflow B +
> Source-of-Truth matrix) — do not paste this verbatim into `patch_kust` or any
> tool. The targets and values below are from past engagements; verify against the
> customer's actual CSR and cluster state before constructing any patch.

---

## Overview

Two separate kustomization patches targeting the `cluster-autoscaler` Deployment
in the `kube-system` namespace. They address two related but distinct autoscaler
issues on EKS. Both patches add command-line flags to the autoscaler container.

---

## Recipe 1: AZ Balance Fix (`az-hotfix-clusterautoscaler-kust-patch`)

### What it does

Adds `--balance-similar-node-groups=true` to the cluster-autoscaler Deployment's
command. This flag tells the autoscaler to keep similar node groups (same instance
type, same launch template, different AZs) at equal capacity, preventing AZ
imbalance after scale-down events.

### When historically used

Applied to customers whose EKS cluster experienced skewed AZ distribution after
heavy scale-down: the autoscaler would consolidate nodes into one or two AZs,
causing scheduling failures for pods with anti-affinity rules spanning AZs, and
making the cluster vulnerable to AZ-level spot interruption.

### Original snippet

```yaml
patches:
- target:
    kind: Deployment
    name: cluster-autoscaler
    namespace: kube-system
  patch: |
    - op: add
      path: /spec/template/spec/containers/0/command/-
      value: "--balance-similar-node-groups=true"
```

**WARNING (from original template):** Manual patch. Remove when upgrading customer —
refer to upgrade documentation regarding manual patches.

---

## Recipe 2: EKS 1.30+ Zone-ID Label Ignore Fix (`eks-hotfix-clusterautoscaler-kust-patch`)

### What it does

Adds `--balancing-ignore-label=topology.k8s.aws/zone-id` to the autoscaler command.

As of EKS 1.30, AWS automatically adds the label `topology.k8s.aws/zone-id` to
nodes. The cluster-autoscaler version shipped with platform v1.18.2 does not know
to ignore this label when computing "similar node groups" — it treats nodes in
different zones as dissimilar, breaking the `--balance-similar-node-groups` logic
(Recipe 1 above) and causing over-provisioning.

This patch is a companion to Recipe 1: both flags are needed on EKS 1.30+ to
correctly balance node groups.

### When historically used

Applied on EKS clusters upgraded to Kubernetes 1.30+ running platform ≤ v1.18.x.
The symptom was that `--balance-similar-node-groups=true` alone was not preventing
AZ skew after scale-down, or the autoscaler was provisioning new nodes unnecessarily
because it treated existing nodes in the same node group as "dissimilar."

### Original snippet

```yaml
patches:
  - target:
      kind: Deployment
      name: cluster-autoscaler
    patch: |
      # New label automatically added to node groups as of EKS 1.30 onwards - ignore it
      # in order to make sure each node group is treated similarly for scale-up,
      # in combination with "--balance-similar-node-groups=true"
      - op: add
        path: /spec/template/spec/containers/0/command/-
        value:
          "--balancing-ignore-label=topology.k8s.aws/zone-id"
```

**WARNING (from original template):** Manual patch. Remove when upgrading customer —
refer to upgrade documentation regarding manual patches.

---

## What to verify against the customer's actual state before applying

1. **EKS version.** Confirm the customer's Kubernetes version (from SSM or `aws eks
   describe-cluster`). Recipe 2 is only relevant on EKS 1.30+.

2. **Cluster-autoscaler version.** Check the autoscaler Deployment's image tag:
   ```
   kubectl get deployment cluster-autoscaler -n kube-system -o jsonpath='{.spec.template.spec.containers[0].image}'
   ```
   Confirm that `--balancing-ignore-label` is a supported flag for this version
   (it was added in autoscaler v1.29+).

3. **Existing flags.** Read the current autoscaler command to avoid adding a
   duplicate flag:
   ```
   kubectl get deployment cluster-autoscaler -n kube-system -o yaml
   ```
   If `--balance-similar-node-groups` is already present, only Recipe 2 may be needed.

4. **CSR custom patches.** Check for existing autoscaler patches:
   ```
   csr_read(customer, env, 'k8s-configs/base/custom-patches.yaml')
   ```
   and
   ```
   csr_read(customer, env, 'k8s-configs/base/kustomization.yaml')
   ```

5. **Namespace.** The `kube-system` namespace is standard for EKS cluster-autoscaler,
   but the AZ recipe includes the namespace field while the EKS recipe omits it
   (relying on the Deployment name alone). If the customer's autoscaler lives in a
   different namespace, both targets need updating.

6. **Upgrade lifecycle.** Per the original comment: these patches are temporary.
   Flag the customer's upgrade ticket to remove these patches when the next platform
   upgrade ships a newer autoscaler chart that handles these cases natively.
