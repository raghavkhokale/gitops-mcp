---
name: p1as:health
description: Health snapshot for a customer environment — pods, ArgoCD, OpenSearch, drift, recent issues.
when_to_use: |
  Trigger when: the user asks "is X healthy?", "what's wrong with axa-dev?", "give me a status report on X",
  or wants a quick green/yellow/red summary of a customer environment.
---

# /p1as:health

Full customer-environment health snapshot.

**Input**: `<customer> <env>` (e.g., "axa dev", "axa-dev", "axa prod").

## What To Do

1. Call `mcp__server__p1as_query(question)` with the user's original question.

2. Call `mcp__server__customer_status(customer, environment)` — pods, ArgoCD sync status, OpenSearch health.

3. If any pod is CrashLoopBackOff, Pending, or OOMKilled, OR ArgoCD is OutOfSync:
   - Call `mcp__server__customer_gotchas(customer)` for known issues
   - Dispatch `@"p1as:cluster (agent)"` to fetch recent error logs for affected pods

4. Call `mcp__server__drift_detect(customer, environment)` — compare git desired state vs running state.

5. Search Glean for open `P1ASSD` tickets: `project = P1ASSD AND text ~ "<customer>" AND statusCategory != Done`.

6. Summarize as **green / yellow / red**:
   - **Green** — all pods Running, ArgoCD Synced, no drift, no open critical tickets
   - **Yellow** — minor issues (non-critical pods restarting, minor drift, warning-level tickets)
   - **Red** — critical pods down, ArgoCD OutOfSync with errors, significant drift, open P1 tickets

   List healthy components first, degraded ones with brief explanation and suggested next step.

**Read-only.** No mutations. For remediation, use `/p1as:patch`, `/p1as:rotate-secrets`, or `/p1as:debug`.
