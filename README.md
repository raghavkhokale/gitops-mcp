# p1as-mcp

The platform toolbelt for **PingOne Advanced Services (P1AS)** — an MCP server, CLI, and Claude Code plugin source for managing the GA, field, and preview customer Kubernetes environments running on top of Ping Identity's Beluga platform.

## What it does

`p1as-mcp` is primarily an **MCP (Model Context Protocol) server** that exposes typed Python operations for P1AS customer-environment management. Engineers and AI clients (Claude Code) call these operations to:

- Surface known customer-environment issues from Confluence (`customer_gotchas`)
- Apply kustomize/custom patches by editing the cluster-state-repo (`patch_kust`, `patch_custom`)
- Create or rotate sealed secrets in the cluster-state-repo (`secret_cert_host`, `secret_custom`, `secret_list`)
- Manage SSM parameters, S3 artifacts, and GitLab repo operations
- Look up customer metadata, regions, environments (`customer_list`, `customer_info`, `customer_envs`, `customer_history`)

Some categories (e.g. `cluster`) are **feature-gated and disabled by default** until a read-only service account is provisioned — see the [Feature gates](#feature-gates--enabling-and-disabling-categories) section.

Three surfaces share the same underlying Python tools:

1. **MCP server** (`p1as-server`) — the engine, consumed by Claude Code via the `p1as-claude-plugins` plugin and by other MCP clients.
2. **CLI** (`p1as`, `p1as-cli`) — Click-based wrapper for scripting and CI use.
3. **Claude Code plugin source** — the `.claude/skills/` and `.claude/agents/` directories in this repo are the source of truth that gets mirrored to the [`p1as-claude-plugins`](https://github.com/ping-internal/p1as-claude-plugins) marketplace repo on each tagged release.

Destructive operations (patch-apply, secret-create, artifact-upload) use a server-side **preview-then-confirm approval gate** — the MCP server returns a preview + `execution_id`; the caller must explicitly confirm before the operation executes.

## Architecture

```
                      ┌─────────────────────────────────────┐
                      │         Claude Code Session         │
                      │   (any directory on engineer's box) │
                      └────┬────────────────┬───────────────┘
                           │                │
                           │ slash cmds     │ MCP protocol (stdio)
                           │ /p1as:*        │
                           │ @"p1as:* (agent)"
                           │                │
                           ▼                ▼
                ┌─────────────────┐  ┌──────────────────┐
                │ Skills + Agents │  │  p1as-server     │
                │ (Markdown)      │  │  (Python MCP)    │
                │                 │  │                  │
                │ • workflow-*    │  │ • register_if_   │
                │ • operation-*   │──┼─→  enabled gate  │
                │ • agents/*.md   │  │ • approval store │
                │ • CLAUDE.md ctx │  │ • audit log      │
                └────────┬────────┘  └────────┬─────────┘
                         │                    │
                         │ shipped via plugin │ Python imports
                         │                    │
                         ▼                    ▼
              ┌─────────────────────┐  ┌──────────────────┐
              │ p1as-claude-plugins │  │   p1as/tools/    │
              │  (mirror on GitHub) │  │                  │
              │                     │  │ • drift.py       │
              └─────────────────────┘  │ • secret.py      │
                         ▲             │ • patch.py       │
                         │             │ • customer.py    │
                         │ build-      │ • artifact.py    │
                         │ plugin.sh   │ • repo.py        │
                         │             │ • ssm.py         │
              ┌──────────┴──────────┐  │ • _approval.py   │
              │ p1as-mcp/           │  │ (gated modules   │
              │   .claude/skills/   │  │  available via   │
              │   .claude/agents/   │  │  feature flags)  │
              │   .claude/hooks/    │  └────────┬─────────┘
              │   .claude/_categories          │
              │   .mcp.json         │          │
              │   CLAUDE.md         │          │ wraps
              └─────────────────────┘          ▼
                                       ┌──────────────────┐
                                       │   p1as/utils/    │
                                       │                  │
                                       │ • Environment    │
                                       │ • middleware     │
                                       │ • repo_ops       │
                                       │ • secrets_ops    │
                                       │ • argocd_ops     │
                                       │ (gated modules   │
                                       │  available via   │
                                       │  feature flags)  │
                                       └──────────────────┘

                  ┌─────────────────────────────┐
                  │     Engineer's terminal     │
                  │     p1as <subcommand>       │ ──► same tools/, same utils/
                  │     (Click CLI)             │
                  └─────────────────────────────┘
```

**Key architectural points:**

- **One Python core, three surfaces.** Every operation lives once in `p1as/tools/`. The CLI (`p1as`), the MCP server (`p1as-server`), and the AI skills all funnel through the same functions. No duplication.
- **MCP server is the engine.** Stateful sessions, structured returns, and approval gates require server-side state — that's why MCP is here and not "just Bash + skills."
- **Plugin is a build artifact.** `p1as-claude-plugins` mirrors the `.claude/` directory from this repo on each release. Engineers never edit the plugin repo directly.
- **Polaris provides Atlassian + Glean.** All Jira/Confluence work goes through Polaris's bundled `mcp__atlassian__*` and `mcp__glean__*` MCPs. No duplication of effort.
- **Feature gates control surface area.** Categories of tools can be turned off across MCP server, CLI, skills, agents, and CLAUDE.md context with one toggle script — used to keep risky surfaces hidden until ready (e.g. behind a service-account provisioning step). See [Feature gates](#feature-gates--enabling-and-disabling-categories).

## How to set up

**Prerequisites:**
- macOS or Linux with Python 3.11+
- Homebrew (macOS) or equivalent for installing `pipx`
- Configured GitHub SSH key (every team member already has this for normal git work)
- Active Atlassian account (and any other auth providers required by the categories you have enabled)

**Three commands:**

```bash
# 1. Install pipx if you don't have it (macOS)
brew install pipx
pipx ensurepath  # adds ~/.local/bin to $PATH; restart your shell

# 2. Install p1as-mcp
pipx install "git+ssh://git@github.com/ping-internal/p1as-mcp.git"

# 3. Verify your local environment is ready
p1as setup --check
```

The `pipx install` produces three binaries on `$PATH`:
- `p1as` — top-level CLI (subcommands for setup, customer, secret, patch, etc.)
- `p1as-cli` — alias for the CLI ops
- `p1as-server` — the MCP server (started by Claude Code via `.mcp.json`)

To update later: `pipx upgrade p1as`.

For full Claude Code integration (skills + agents + slash commands), also install the plugin:

```bash
claude
> /plugin marketplace add git@github.com:ping-internal/p1as-claude-plugins.git
> /plugin install p1as@p1as-claude-plugins
```

See [`SETUP.md`](SETUP.md) for the full onboarding flow including troubleshooting.

## What the engineer needs to do

**Day-to-day usage:**

- **In Claude Code** — invoke any of the workflow skills (`/p1as:patch`, `/p1as:rotate-secrets`, `/p1as:do`, etc.) or address a specialist agent (`@"p1as:secrets (agent)"`). Skills are also auto-loaded by Claude when relevant — you can just describe what you want ("show me known gotchas for tenant-a") without remembering a slash command. Additional skills/agents become available when you enable a gated category (see [Feature gates](#feature-gates--enabling-and-disabling-categories)).
- **From the terminal** — use `p1as <subcommand>` for scripting (e.g., `p1as customer status -c tenant-a -e dev`).
- **Stay authenticated** with whatever auth providers your enabled categories require (see [Feature gates](#feature-gates--enabling-and-disabling-categories) for which categories are on). Atlassian auth is always required for Jira/Confluence work.
- **Run destructive operations yourself** — the AI surface is read-only by policy (see [CLAUDE.md](CLAUDE.md) safety rules). For mutations, Claude will produce the exact command for you to copy/paste; run it via the standalone `p1as` CLI.

**Updating:**

- Python binaries: `pipx upgrade p1as`
- Claude Code plugin: auto-updates on Claude restart, or `/plugin marketplace update p1as-claude-plugins` to force.

## Examples

### In Claude Code (after installing the plugin)

**Auto-loaded skill — just describe what you want:**

```
> what known gotchas does tenant-a have?
```
Claude auto-loads the `customer-gotchas` skill and pulls the gotcha list from Confluence.

```
> list all customers in eu-central
```
Claude auto-loads `customer-list` and calls the right tool with the region filter.

**Explicit slash command — when you know exactly what you want:**

```
/p1as:patch tenant-a dev
/p1as:rotate-secrets tenant-a dev
/p1as:feedback the docs-search skill returned a stale page for FOO
/p1as:resume
```

**Specialist agent — for isolated heavy work:**

```
@"p1as:secrets (agent)" list sealed secrets in tenant-a-dev and flag any expiring in the next 30 days
```
The agent runs in its own context window. Returns a focused summary; the underlying detail never enters your main session.

**The router — when you don't know which skill fits:**

```
/p1as:do show me the latest known issues for tenant-a-dev and tell me if there's an existing Jira ticket
```
The `do` skill classifies the prompt and dispatches to the right combination of skills (e.g. `customer-gotchas` for known issues + Polaris's Atlassian MCP for Jira correlation).

**Read-only by design — destructive ops produce commands, not actions:**

```
> rotate the cert-host secret for tenant-a-dev
```
Claude will NOT execute the rotation. It will produce the exact `p1as` CLI command for you to copy and run yourself. See [CLAUDE.md](CLAUDE.md) for the full read-only policy.

### From the terminal (CLI)

```bash
# Verify your local environment is ready
p1as setup --check

# List all customers
p1as customer list

# List customers filtered by region
p1as customer list --region eu-central

# List sealed secrets in an env (reads from cluster-state-repo, no live cluster)
p1as secret list -c tenant-a -e dev

# List current patches
p1as patch list -c tenant-a -e dev

# Get known gotchas for a customer (from Confluence)
p1as customer gotchas -c tenant-a

# List customer environments
p1as customer envs -c tenant-a
```

The CLI also exposes the gated subcommands (e.g. `p1as cluster ...`, `p1as drift ...`) — they error out with a clear message if their parent category is disabled.

The CLI is the right surface for scripting and CI — every operation that exists as an MCP tool also exists as a `p1as <category> <verb>` CLI command, calling the same underlying Python.

### As an MCP server (other clients)

The `p1as-server` binary speaks MCP over stdio. To register it with any MCP client:

```json
{
  "mcpServers": {
    "p1as": { "command": "p1as-server", "args": [] }
  }
}
```

Tools become available as `mcp__server__<tool_name>` (the `server` prefix comes from the JSON key above; rename it to whatever your client expects).

## How to contribute

**Set up your dev environment** (once per clone):

```bash
git clone git@github.com:ping-internal/p1as-mcp.git
cd p1as-mcp

# Create a venv (any tool — venv, virtualenv, conda — your choice). Example:
python3 -m venv .venv
source .venv/bin/activate

# Install the package in editable mode + dev dependencies (pytest, ruff, black, isort).
pip install -e ".[dev]"

# Or use the Makefile shortcut:
make dev-install
```

The `[dev]` extra is declared in `setup.py`'s `extras_require` — single source of truth for runtime AND dev dependencies. No `Pipfile`, no `pipenv`. Add new dev deps by editing `setup.py`'s `extras_require["dev"]` list, then re-run `pip install -e ".[dev]"`.

End users install the released tool via `pipx install` (see [SETUP.md](SETUP.md)) — they do NOT need this dev environment.

**Common dev commands:**

| Command | What it does |
|---|---|
| `make test` | Run the unit-test suite (`pytest tests/`) |
| `make test-integration` | Run integration tests (needs `P1AS_INTEGRATION=1` and active Teleport) |
| `make format` | Format code with `black` + `isort` |
| `make reload` | Reinstall in editable mode after code changes (rarely needed — editable installs pick up changes automatically) |
| `make clean` | Remove build artifacts, `.pytest_cache`, `__pycache__` |

**Where things live:**

- `p1as/tools/*.py` — one module per tool category. Each function decorated with `@mcp.tool()` in `p1as/server.py` becomes an `mcp__server__<function_name>` tool.
- `p1as/utils/` — session/auth abstractions, the `Environment` OOP wrapper, and other reusable infrastructure. Don't reinvent — wire into these. (Some session/auth modules belong to gated categories and are only meaningful when those categories are enabled.)
- `p1as/server.py` — MCP tool registrations.
- `p1as/cli.py`, `p1as/main.py` — Click CLI wiring.
- `p1as/middleware.py` — audit logging wrapper that every tool call goes through.
- `.claude/skills/` — workflow skills (hand-written) + auto-generated operation skills + 1 reference skill (`jira-context`). Source of truth for the Claude Code plugin.
- `.claude/agents/` — specialist subagents (currently `secrets`; additional agents like `drift-reconciler` and `cluster` are in `.claude/agents/_disabled/` when their parent category is gated off).
- `tests/` — pytest suite. `tests/tools/` mocks shell-out boundaries; `tests/integration/` is opt-in via `P1AS_INTEGRATION=1`.
- `scripts/gen-operation-skills.py` — auto-generates `.claude/skills/<tool>/SKILL.md` from `@mcp.tool()` docstrings.
- `scripts/build-plugin.sh` — mirrors `.claude/` and `.mcp.json` into the plugin repo on release.

**Adding a new MCP tool:**

1. Add the function in the appropriate `p1as/tools/<category>.py` module. Follow the existing patterns — use the session/`Environment` abstractions, return structured dicts, never print to stdout.
2. Register it in `p1as/server.py` with a `@mcp.tool()` decorator. The decorator's docstring becomes the description Claude sees in `/help`, AND the description in the auto-generated operation skill — write it carefully.
3. If the operation is destructive, follow the preview-then-confirm pattern: have the main function call `_approval.register_pending(closure, preview)` and return `(preview, execution_id)`; expose a `<name>_confirm(execution_id)` MCP tool that calls `_approval.execute_confirmed`.
4. Add a unit test in `tests/tools/test_<category>.py`. Mock `subprocess.run`, `boto3` clients, and `requests` at module boundaries.
5. Run `python scripts/gen-operation-skills.py` to regenerate the operation skill for your new tool.
6. Run `make test` to confirm everything passes.

**Three kinds of skills — know which you're adding:**

| Kind | Where | Hand-written? | Use it for |
|---|---|---|---|
| **Workflow skill** | `.claude/skills/<name>/SKILL.md` | Yes | Verb-shaped multi-step flows the user types as a slash command (`/p1as:patch`, `/p1as:rotate-secrets`, `/p1as:do`). Composes multiple MCP tools and/or other skills. |
| **Operation skill** | `.claude/skills/<name>/SKILL.md` | **No — auto-generated** | One-to-one wrapper around a single MCP tool. Auto-generated from the tool's docstring by `scripts/gen-operation-skills.py`. Don't hand-edit. |
| **Reference skill** | `.claude/skills/<name>/SKILL.md` | Yes | Auto-loaded context that injects domain knowledge when relevant (e.g. `jira-context` injects p1as JQL templates whenever Claude touches Jira). No procedure — just facts. |

**Adding a workflow skill** (e.g. a new `/p1as:foo`):

1. Create `.claude/skills/foo/SKILL.md` with Polaris-style frontmatter:
   ```markdown
   ---
   name: p1as:foo
   description: One-line description Claude reads to decide when to auto-load this skill.
   when_to_use: |
     Trigger when: <list intent signals>. Strong phrases: "do foo", "X is broken in foo".
   ---

   # /p1as:foo

   **Input**: `<arg1> <arg2>` — what the user supplies as positional args.

   ## What To Do

   1. Call `mcp__server__<tool_a>(...)` to gather X.
   2. If <condition>, call `mcp__server__<tool_b>(...)`.
   3. Summarize as <green/yellow/red, table, bullet list, etc.>.
   ```
2. Reference any specialist agents you want it to dispatch to (e.g. `@"p1as:secrets (agent)"`).
3. Add it to the workflow-skills table in `CLAUDE.md` so engineers see it in the skill catalog.
4. Test: `claude` → `/p1as:foo <args>` (no rebuild needed for project-local development; for plugin distribution, run `bash scripts/build-plugin.sh` to mirror).

**Adding an operation skill** (one-to-one wrapper around a new MCP tool):

Don't write the skill file directly. Instead:
1. Add the underlying MCP tool in `p1as/tools/<category>.py` and register it in `p1as/server.py`.
2. Write a clear docstring on the `@mcp.tool()` function — that docstring becomes both the tool description Claude sees AND the description in the auto-generated skill.
3. Run `python scripts/gen-operation-skills.py` to emit `.claude/skills/<tool-name>/SKILL.md` with a default 3-step procedure.
4. If the default procedure isn't enough, add `.claude/skills/_overrides/<skill-name>.override.md` — the generator merges its body into the generated SKILL.md instead of the default template.

**Adding an agent** (a specialist subagent with restricted tools):

1. Create `.claude/agents/<name>.md` with frontmatter:
   ```markdown
   ---
   name: <name>
   description: One-line description (used in agent picker and for matching).
   ---

   # <name>

   You are a <specialist role>. <Persona + scope>.

   ## What you do
   - <bullet list of responsibilities>

   ## What you don't do
   - <bullet list of boundaries — e.g. "never apply changes; report only">

   ## Tools available
   - `mcp__server__<category>_*` — restricted to this prefix
   - <Bash patterns if applicable>

   ## Output format
   <Structured summary template the agent always returns>
   ```
2. Reference the agent in workflow skills that should dispatch to it (`Use @"p1as:<name> (agent)" for X`).
3. Update the agents table in `CLAUDE.md`.
4. Use sparingly — agents are for isolated, heavy, or specialist work; not 1:1 wrappers around tools.

**Build pipeline (what happens between source and engineer's machine):**

```
edit .claude/skills/, .claude/agents/, p1as/tools/*.py, server.py docstrings
       │
       ▼
python scripts/gen-operation-skills.py    ← regenerates operation skills
       │                                     from MCP docstrings
       ▼
bash scripts/build-plugin.sh               ← mirrors .claude/{skills,agents}/
       │                                     and .mcp.json into the
       │                                     p1as-claude-plugins repo
       ▼
git commit + tag + push (in p1as-mcp)
       │
       ▼
GitHub Actions (release.yml) on tag push:
   1. Builds wheel + sdist (python -m build)
   2. Creates GitHub Release with artifacts
   3. Re-runs gen + build-plugin
   4. Pushes mirror to p1as-claude-plugins with matching tag
       │
       ▼
Engineers' Claude Code auto-updates the plugin on next restart
(or `/plugin marketplace update p1as-claude-plugins` to force)
```

**Workflow:**

1. Branch off `main`. Standard branch naming.
2. Make your changes. Run `make test` (and `make test-integration` if your change touches integration paths and you have the relevant auth providers active).
3. Open a PR. The PR description should explain *why* — what user-visible workflow improves, what bug it fixes, what new capability it unlocks.
4. After merge, a tagged release triggers GitHub Actions to publish the wheel to a GitHub Release and mirror the plugin to `p1as-claude-plugins`.

**Out-of-scope for this repo:**

- Jira and Confluence operations are handled by Polaris's bundled Atlassian + Glean MCPs, not by this tool. If you find yourself wanting to add `jira_*` or `docs_*` MCP tools, stop — call `mcp__atlassian__*` or `mcp__glean__*` from a skill instead.

## Feature gates — enabling and disabling categories

Tool categories (e.g. `cluster`) can be turned off across every surface — MCP server, CLI, skills, agents, the AI's knowledge base — with a single command. This is used when a category isn't ready for AI use yet (e.g. `cluster` is disabled until a read-only Kubernetes service account exists).

**Currently disabled:** `cluster` (includes Teleport, kubectl, AWS EKS, and all `auth_*` tools that surface Teleport).

**To enable a disabled category** (e.g. once the read-only SA is provisioned):

```bash
cd /path/to/p1as-mcp
bash scripts/toggle-category.sh enable cluster
```

This atomically:
1. Removes `cluster` from `P1AS_DISABLED_CATEGORIES` in `.mcp.json`
2. Splices the cluster knowledge (Teleport quickstart, K8s region/namespace reference) back into `CLAUDE.md` between `<!-- CATEGORY:cluster:START/END -->` markers
3. Adds `kubectl get *`, `tsh ls *`, `tsh kube ls *`, `aws sts get-caller-identity *`, `aws sso *` back to `.claude/settings.json` allowlist
4. Moves cluster + auth skills from `.claude/skills/_disabled/` back to `.claude/skills/`
5. Moves the `cluster` agent from `.claude/agents/_disabled/` back
6. Re-runs `scripts/gen-operation-skills.py` to regenerate the now-callable cluster + auth operation skills
7. Re-runs `scripts/build-plugin.sh` to mirror everything to the local `p1as-claude-plugins` directory

**To disable a category again:**

```bash
bash scripts/toggle-category.sh disable cluster
```

Round-trip is symmetric — running `enable` after `disable` restores the exact pre-disable state.

### After running the toggle, you must update the local plugin in Claude Code

The toggle script updates `p1as-mcp` AND mirrors changes to the local `p1as-claude-plugins` directory, but Claude Code caches the plugin it has installed. To pick up the new state:

```
# inside an active Claude Code session
/plugin marketplace update p1as-claude-plugins
```

Then **exit and restart Claude Code**. After restart:
- `/mcp` should show the new tool count (e.g. 33 → 40 when re-enabling cluster)
- `/help` should show the new skill catalog (cluster + auth slash commands appear/disappear)
- `@"p1as:cluster (agent)"` becomes invokable / un-invokable

If you're using the GitHub-hosted marketplace (not the local one), the same steps apply — the marketplace update pulls the latest commit from `ping-internal/p1as-claude-plugins`.

### Adding a new category

To make any future category gate-able the same way:

1. Add `register_if_enabled("<category>")` decorators to the relevant `@mcp.tool()` functions in `p1as/server.py` (replacing `@mcp.tool() + @log_tool_call`).
2. Add the same gating logic to the corresponding `@click.group()` in `p1as/cli.py` (see the `cluster` group for the pattern).
3. Create `.claude/_categories/<name>.md` with the CLAUDE.md content that should be injected when the category is enabled, wrapped in `<!-- BEGIN CATEGORY: <name> -->` / `<!-- END CATEGORY: <name> -->`.
4. Add matching `<!-- CATEGORY:<name>:START -->` / `<!-- CATEGORY:<name>:END -->` markers in `CLAUDE.md` at the splice point.
5. (Optional) Create `.claude/_categories/<name>-allowlist.json` with Bash allowlist deltas to add/remove.
6. (Optional) Create `.claude/_categories/<name>-files.txt` listing the skill/agent files to move (one per line, format `skills/<name>` or `agents/<file>.md`). Defaults to `<name>-*` skill folders and `<name>.md` agent if not provided.
7. Run `scripts/toggle-category.sh disable <name>` to start with it disabled.

## See also

- [`CLAUDE.md`](CLAUDE.md) — project context auto-loaded by Claude Code on session start
- [`SETUP.md`](SETUP.md) — engineer onboarding guide
- [`p1as-claude-plugins`](https://github.com/ping-internal/p1as-claude-plugins) — the Claude Code plugin marketplace repo (build artifact of this repo)
