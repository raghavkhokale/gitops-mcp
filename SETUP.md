# gitops-mcp — Setup

Five-minute path from zero to a working `/gitops:*` workflow.

## Prerequisites

- Python 3.11+ and `pipx` (`brew install pipx` on macOS).
- Claude Code installed (`npm install -g @anthropic-ai/claude-code`).
- An SSH key that works against your git host (verify with
  `ssh -T git@github.com` and similar for GitLab/Bitbucket).
- The CLI for whichever git host you're using (`gh`, `glab`, or `bb`)
  is required for PR/MR creation.

Backend-specific extras only matter if you actually use them:

| You're using | Install |
|---|---|
| Teleport identity | `brew install teleport` |
| AWS SSM tools | `brew install awscli` |
| Kubernetes cluster reads | `brew install kubectl` |
| Atlassian (Jira / Confluence) | nothing — Atlassian MCP server registers automatically when configured |

## 1. Install gitops-mcp

```bash
pipx install gitops-mcp
gitops-mcp --help
```

## 2. Scaffold a project

```bash
gitops-mcp init my-platform
cd my-platform
```

The interactive prompts walk you through:

- **Org name** + product prefix (used in branch slugs and the MCP
  tool prefix; `acme` → `mcp__acme__*` and `/acme:*`).
- **Git host** — `github`, `gitlab`, or `bitbucket`. You'll provide
  the base URL (defaults `https://github.com`, etc.) and the org/group
  that holds your tenant config repos.
- **Profile-repo** (optional) — a second per-tenant repo type, useful
  for orgs that split server config from cluster config.
- **CD system** — `argocd`, `flux`, or `none`. Read-only; the only
  thing this affects is whether `config_render` includes a CD-aware
  graph trace.
- **Identity** — `teleport` or `none`. `none` means kubectl uses your
  current context.
- **Tickets** — `jira`, `github_issues`, or `none`. Multi-instance
  Jira is supported (e.g. one for development tickets, one for
  customer support).
- **Docs** — `confluence`, `markdown` (local files), or `none`.
- **Artifacts** — `s3`, `gcs`, or `none`.

To pre-bake answers and skip prompts:

```bash
gitops-mcp init my-platform --config-from my-config.yaml
```

## 3. Verify the config

```bash
cd my-platform
gitops-mcp config show
```

Should print your resolved config. The `# Config sources consulted`
footer (on stderr) lists which files contributed.

## 4. Install the Claude Code plugin

```
# Inside Claude Code:
/plugin marketplace add git@github.com:raghavkhokale/gitops-plugins.git
/plugin install gitops@gitops-plugins
```

Restart Claude Code, then ask: *"What's the gitops-mcp verification
token from the SessionStart preamble?"* — it should answer with the
token also visible at `~/.claude/gitops-hook-last-fired.txt`.

## 5. Smoke test

From inside `my-platform/`:

> /gitops:do — list all tenants

Or invoke the underlying tool directly:

```bash
gitops-mcp tenant list
```

Both should hit your configured git host and return the tenant list
(or error with a clear message if the host isn't reachable).

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `gitops-mcp` not on PATH | `pipx ensurepath` and re-open your shell |
| `init` refuses to run with `--force` even on an empty dir | Stale `.git/` or other dotfiles? `ls -la` |
| Plugin SessionStart hook didn't fire | `cat ~/.claude/gitops-hook-last-fired.txt` — empty/missing means the plugin isn't installed at user scope. Try `/plugin install gitops@gitops-plugins` again. |
| `Tools 'mcp__gitops__*' not found` in Claude Code | The MCP server isn't registered. Check `.mcp.json` in your project root names the server `gitops` and the command is `gitops-mcp-server`. |
| `gh` / `glab` not found | The git-host adapter shells out to these for PR ops. Install the CLI for whichever provider you chose. |
