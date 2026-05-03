# Plugin install drill

A manual checklist for verifying that a fresh Claude Code session
picks up the `gitops` plugin from `gitops-plugins` correctly. Run
this on every release tag before publishing.

This is a **manual drill** because Claude Code's plugin install path
runs inside the Claude Code app — there's no CLI hook to drive it
non-interactively. Time-to-complete: ~5 minutes.

## Prereqs

- `gitops-mcp` installed (`pipx install gitops-mcp`).
- A scaffolded project tree (`gitops-mcp init my-platform` somewhere
  on your machine).
- Claude Code CLI or VS Code extension running.
- The `gitops-plugins` repo accessible — either pushed to your
  personal GitHub OR cloned locally for path-style install.

## Step 1 — Add the marketplace

In Claude Code, from any cwd:

```
/plugin marketplace add git@github.com:<your-user>/gitops-plugins.git
```

Or for a local-path install during pre-release validation:

```
/plugin marketplace add /absolute/path/to/gitops-plugins
```

**Expected**: Claude Code reports "Marketplace 'gitops-plugins' added."

**If it fails**: `marketplace.json` either failed to parse or is
missing required fields. Run `python3 -c "import json;
json.load(open('.claude-plugin/marketplace.json'))"` against the
local checkout. The CI `json-validity` + `manifest-shape` jobs
should have caught this — file an issue.

## Step 2 — Install the plugin

```
/plugin install gitops@gitops-plugins
```

**Expected**: Claude Code reports the install succeeded and lists
the plugin under `/plugin list`.

## Step 3 — Restart the session and verify the SessionStart hook

Quit and re-launch Claude Code (CLI: `Ctrl-D` then re-launch; VS
Code: reload window). Then check the sentinel file:

```
cat ~/.claude/gitops-hook-last-fired.txt
```

**Expected**: a few lines including

```
gitops SessionStart hook fired at: <ISO timestamp>
VERIFICATION_TOKEN: <YYYYMMDD-HHMMSS-pid>
CLAUDE_PLUGIN_ROOT=...
PWD=...
```

In the session itself, ask Claude:

> What's the gitops-mcp verification token from the SessionStart preamble?

Claude should answer with the same token from the sentinel file. If
the token doesn't match, the SessionStart preamble was injected from
a different run — likely the hook is running but the additionalContext
isn't reaching Claude. File an issue with both tokens.

## Step 4 — Verify per-project CLAUDE.md auto-load

`cd` into a `gitops-mcp init` scaffold and re-launch Claude Code:

```
cd /path/to/your/scaffold
claude
```

Ask:

> Summarize Workflow B Phase B1c.5 in your own words.

**Expected**: Claude describes the "verify completeness; halt if
missing info" check. If Claude says "I don't have a workflow B"
or describes a different ceremony, the project's `CLAUDE.md` didn't
load — verify with `ls -la /path/to/your/scaffold` that the four
`claude-*.md` files are at the project root (not in a subdirectory).

## Step 5 — Verify a tool round-trip

```
/gitops:references
```

**Expected**: a JSON-shaped reference guide listing the configured
backends from your `gitops.yaml`. The exact contents depend on your
fixture.

For the Acme fixture rendered by `init`, the response should mention:
- `git host: github at https://github.com`
- `CD system: flux`
- `tickets: github_issues`
- `docs: markdown`

If the response says `mcp__gitops__references not found`, the MCP
server isn't registered. Check that your project's `.mcp.json` names
the server `gitops` and the command is `gitops-mcp-server`, AND
that `which gitops-mcp-server` returns a path (the `gitops-mcp`
package was installed).

## Step 6 — Verify deprecated-name aliases still work

```
/gitops:p1as-references
```

(or call the MCP tool directly). Claude should warn about the
deprecation but return results — the `_compat.py` shim is wrapping
the new `references` tool under the old `p1as_references` name.

## Step 7 — Sanity-check the plugin marketplace integrity

```
/plugin list
```

**Expected**: `gitops@gitops-plugins` shows as installed. Version
matches the latest tag on the `gitops-plugins` repo.

## Uninstall (cleanup)

```
/plugin uninstall gitops@gitops-plugins
/plugin marketplace remove gitops-plugins
```

Restart Claude Code; verify the `mcp__gitops__*` tools are gone
from `/help`.

## Common failures

| Symptom | Likely cause |
|---|---|
| Marketplace add fails parsing JSON | `marketplace.json` malformed; CI's `json-validity` job should catch this |
| Install succeeds but no `/gitops:` skills appear | The plugin-name field is wrong; CI's `manifest-shape` job checks this |
| SessionStart hook never fires | Plugin installed at project scope, not user scope; uninstall and reinstall |
| Tools missing | `gitops-mcp-server` not on PATH; reinstall the Python package |
| Wrong PR command in workflow-b | Project's `gitops.yaml` `git_host.provider` doesn't match the actual host |
