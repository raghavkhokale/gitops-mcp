# Historical Patch Recipe: PingAccess Certificate Validation Kustomization Patch

> **This is reference documentation, NOT tool input.**
> Use the patch workflow's read-then-construct pattern (see CLAUDE.md Workflow B +
> Source-of-Truth matrix) — do not paste this verbatim into `patch_kust` or any
> tool. The component URLs must be verified against the current state of
> `ping-cloud-base-patches` and the customer's PingAccess / PingAccess-WAS
> deployment before constructing any patch.

---

## Overview

Two kustomization component patches that enable the PingAccess and
PingAccess-WAS certificate synchronization / verification job. There are two
variants: one for standard environments and one for the `customer-hub` environment.

These patches add entries to the base kustomization (`k8s-configs/base/kustomization.yaml`)
that pull in a pre-built kustomize component from `ping-cloud-base-patches` at the
`main` ref. The component deploys a job/cronjob that validates TLS certificates
between PingAccess admin and engine nodes.

The legacy `_do_patch_ops` method also copied an `engine-utils.sh` hook script
into the profile-repo at `profiles/pingaccess/hooks/util/engine-utils.sh` and
created a separate MR in the profile-repo. This was required for the cert
verification job to have the necessary utilities available on the PA engine.

---

## Recipe 1: Standard (non-customer-hub) environments

### When used

Applied when the team needed to enable PA admin→engine certificate synchronization
for a standard environment (dev, test, stage, prod) to resolve cert-validation
failures between PA admin and engine.

### Original snippet

```yaml
components:
# Deploy PingAccess and PingAccess-WAS Cert Verification Job
- github.com/pingidentity/ping-cloud-base-patches/components/pingaccess/sync_admin_engine_certs_patch/pingaccess?ref=main
- github.com/pingidentity/ping-cloud-base-patches/components/pingaccess/sync_admin_engine_certs_patch/pingaccess-was?ref=main
```

**Target file:** `k8s-configs/base/kustomization.yaml`

---

## Recipe 2: Customer-hub environment

### When used

Applied to the `customer-hub` environment, which has a different PingAccess topology
(only PingAccess-WAS, no standalone PingAccess admin in the same namespace). The
customer-hub variant includes only the `pingaccess-was` component.

### Original snippet

```yaml
components:
# Deploy PingAccess and PingAccess-WAS Cert Verification Job
- github.com/pingidentity/ping-cloud-base-patches/components/pingaccess/sync_admin_engine_certs_patch/pingaccess-was?ref=main
```

**Target file:** `k8s-configs/base/kustomization.yaml` (for `customer-hub` branch)

---

## Companion: profile-repo change

The legacy `add_kust_patch` implementation for this patch also:
1. Copied `engine-utils.sh` from `p1as/templates/scripts/engine-utils.sh` into the
   profile-repo at `profiles/pingaccess/hooks/util/engine-utils.sh`.
2. Created a second MR in the profile-repo for this file.

When constructing this patch today, verify whether the profile-repo already contains
this hook (read the profile-repo CSR equivalent file). If it's missing, a separate
profile-repo change is needed alongside the kustomization patch.

---

## What to verify against the customer's actual state before applying

1. **PingAccess deployment.** Confirm that PingAccess and/or PingAccess-WAS are
   deployed in this environment. Some customers run PA, some PA-WAS, some both.
   Read the CSR base kustomization to confirm which PA components are referenced:
   ```
   csr_read(customer, env, 'k8s-configs/base/kustomization.yaml')
   ```

2. **Component URLs are still valid.** The `ping-cloud-base-patches` repo evolves.
   Confirm that the `sync_admin_engine_certs_patch` path at `main` still exists and
   refers to the correct version for this customer's platform.

3. **Existing components.** Check whether the PA cert validation components are
   already in the kustomization:
   ```
   csr_read(customer, env, 'k8s-configs/base/kustomization.yaml')
   ```

4. **Customer-hub check.** For the `customer-hub` environment, confirm the topology:
   does it run PA-WAS only? Check the env_vars and any PA-specific custom resources
   before assuming the customer-hub variant applies.

5. **Profile-repo state.** Check whether `engine-utils.sh` is already present in the
   profile-repo:
   ```
   # Clone or inspect: profiles/pingaccess/hooks/util/engine-utils.sh
   ```
   If present, no profile-repo change is needed. If absent, a separate MR in the
   profile-repo is required — coordinate this timing with the CSR MR.

6. **Root cause.** PA cert validation errors can have multiple causes. Before
   applying this patch, confirm that the cert verification job is actually what's
   needed (check the customer's PA logs for "certificate" or "TLS" errors, or check
   the relevant Jira/Confluence ticket).
