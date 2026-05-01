# Historical Patch Recipe: Elasticsearch Warm Node Storage Resize (v1.18)

> **This is reference documentation, NOT tool input.**
> Use the patch workflow's read-then-construct pattern (see CLAUDE.md Workflow B +
> Source-of-Truth matrix) — do not paste this verbatim into `patch_custom` or any
> tool. The storage class name, StatefulSet name, and volume size must be read from
> the customer's actual CSR and cluster state.

---

## What this snippet does

Patches the `es-cluster-warm` StatefulSet's `volumeClaimTemplates` to set the
storage request for the `data-warm` PVC to a customer-specific size, using the
`elasticsearch-sc1` storage class (AWS SC1 HDD — cost-effective for warm/cold
data with lower IOPS requirements).

This was the mechanism for adjusting warm-tier Elasticsearch storage on platform
v1.18 before OpenSearch replaced the Elasticsearch stack.

---

## When the team historically used this

- Platform v1.18.x clusters where the default warm node storage was too small
  (filling up and causing Elasticsearch to go read-only or drop shards).
- After a customer's data volume grew beyond the initial warm tier allocation.
- Before migrating to OpenSearch (v1.19+), after which this StatefulSet no longer
  exists and warm-tier storage is managed differently.

**Note:** On platform v1.19+, Elasticsearch is replaced by OpenSearch. This patch
applies only to v1.18.x. If you are on v1.19+, see the OpenSearch recipes instead.

---

## Original snippet (v1.18, variable placeholder shown)

```yaml
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: es-cluster-warm
  namespace: elastic-stack-logging
spec:
  volumeClaimTemplates:
  - metadata:
      name: data-warm
      labels:
        app: elasticsearch
    spec:
      accessModes:
      - ReadWriteOnce
      storageClassName: elasticsearch-sc1
      resources:
        requests:
          storage: {{storage}}
```

`{{storage}}` was a Jinja2 template variable substituted by the legacy `beops patch`
CLI. The correct value (e.g. `500Gi`, `1Ti`) must be determined from customer
capacity requirements, not assumed from this template.

---

## What to verify against the customer's actual state before applying

1. **Platform version.** Confirm the customer is on v1.18.x, not v1.19+. Check:
   ```
   csr_read(customer, env, 'k8s-configs/base/env_vars')
   ```
   Look for `PLATFORM_VERSION` or `K8S_GIT_BRANCH`. If v1.19+, stop — this patch
   does not apply.

2. **Confirm the StatefulSet exists.** Kubernetes StatefulSet VolumeClaimTemplates
   are immutable once the StatefulSet is created — you cannot patch them in-place;
   the StatefulSet must be deleted and recreated (data is preserved if PVCs are
   kept). Confirm the current storage size first:
   ```
   kubectl get statefulset es-cluster-warm -n elastic-stack-logging -o yaml
   ```
   and
   ```
   kubectl get pvc -n elastic-stack-logging -l app=elasticsearch
   ```

3. **Storage class availability.** Confirm `elasticsearch-sc1` exists in the cluster:
   ```
   kubectl get storageclass elasticsearch-sc1
   ```

4. **Determine the correct storage value** from the customer's capacity ticket or
   current PVC utilization:
   ```
   kubectl exec -n elastic-stack-logging <warm-pod> -- df -h /usr/share/elasticsearch/data
   ```

5. **CSR state.** Check if this StatefulSet patch already exists:
   ```
   csr_read(customer, env, 'k8s-configs/base/custom-patches.yaml')
   ```

6. **StatefulSet recreation procedure.** If the PVC template change requires
   StatefulSet recreation, coordinate with the customer — this is a potentially
   disruptive operation and requires a maintenance window or careful pod-by-pod
   replacement. Do not apply without engineering sign-off.
