# Historical Patch Recipe: OpenSearch Hot-Node Memory + JVM Heap Fix (v1.19)

> **This is reference documentation, NOT tool input.**
> Use the patch workflow's read-then-construct pattern (see CLAUDE.md Workflow B +
> Source-of-Truth matrix) — do not paste this verbatim into `patch_custom` or any
> tool. The values below are illustrative from a past engagement; the correct values
> for a given customer must be read from the customer's live cluster or CSR state.

---

## What this snippet does

Patches the `OpenSearchCluster` custom resource (kind `OpenSearchCluster`,
`opensearch.opster.io/v1`) to set JVM heap size and memory requests/limits on the
**hot** node pool. This was used to resolve hot-node out-of-memory kills (OOMKilled
pods) in clusters running OpenSearch via the Opster operator on platform v1.19.

The patch targets the `nodePools` entry whose `component` is `hot` and sets:
- `jvm`: `-Xmx<heap>g -Xms<heap>g` — both flags must match; mismatched Xmx/Xms
  causes the JVM to GC more aggressively and can hide memory pressure.
- `resources.requests.memory` and `resources.limits.memory` — set to the same
  value (no burst headroom) because OpenSearch's off-heap memory usage is bounded
  separately by `indices.memory.index_buffer_size`.

**Critical detail:** The JVM heap should be set to approximately **50% of the pod's
memory limit**, never above 31 GB (above 31 GB compressed OOPs are disabled,
causing a significant JVM overhead increase). The team historically used
`heap = memory / 2` with both values as integers in Gi.

---

## When the team historically used this

- Platform v1.19.x clusters where OpenSearch hot nodes were OOMKilling under query
  or indexing load.
- After an upgrade from v1.18 → v1.19 that increased default indexing throughput
  without adjusting node pool sizing.
- Also applied when Confluence or a Jira P1ASSD ticket reported OpenSearch
  pod restarts / circuit-breaker trips in a customer's dev or prod environment.

---

## Original snippet (v1.19, variable placeholders shown)

```yaml
apiVersion: opensearch.opster.io/v1
kind: OpenSearchCluster
metadata:
  name: opensearch-cluster
spec:
  nodePools:
    - component: hot
      jvm: -Xmx{{heap}}g -Xms{{heap}}g
      resources:
        requests:
          memory: {{memory}}Gi
        limits:
          memory: {{memory}}Gi
```

`{{heap}}` and `{{memory}}` were Jinja2 template variables formerly substituted by
the legacy `beops patch` CLI. The right values must be determined from the customer's
cluster (see verification steps below).

---

## What to verify against the customer's actual state before applying

1. **Confirm the resource name and namespace.** The `OpenSearchCluster` CR name may
   differ across customers. Run:
   ```
   kubectl get opensearchcluster -A
   ```
   and confirm the name is `opensearch-cluster` (or whatever name is in the CSR's
   `custom-resources/` directory for this customer).

2. **Read the customer's current node pool sizing** from the live cluster:
   ```
   kubectl get opensearchcluster opensearch-cluster -n elastic-stack-logging -o yaml
   ```
   This shows the current `jvm`, `resources`, and all node pool names. The `component`
   field in the patch must exactly match the node pool name in the CR — do not assume
   `hot` without verifying.

3. **Determine the correct heap and memory values.** Typical safe values are
   `heap = memory / 2` where `memory` is the per-node memory limit in Gi. Confirm the
   available node size from the customer's EKS node group (check SSM or AWS console)
   before choosing values.

4. **Check if a similar patch already exists** in the CSR:
   ```
   csr_read(customer, env, 'k8s-configs/base/custom-patches.yaml')
   ```
   If an OpenSearch CR patch is already present, extend it rather than adding a
   duplicate; duplicate CR names in `custom-patches.yaml` cause a kustomize error.

5. **Platform version.** This recipe was written for v1.19. On v2.0+, OpenSearch
   node pool configuration may be exposed through the observability microservice's
   Helm chart values instead — check `p1as-observability/<region>/values-files/`
   before reaching for a CR patch.

---

## Reference: related kust-patch recipes

See `observability-opensearch-kust-patches.md` in this directory for the
corresponding kustomization component patches that were applied alongside this
custom patch in the v1.19 and v2.0 upgrade cycles.
