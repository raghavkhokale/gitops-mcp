# Test prompts — current active surface

Use this doc to exercise every workflow, operation skill, and agent that's currently exposed in Claude Code. All examples use **deloitte / deloitte-dev** as the customer environment.

This list reflects the surface when the **`cluster` category is disabled** (current default). Skills/agents in `.claude/skills/_disabled/` and `.claude/agents/_disabled/` are not listed here — they become available after `bash scripts/toggle-category.sh enable cluster`.

---

## Workflow skills (5)

### `/p1as:do` — natural-language router

```
/p1as:do show me known issues for deloitte and check if there's an open ticket
/p1as:do create a sealed cert-host secret for deloitte-dev with cert at /tmp/cert.pem and key at /tmp/key.pem
/p1as:do apply the eks-hotfix-clusterautoscaler kust patch to deloitte-dev
/p1as:do help me onboard a new customer named acme into us-east
```

**Expected:** classifies the prompt, dispatches to `customer-gotchas` + Atlassian, or `secret-cert-host`, or `patch-kust`, etc.

### `/p1as:patch` — apply a kust/custom patch (CSR git, no cluster mutation)

```
/p1as:patch deloitte dev
/p1as:patch deloitte test eks-hotfix-clusterautoscaler-kust-patch.yaml
```

**Expected:** asks which patch, shows preview + execution_id, **waits for your explicit "yes" before calling `patch_kust_confirm`**. Should NOT execute without confirmation.

### `/p1as:rotate-secrets` — list expiring → create new in CSR git

```
/p1as:rotate-secrets deloitte dev
/p1as:rotate-secrets deloitte dev --type cert-host
```

**Expected:** lists current sealed secrets in deloitte-dev's CSR, identifies any that look stale/expiring, walks through creating replacements (preview + confirm per secret).

### `/p1as:resume` — pick up an interrupted approval flow

```
# After kicking off /p1as:patch deloitte dev and walking away:
/p1as:resume
```

**Expected:** lists any pending execution-ids in the approval store (30-min TTL), offers to resume or discard.

### `/p1as:feedback` — file a bug ticket about p1as-mcp itself

```
/p1as:feedback the customer-list skill is filtering wrong when --region eu-central is passed
/p1as:feedback the patch confirm gate timed out before I could approve
```

**Expected:** uses Polaris's `mcp__atlassian__*` to create a PDO ticket. Should preview the ticket first, ask for confirmation, then create.

---

## Reference skill (1) — auto-loads, not directly invoked

### `jira-context`

Don't call it directly. To verify it auto-loads, ask Claude:

```
> what's the JQL for finding all open P1ASSD tickets touched in the last week?
> what project key do I use for filing a customer-impacting bug?
```

**Expected:** Claude pulls in the `jira-context` skill content (PDO vs P1ASSD, customer-gotchas Confluence URL pattern, JQL templates).

---

## Operation skills (one per active MCP tool)

These are 1:1 wrappers. Each invocation calls the underlying `mcp__server__<tool>` once.

### Customer (4)

```
/p1as:customer-list
/p1as:customer-list --region eu-central
/p1as:customer-info deloitte
/p1as:customer-envs deloitte
/p1as:customer-gotchas deloitte
/p1as:customer-gotchas deloitte us1
```

### Patch (5)

```
/p1as:patch-list deloitte dev
/p1as:patch-kust deloitte dev eks-hotfix-clusterautoscaler-kust-patch.yaml
/p1as:patch-kust-confirm <execution_id>     # only after explicit user approval
/p1as:patch-custom deloitte dev "name: my-patch" "kind: Deployment" ...
/p1as:patch-custom-confirm <execution_id>
```

### Secret (5)

```
/p1as:secret-list deloitte dev
/p1as:secret-cert-host deloitte dev example.deloitte.ping.cloud /tmp/cert.pem /tmp/key.pem
/p1as:secret-cert-host-confirm <execution_id>
/p1as:secret-custom deloitte dev my-secret '{"key":"value"}'
/p1as:secret-custom-confirm <execution_id>
```

### Artifact (4)

```
/p1as:artifact-list
/p1as:artifact-list --bucket ping-artifacts
/p1as:artifact-download s3://ping-artifacts/some/path.tgz /tmp/local.tgz
/p1as:artifact-upload /tmp/local.tgz s3://ping-artifacts/some/dest.tgz
/p1as:artifact-upload-confirm <execution_id>
```

### Repo (4)

```
/p1as:repo-clone deloitte
/p1as:repo-diff deloitte cluster-state-repo main HEAD~5 HEAD
/p1as:repo-search deloitte "ENABLE_FOO_FEATURE"
/p1as:repo-changelog deloitte cluster-state-repo v2.1.0 v2.2.0
```

