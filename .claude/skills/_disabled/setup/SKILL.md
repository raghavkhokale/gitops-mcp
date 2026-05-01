---
name: p1as:setup
description: Verify and tune the engineer's local env — Teleport, AWS, Atlassian MCP, kubeconfig.
when_to_use: |
  Trigger when: the user wants to check or fix their local p1as-mcp setup. Signals: "setup", "check my auth",
  "teleport not working", "aws auth", "configure my environment", "verify setup", "p1as setup".
---

# /p1as:setup

Verify and tune the engineer's local environment for p1as-mcp workflows.

**Input** (optional): `--check` for read-only verification only, or a specific provider to check (teleport, aws, atlassian).

## What To Do

1. Call `mcp__server__p1as_query(question)` with the user's original question.

2. **Check auth status** — `mcp__server__auth_status()`:
   - Reports Teleport, AWS, and Atlassian session state
   - Shows which providers are active, expired, or not configured

3. For each provider that is expired or not configured:

   **Teleport:**
   - Run `tsh status` to check current state
   - If not logged in: `tsh login --proxy=teleport.auth.forgeblocks.com:443 teleport.auth.forgeblocks.com --auth=PingOne`
   - Verify: `tsh kube ls --format json` should list clusters

   **AWS:**
   - Check: `aws sts get-caller-identity --profile <profile>`
   - If expired: `saml2aws login --profile <profile>` (or `mcp__server__auth_login(providers=["aws"])`)

   **Atlassian MCP:**
   - Verify `mcp__atlassian__*` tools are reachable
   - If not: confirm `.mcp.json` at repo root has the `atlassian` entry and restart the MCP session

4. **Verify kubeconfig** — confirm `KUBECONFIG` points to a valid file; Teleport may manage this automatically.

5. **Report setup status** as a checklist:
   - Teleport: active / expired / not configured
   - AWS: active (profile + account) / expired / not configured
   - Atlassian MCP: reachable / unreachable
   - Glean MCP: reachable / unreachable
   - kubeconfig: found / missing

6. If everything is green, suggest running `/p1as:health axa-dev` as a smoke test.
