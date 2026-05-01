---
name: p1as:cluster-connect
description: Connect to a customer's Kubernetes cluster via Teleport.
when_to_use: |
  Use this skill to invoke the `cluster_connect` operation directly.
  Trigger when the user asks specifically about cluster connect or when a workflow skill
  delegates this specific operation.
---

# /p1as:cluster-connect

Connect to a customer's Kubernetes cluster via Teleport.

**MCP tool:** `mcp__server__cluster_connect`

## What To Do

1. Call `mcp__server__cluster_connect(customer, environment, region)`.
2. Show the structured result to the user in a readable format.
3. Suggest next steps if applicable (e.g., related tools to call, follow-up actions).

