## What To Do

This is the **direct preview** of the underlying `mcp__server__secret_cert_host` MCP tool. It surfaces what the operation would do, but **does NOT** modify any files, commit, push, or create a PR/MR.

For any actual change, **use the /p1as:rotate-secrets workflow skill instead** — it follows CLAUDE.md **Workflow B: Repository / Cluster modification** end-to-end (read state → construct from actual CSR + user intent → ticket+branch → local change → diff review → commit/push/MR). Per the "Source-of-Truth matrix" in CLAUDE.md Universal Rules, every value in a constructed change must trace back to an authoritative source.

If the user invoked this operation skill directly:

1. **First, gather context per CLAUDE.md Workflow A:**
   - `mcp__server__csr_read(customer, env, 'k8s-configs/base/custom-patches.yaml')` — current state
   - `mcp__server__csr_read(customer, env, 'k8s-configs/<env>/env_vars')` — env-specific config
   - `mcp__server__csr_list(customer, env, 'k8s-configs/base/custom-resources')` — discover related resources
2. **Then call `mcp__server__secret_cert_host(...)`** to surface the preview. Show it to the user with the explicit caveat per CLAUDE.md "Anti-hallucination": every field needs a traceable source.
3. **Do NOT call `mcp__server__secret_cert_host_confirm`** — that bundles file-write + commit + push + MR into one step, which violates Workflow B per CLAUDE.md.
4. Route the user to /p1as:rotate-secrets for the full ceremony:
   > "To actually apply this, use /p1as:rotate-secrets. It follows the step-by-step Workflow B from CLAUDE.md (read state → construct → ticket+branch → diff review → MR). Want me to start it?"
