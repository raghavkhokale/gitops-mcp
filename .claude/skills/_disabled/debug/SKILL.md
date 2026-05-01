---
name: p1as:debug
description: Incident triage for a customer environment — log spelunking, drift check, Jira correlation, optional fix.
when_to_use: |
  Trigger when: the user reports something broken — a failing pod, CrashLoopBackOff, OOMKilled, ArgoCD OutOfSync,
  a named error message, or any observed symptom in a customer environment — and wants the cause tracked down.
---

# /p1as:debug

Incident triage with specialist agents — log scan + drift check + Jira correlation, optional fix.

**Input**: Customer + env + symptom description (e.g., "axa dev — pingfederate pods CrashLoopBackOff since this morning").

## What To Do

1. Call `mcp__server__p1as_query(question)` with the user's original question.

2. Ask whether to apply a fix if one is found, using AskUserQuestion:
   - **Diagnose and fix** — find root cause and apply a remediation (patch, secret rotation, etc.)
   - **Diagnose only** — report findings, let the engineer decide

3. Dispatch `@"p1as:cluster (agent)"` for log spelunking:
   - Connect to the cluster: `mcp__server__cluster_connect(customer, environment)`
   - Scan recent logs for affected pods across relevant namespaces
   - Check ArgoCD sync status: `kubectl get apps -n argocd`
   - Check events: `kubectl get events -n ping-cloud --sort-by='.lastTimestamp'`

4. In parallel, dispatch `@"p1as:drift-reconciler (agent)"` to check for configuration drift:
   - `mcp__server__drift_detect(customer, environment)`
   - Correlate drift with the observed symptom

5. Correlate with Jira/Confluence:
   - Search Glean for open `P1ASSD` tickets matching the customer + symptom
   - Check `mcp__server__customer_gotchas(customer)` for known issues

6. Present a triage report:
   - Root cause hypothesis (with evidence)
   - Relevant log excerpts (errors, restarts, OOM signals)
   - Drift findings if any
   - Matching Jira tickets or gotchas

7. If **diagnose and fix** mode and root cause is confirmed:
   - For config/patch issues: use `/p1as:patch` flow (show preview, get approval)
   - For secret issues: use `/p1as:rotate-secrets` flow
   - For drift: use `drift_reconcile` (approval-gated)

**All destructive steps require explicit user confirmation.** Never call `*_confirm` variants without approval.
