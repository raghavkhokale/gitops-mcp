# gitops-mcp

`gitops-mcp` is a CLI + MCP server for **approval-gated GitOps
operations** against tenant config repos. It exposes typed,
audit-logged tools (read tenant data, list/diff sealed secrets,
preview kustomize patches, render manifests, query SSM, …) through
an MCP server so Claude Code sessions get a structured surface — not
raw shell.

It does **not** mutate live clusters. The only sanctioned write path
is via the git-host adapter: the tool helps you construct a change,
preview the diff, write to a feature branch, and open a PR — your
CD system reconciles. Cluster-CLI tooling (kubectl, helm, argocd) is
yours to invoke yourself.

## Two repos

| | |
|---|---|
| `gitops-mcp` (this repo) | The Python package — CLI (`gitops-mcp ...`) + MCP server (`gitops-mcp-server`) + adapter framework + `init` scaffold. |
| [`gitops-plugins`](https://github.com/raghavkhokale/gitops-plugins) | Claude Code plugin marketplace mirroring this repo's MCP-tool surface as `/gitops:*` skills. Install once, use from any cwd. |

## Install

```bash
pipx install gitops-mcp
gitops-mcp --help
```

Python 3.11+. The package is intentionally library-light (no required
network deps for the core; adapters that talk to external services
shell out to the matching CLI: `gh`, `glab`, `tsh`, `kubectl`).

## Scaffold a project

`gitops-mcp init` writes a project tree wired to your backends:

```bash
gitops-mcp init my-platform
cd my-platform
gitops-mcp config show       # confirm the resolved config
```

Interactive mode walks you through git host (GitHub / GitLab /
Bitbucket), CD system (ArgoCD / Flux / none), identity (Teleport /
none), tickets (Jira / GitHub Issues / none), docs (Confluence /
local Markdown / none), and artifacts (S3 / GCS / none). Or pre-bake
the answers via `--config-from path/to/config.yaml`.

The scaffold writes:

```
my-platform/
├── gitops.yaml          # the resolved config
├── .mcp.json            # Claude Code MCP server registration
├── .gitignore
├── tenants/             # tenant repo clones live here at runtime
├── docs/runbooks/       # local Markdown KB (when docs.provider=markdown)
├── CLAUDE.md            # rendered Claude Code context (4 @-imports below)
├── claude-workflow-a.md
├── claude-workflow-b.md
├── claude-universal-rules.md
├── claude-reference.md
└── README.md
```

## Configuration

`gitops.yaml` is the project-level config. Per-user overrides go in
`~/.config/gitops-mcp/config.yaml`. Per-call overrides via env vars
prefixed `GITOPS_*` with `__` as the nesting delimiter:

```bash
# Override the git host base URL just for this invocation:
GITOPS_GIT_HOST__BASE_URL=https://gitlab.example.com gitops-mcp config show
```

The four-layer merge order (defaults → user file → project file → env
vars, later wins) is documented in
[`gitops_mcp/config/loader.py`](gitops_mcp/config/loader.py).

Schema: see [`gitops_mcp/config/schema.py`](gitops_mcp/config/schema.py).
Example configs: [`tests/fixtures/config/`](tests/fixtures/config/) —
two reference flavors, one legacy-style (regression fixture) and one
fresh-OSS Acme-style.

## Workflow A and Workflow B

Two patterns drive every Claude Code session inside a project:

- **Workflow A** — info retrieval. Pick the authoritative source per
  the source-of-truth matrix, retrieve via the cheapest path, cite
  every fact, halt if information is incomplete. Read-only.
- **Workflow B** — repo modification. Plan → ticket+branch → local
  edit → diff approval → commit/push/PR, with a per-turn user-approval
  gate at each phase. Never bundles mutating actions into one turn.

Both are documented in detail in `claude-workflow-a.md` and
`claude-workflow-b.md` (rendered into your project root by `init`).

## Backends

Six pluggable categories, selected by `cfg.<category>.provider`:

| Category | Providers |
|---|---|
| Git host | `github`, `gitlab`, `bitbucket` |
| CD system | `argocd`, `flux`, `none` |
| Identity | `teleport`, `none` |
| Tickets | `jira`, `github_issues`, `none` |
| Docs | `confluence`, `markdown`, `none` |
| Artifacts | `s3`, `gcs`, `none` |

Implementations live under [`gitops_mcp/adapters/`](gitops_mcp/adapters/).
The base ABCs in [`base.py`](gitops_mcp/adapters/base.py) are the
public contract — adapters are read-mostly, and CD-system adapters
are read-only by design (no `sync` / `rollback` methods, ever).

## Development

```bash
git clone https://github.com/raghavkhokale/gitops-mcp.git
cd gitops-mcp
make dev-install
make test                          # 219 tests, ~1s
make skills                        # regenerate plugin skills into build/skills/
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full dev guide,
including the patterns for adding a new adapter or a new MCP tool.

## License

[Apache-2.0](LICENSE).
