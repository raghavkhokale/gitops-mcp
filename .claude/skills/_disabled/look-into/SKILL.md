---
name: p1as:look-into
description: Read-only investigation of a customer environment, Jira ticket, or p1as system — no mutations.
when_to_use: |
  Trigger when: the user wants to understand something without changing anything. Signals:
  "look into X", "check X", "what's going on with Y", "read around X", "explain X", "investigate Y",
  or references a Jira ticket (P1ASSD-NNN, PDO-NNN) without asking to act on it.
---

# /p1as:look-into

Read-only investigation — status, gotchas, logs, Jira correlation. No mutations.

**Input**: Customer + env, a Jira ticket key, or a freeform question (e.g., "look into axa-dev", "what's going on with PROJ-1234", "why does axa have a custom ingress?").

## What To Do

1. Call `mcp__server__p1as_query(question)` with the user's original question to log the session.

2. Determine scope:
   - **Customer + env question** → go to step 3
   - **Jira ticket** → use `mcp__glean__*` to fetch the ticket, then correlate with customer env if applicable
   - **General question** → use `mcp__server__p1as_references(topic)` + Glean search as needed

3. For a customer environment investigation:
   - `mcp__server__customer_info(customer)` — regions, versions, feature flags
   - `mcp__server__customer_status(customer, environment)` — pods, ArgoCD, OpenSearch health
   - If status shows issues or the question is about upgrade gotchas: `mcp__server__customer_gotchas(customer)`
   - For log-level questions, dispatch `@"p1as:cluster (agent)"` with a focused query

4. Correlate with Jira/Confluence if relevant:
   - Search Glean MCP for open `P1ASSD` tickets matching the customer
   - Read any linked gotcha Confluence pages

5. Report findings as a concise summary: what's healthy, what's degraded, relevant Jira context, and open questions. Cite sources.

**No mutations, no approvals, no cluster_exec.** Read-only only.