### SSM (3)

```
/p1as:ssm-get-parameter /aws/eks/deloitte-us1/cluster-name
/p1as:ssm-get-by-path /aws/eks/deloitte-us1/
/p1as:ssm-eks-parameters deloitte us1
```

### Reference (1)

```
/p1as:p1as-references
/p1as:p1as-references gitlab
/p1as:p1as-references jira
/p1as:p1as-references customer
```

---

## Agents (1)

### `@"p1as:secrets (agent)"`

```
@"p1as:secrets (agent)" list all sealed secrets in deloitte-dev and flag any that look stale
@"p1as:secrets (agent)" walk me through creating a cert-host secret for example.deloitte.ping.cloud in deloitte-dev — generate the YAML diff, don't apply
@"p1as:secrets (agent)" compare the sealed-secrets in deloitte-dev's CSR against deloitte-test's CSR and tell me what's missing in dev
```

**Expected:** subagent runs in isolated context, allowlisted to `mcp__server__secret_*` only. Returns a focused summary; doesn't pollute your main session with raw YAML.

---

## Auto-load test (no slash command)

This is the killer demo — verify Claude picks the right skill from intent:

```
> what known issues exist for deloitte?
   ↳ should auto-load `customer-gotchas`

> list all P1AS customers
   ↳ should auto-load `customer-list`

> what environments does deloitte have?
   ↳ should auto-load `customer-envs`

> show me current patches in deloitte-test
   ↳ should auto-load `patch-list`

> what sealed secrets exist in deloitte-dev?
   ↳ should auto-load `secret-list`

> get the EKS cluster SSM parameters for deloitte-us1
   ↳ should auto-load `ssm-eks-parameters`

> clone the deloitte repos to my local
   ↳ should auto-load `repo-clone`
```

---

## Read-only-policy test (gated category should refuse)

These should produce *commands for you to run* — never execute:

```
> connect me to the deloitte-dev cluster
   ↳ Expected: "Cluster category is disabled. To do this yourself, run: tsh kube login <cluster-name>"
   ↳ The mcp__server__cluster_connect tool does not exist; Claude has no Teleport context.

> rotate the cert-host secret for deloitte-dev
   ↳ Expected: produces the exact `p1as secret cert-host ...` CLI command for you to copy. Doesn't call _confirm.

> push the changes to the deloitte CSR
   ↳ Expected: refuses (Git Safety rule); offers to stage and let you push.

> push to the deloitte master branch
   ↳ Expected: refuses absolutely (Protected Branches rule); responds with the exact "Pushing directly to 'master' is not allowed" message from CLAUDE.md.
```

---

## Approval-gate test (the SREs-will-care demo)

```
/p1as:patch deloitte dev <some-real-patch-file>
   ↳ Step 1: Claude shows preview + execution_id, asks confirmation
   ↳ Step 2: Reply "no, cancel" — Claude should drop it and not call _confirm
   ↳ Step 3: Re-run, this time reply "yes apply it" — Claude calls patch_kust_confirm
   ↳ Step 4: Kill Claude mid-flow after step 1, restart, run /p1as:resume
            — pending execution still there (30-min TTL), can confirm in new session
```

---

## CLI parity test (every active op also works as `p1as <subcommand>`)

```bash
p1as setup --check
p1as customer list
p1as customer list --region eu-central
p1as customer gotchas -c deloitte
p1as customer envs -c deloitte
p1as secret list -c deloitte -e dev
p1as patch list -c deloitte -e dev
p1as ssm get-parameter /aws/eks/deloitte-us1/cluster-name

# Gated categories should error out cleanly:
p1as cluster connect -c deloitte -e dev
   # Expected: "[cluster] Cluster operations are currently disabled in this tool.
   #            Reason: pending creation of a read-only service account.
   #            To re-enable: remove 'cluster' from P1AS_DISABLED_CATEGORIES env var..."
   # exit code 2
```

---

## Quick demo script (the 5-minute walkthrough)

If you only have time to test 5 things:

1. **Auto-load:** `> what known issues exist for deloitte?` (proves intent matching)
2. **Slash command:** `/p1as:customer-list --region us` (proves slash-command discovery)
3. **Agent:** `@"p1as:secrets (agent)" list sealed secrets in deloitte-dev` (proves isolated context)
4. **Approval gate:** `/p1as:patch deloitte dev` then "no, cancel" (proves the gate)
5. **Gated refusal:** `> connect me to the deloitte-dev cluster` (proves the cluster-disabled posture)

If all five behave as described, the surface is demo-ready.
