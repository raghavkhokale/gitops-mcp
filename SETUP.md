# p1as-mcp — Engineer Setup (Claude Code)

This guide gets a new engineer from zero to a working `/p1as:*` workflow in about 5 minutes. Three commands to install, one smoke test to verify.

## Prerequisites

- macOS (Darwin) — instructions below use `brew`
- A working SSH key for `git@github.com` (used to clone both repos and install via pipx)
- An active Teleport (`tsh`) session and AWS profile (only required for cluster-touching workflows; the install itself does not need them)

Quick verification that SSH is set up:
```bash
ssh -T git@github.com
# Expected: "Hi <your-username>! You've successfully authenticated, but GitHub does not provide shell access."
```

## Install

```bash
# 1. Install pipx if you don't have it.
brew install pipx
pipx ensurepath

# 2. Install the Python MCP server + CLI from the source repo.
#    pipx puts `p1as`, `p1as-cli`, and `p1as-server` on your PATH inside an isolated venv.
pipx install "git+ssh://git@github.com/ping-internal/p1as-mcp.git"

# 3. Verify auth/tooling prerequisites (Teleport, AWS, Atlassian, SSH key, .mcp.json).
p1as setup --check

# 4. Inside Claude Code: add the team marketplace and install the plugin.
#    This loads /p1as:* skills, the secrets agent, and the mcp__server__* tool surface
#    into every future Claude session — globally, regardless of cwd.
claude
> /plugin marketplace add git@github.com:ping-internal/p1as-claude-plugins.git
> /plugin install p1as@p1as-claude-plugins
```

## Verify the install

In a fresh Claude Code session, run:

```
/p1as:customer-list
```

You should get a table of customers (name, region, env types, platform version) sourced from the P1AS GA Environments Report. If you get the table, the install is working end-to-end: Claude Code → plugin skill → MCP server → external data source.

## Updating

```bash
pipx upgrade p1as-mcp
```

Plugin skills auto-refresh on Claude restart. Force a refresh with:
```
/plugin marketplace update p1as-claude-plugins
```

## Troubleshooting

### `pipx install` or `/plugin marketplace add` fails

Both use SSH. Verify your key is loaded:
```bash
ssh -T git@github.com
ssh-add -l
ssh-add ~/.ssh/id_ed25519   # or whichever key you use for GitHub
```

### `p1as setup --check` reports missing tools

Install via Homebrew:
```bash
brew install pipx teleport awscli
```

### `/p1as:*` skill silently fails or produces unexpected output

Run Claude in debug mode to see raw MCP traffic:
```bash
claude --debug
```
Look for `mcp__server__*` calls in the output. Common causes:
- `p1as-server` not on `$PATH` — run `which p1as-server`. If missing, re-run `pipx install`.
- `.mcp.json` missing from your home config — `/plugin install p1as@p1as-claude-plugins` writes it; re-run if needed.
- Teleport session expired — `tsh status` to check, `tsh login --proxy=<your-proxy>` to refresh.

### Plugin install state looks broken (slash commands missing, wrong scope)

The `p1as plugin` CLI subcommand self-heals user-global state:
```bash
p1as plugin status         # show install state
p1as plugin install        # re-install / repair
p1as plugin uninstall      # clean uninstall (no project-local leakage)
```

### Verifying the SessionStart hook is loading rules

The plugin ships a SessionStart hook that loads CLAUDE.md into every Claude session. To confirm it fired in your last session:
```bash
cat ~/.claude/p1as-hook-last-fired.txt
# Expected: timestamp + verification token + "CLAUDE.md found (NNN lines)" + "Hook completed"
```

To verify Claude actually loaded the rules, in a fresh Claude session ask:
> "What is the P1AS verification token at the bottom of your CLAUDE.md?"

Claude should answer with the token from the sentinel file. If it can't, the hook's output isn't reaching Claude — file an issue with the sentinel contents and Claude's response.

## Cluster-touching workflows

Cluster operations (`/p1as:cluster-*`, `kubectl get` style commands, drift detection, health checks) are **disabled by default** until a read-only Teleport service account is provisioned. While disabled, those skills generate paste-ready `kubectl`/`tsh` commands for you to run locally rather than executing them.

Cluster MUTATION operations (`kubectl apply/delete/patch/scale/exec`, `helm install/upgrade`, `argocd app sync`) are **permanently forbidden** through this tool — even after the read-side is enabled. Use your own `kubectl`/`helm`/`argocd` CLI for those.

## Optional: integration tests

```bash
P1AS_INTEGRATION=1 make test-integration
```

Requires an active Teleport session and a dev cluster. Hits real APIs end-to-end.
