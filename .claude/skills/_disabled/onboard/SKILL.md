---
name: p1as:onboard
description: New-customer setup — clone repos, enable endpoints, create cert-host secret, verify environment status.
when_to_use: |
  Trigger when: the user wants to onboard a new P1AS customer — set up their repos, configure endpoints,
  provision initial secrets, and verify the environment is healthy. Signals: "onboard", "new customer",
  "set up customer X", "provision X".
---

# /p1as:onboard

New-customer setup workflow.

**Input**: Customer name and environment (e.g., "onboard newcustomer dev"). Optionally: cert file path, SSO config.

## What To Do

1. Call `mcp__server__p1as_query(question)` with the user's original question.

2. Gather customer info and confirm it exists in the GA Environments Report (via Glean).

3. **Clone repos** — `mcp__server__repo_clone(customer)`:
   - Clones cluster-state-repo and profile-repo to `~/pingcloud/customers/<customer>/`
   - If already cloned, pulls latest changes

4. **Enable endpoints** — `mcp__server__customer_enable_endpoint(customer, environment)`:
   - Show the preview and ask for explicit confirmation before proceeding

5. **Create cert-host secret** (if cert path provided) — `mcp__server__secret_cert_host(customer, environment, cert_path)`:
   - Returns preview + execution_id
   - Show preview and ask for explicit confirmation
   - On approval, call `secret_cert_host_confirm(execution_id)`

6. **Verify status** — `mcp__server__customer_status(customer, environment)`:
   - Confirm pods Running, ArgoCD Synced, no critical issues

7. Report onboarding summary: what was done, what's healthy, any open issues to address.

**All mutations require explicit user confirmation before execution.** Show previews, wait for approval.
