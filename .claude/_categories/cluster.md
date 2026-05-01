<!-- BEGIN CATEGORY: cluster -->
<!-- This file is multi-section. Sub-sections marked with
     <!-- SECTION: <name>:START --> / <!-- SECTION: <name>:END --> get spliced
     into matching <!-- CATEGORY:cluster:<name>:START/END --> markers in
     CLAUDE.md by scripts/toggle-category.sh enable cluster. -->

<!-- SECTION: docs:START -->
## Teleport / AWS Auth Quickstart

```bash
# Teleport login (PingOne SSO)
tsh login --proxy=teleport.auth.forgeblocks.com:443 teleport.auth.forgeblocks.com --auth=PingOne

# Connect to a cluster (or use mcp__server__cluster_connect)
tsh kube login <cluster-name>
tsh kube ls --format json   # list available clusters

# AWS (saml2aws, PlatformAssumedRole)
saml2aws login --profile <profile>
aws sts get-caller-identity --profile <profile>

# Or use the MCP tool
mcp__server__auth_login(providers=["teleport", "aws"])
mcp__server__auth_status()
```

---

## Kubernetes Cluster Reference

**Access:** all clusters via Teleport proxy `teleport.auth.forgeblocks.com:443` (PingOne SSO auth).

**AWS region mapping:**
| P1AS region | AWS region |
|---|---|
| us1 | us-east-2 |
| us2 | us-west-2 |
| eu1 | eu-central-1 |
| eu2 | eu-west-1 |
| au1 | ap-southeast-2 |
| au2 | ap-southeast-4 |
| sg1 | ap-southeast-1 |
| ca1 | ca-central-1 |

**Key namespaces:**
- `ping-cloud` — PingFederate, PingDirectory, PingAccess, PingDataSync pods
- `argocd` — ArgoCD server and apps (`kubectl get apps -n argocd`, not `argocd` CLI)
- `elastic-stack-logging` — OpenSearch/Elasticsearch
- `ingress-nginx-public` / `ingress-nginx-private` — ingress controllers
- `cert-manager`, `kube-system`, `prometheus`, `newrelic`, `external-dns`

**Environment → branch mapping:** `dev=dev`, `test=test`, `stage=stage`, `prod=master`, `customer-hub=customer-hub`

**Platform tools:** Kustomize ≤v2.0 → 5.0.3, ≥v2.1 → 5.5.0. Helm 3.17.3.
<!-- SECTION: docs:END -->

<!-- SECTION: k8s_safety:START -->
## Kubernetes Cluster Safety

Any command that modifies, writes to, or deletes resources in a Kubernetes
cluster MUST require explicit confirmation, even if auto_approve is set to true.

Destructive/mutating kubectl operations include but are not limited to:
- `kubectl delete`
- `kubectl apply`
- `kubectl patch`
- `kubectl scale`
- `kubectl exec`
- `kubectl edit`
- `kubectl create`
- `kubectl replace`
- `kubectl set`
- `kubectl label` (modifying)
- `kubectl annotate` (modifying)
- `kubectl taint`
- `kubectl cordon` / `kubectl uncordon`
- `kubectl drain`
- `kubectl rollout restart`
- `kubectl rollout undo`

For ALL of the above:
1. Show the exact command that will be run
2. Explain what it will do and what it will affect
3. Ask for explicit confirmation
4. Do NOT proceed without a clear "yes", "confirm", "go ahead", or equivalent

This applies even when:
- auto_approve or allow_all is enabled
- the user previously approved a similar command
- the operation seems routine or low-risk

Read-only operations (get, describe, logs, top, events, explain, version,
cluster-info, api-resources) do NOT require confirmation and can run freely.
<!-- SECTION: k8s_safety:END -->
<!-- END CATEGORY: cluster -->
