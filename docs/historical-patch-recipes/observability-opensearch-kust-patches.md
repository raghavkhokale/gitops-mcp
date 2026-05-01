# Historical Patch Recipe: OpenSearch Observability Kustomization Patches (v1.19.2 + v2.0)

> **This is reference documentation, NOT tool input.**
> Use the patch workflow's read-then-construct pattern (see CLAUDE.md Workflow B +
> Source-of-Truth matrix) — do not paste this verbatim into `patch_kust` or any
> tool. Component URLs must be confirmed against the customer's platform version and
> the current state of `ping-cloud-base-patches` before use.

---

## Overview

Two version-specific kustomization component patches that add OpenSearch observability
components to the customer's kustomization. These patches add entries to
`k8s-configs/<primary_region>/kustomization.yaml` (the region-level kustomization,
NOT the base), enabling specific OpenSearch features via pre-built kustomize
components in `ping-cloud-base-patches`.

Both patches were applied as part of the OpenSearch upgrade procedure and enable:
- OSD (OpenSearch Dashboards) query CSV export capability
- OpenSearch authentication
- Graceful data-node drain on pod shutdown (prevents shard loss)
- (v2.0 only) OpenSearch alerting RBAC

---

## Recipe 1: v1.19.2 Components

### When used

Applied during upgrades to platform v1.19.2. Required when upgrading from a pre-1.19
stack (Elasticsearch) to OpenSearch, or when refreshing OpenSearch component versions
on an existing v1.19.2 cluster.

### Original snippet

```yaml
components:
- github.com/pingidentity/ping-cloud-base-patches//components/logging/osd_query_csv_patch_1_19_2
- github.com/pingidentity/ping-cloud-base-patches//components/logging/opensearch_enable_auth_patch_1_19_2
- github.com/pingidentity/ping-cloud-base-patches//components/logging/opensearch_drain_data_node_patch_1_19_2
```

**Target file:** `k8s-configs/<primary_region>/kustomization.yaml`
(not the base kustomization — the `add_kust_patch` logic for this patch type
detected the `observability-opensearch-kust-patch` prefix and used the region kust).

### Companion env-var change

The legacy `_do_patch_ops` method also set `OS_BOOTSTRAP_IMAGE_TAG=v1.19.2.1` in
`k8s-configs/base/env_vars` when this patch was applied. Verify whether this env
var is still needed for the customer's current configuration before applying.

---

## Recipe 2: v2.0 Components

### When used

Applied during upgrades to platform v2.0. Adds an additional RBAC alerting component
compared to v1.19.2.

### Original snippet

```yaml
components:
- github.com/pingidentity/ping-cloud-base-patches//components/logging/osd_query_csv_patch_2_0
- github.com/pingidentity/ping-cloud-base-patches//components/logging/opensearch_enable_auth_patch_2_0
- github.com/pingidentity/ping-cloud-base-patches//components/logging/opensearch_drain_data_node_patch_2_0
- github.com/pingidentity/ping-cloud-base-patches//components/logging/opensearch_alert_rbac_patch_2_0
```

**Target file:** `k8s-configs/<primary_region>/kustomization.yaml`

### Companion env-var change

The legacy `_do_patch_ops` method set `OS_BOOTSTRAP_IMAGE_TAG=v2.0.2` for v2.0.
Verify necessity before applying.

---

## What to verify against the customer's actual state before applying

1. **Platform version.** Confirm which version the customer is targeting:
   ```
   csr_read(customer, env, 'k8s-configs/base/env_vars')
   ```
   Use v1.19.2 components for v1.19.x, v2.0 components for v2.0.x. Do not mix.

2. **Component URLs are still valid.** The `ping-cloud-base-patches` repository
   may rename or remove components between platform versions. Before applying,
   search or clone `ping-cloud-base-patches` to confirm the paths exist at `main`.

3. **Check for existing components** in the region kustomization:
   ```
   csr_read(customer, env, 'k8s-configs/<primary_region>/kustomization.yaml')
   ```
   If some components are already listed, add only the missing ones.

4. **Primary region.** The target file is region-specific — confirm the customer's
   primary region from the CSR env_vars (`PRIMARY_REGION`) before constructing the
   patch.

5. **OS_BOOTSTRAP_IMAGE_TAG env var.** Confirm whether this variable is needed in
   the customer's `env_vars` by checking the current value and comparing against
   the upgrade runbook for the target version. Do not blindly set it without
   confirming the OpenSearch bootstrap job references it.
