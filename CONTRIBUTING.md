# Contributing to gitops-mcp

Thanks for your interest in `gitops-mcp`. This guide covers the basics
of working on the codebase. The project is intentionally small — most
"contributions" will fall into one of three categories: a new backend
adapter, a new MCP tool, or a fix to an existing one.

## Dev setup

```bash
git clone https://github.com/<your-user>/gitops-mcp.git
cd gitops-mcp
make dev-install        # editable install with the [dev] extra
make test               # runs the full pytest suite (~220 tests, <2s)
```

Python 3.11+ is required. The dev extras include `pytest`, `ruff`,
`black`, and `isort`.

## Repository layout

```
gitops_mcp/
├── adapters/          # Pluggable backend adapters (Phase 4)
│   ├── git_host/      # GitHub / GitLab / Bitbucket
│   ├── cd/            # ArgoCD / Flux / Noop
│   ├── identity/      # Teleport / Noop
│   └── knowledge/     # Jira / Confluence / GitHub Issues / Markdown / Noop
├── config/            # Pydantic schema + loader (gitops.yaml)
│   └── templates/     # init-time Jinja templates
│       ├── init/      # gitops.yaml, .mcp.json, README, …
│       └── claude/    # CLAUDE.md + 4 @-imports
├── tools/             # MCP @mcp.tool() implementations
├── tenant/            # Tenant data classes + DynamoDB / API access
├── server.py          # FastMCP server registration
├── _compat.py         # Backward-compat shim for renamed tools
└── …
tests/                 # Mirror of the package layout; pytest discovers
                       # everything under here.
examples/p1as/         # Regression goldens — the original P1AS-flavored
                       # config + rendered docs. Not loaded at runtime.
```

## Adding a new backend adapter

The factory + ABC pattern is in `gitops_mcp/adapters/base.py` and
`adapters/factory.py`. To add support for a new git host (or CD,
identity, knowledge) provider:

1. **Add the provider to the schema** (`gitops_mcp/config/schema.py`)
   — extend the `Literal[...]` for that category.
2. **Implement the ABC** under the matching subdir, e.g.
   `gitops_mcp/adapters/git_host/codeberg.py`.
3. **Register it** in `factory._<category>_registry()`.
4. **Add contract tests** under `tests/adapters/`. The existing
   parametrized tests are the template — your impl should pass the
   same shape checks (`branch_for_env` returns the right branch,
   `web_url` includes ref + path, etc.).

## Adding a new MCP tool

1. **Implement** under `gitops_mcp/tools/<category>.py` — plain
   Python function returning a JSON-serializable dict.
2. **Register** in `gitops_mcp/server.py` with `@mcp.tool()` (or
   `@register_if_enabled("<category>")` if it should be gated by
   `cluster_access.disabled_categories`). The function name is
   exactly the MCP tool name — keep it `snake_case`, no prefix.
3. **Write tests** under `tests/tools/` mirroring the existing
   `test_secret.py` / `test_patch.py` style.
4. **Regenerate the plugin skills** with `make skills` and copy
   the output into `gitops-plugins/gitops/skills/` (the release
   workflow does this automatically — manual sync is only for
   pre-release validation).

## Tests

```bash
make test                          # unit tests
make test-integration              # E2E tests (need GITOPS_INTEGRATION=1
                                   # + configured backends; default-skip)
pytest tests/adapters/ -q          # just the adapter contract tests
pytest tests/config/ -q            # just config + init + templates
pytest -k <pattern>                # filter by test name
```

Lint + format before committing:

```bash
make format
ruff check gitops_mcp/ tests/
```

## Commit messages

The Phase 0–7 refactor used `refactor(phase-N): <scope>` headlines.
For new work, follow Conventional Commits when it's a clean fit (`feat:`,
`fix:`, `docs:`, `test:`, `refactor:`, `chore:`) but don't sweat
strict conformance — clear prose beats a perfectly-formatted noun
phrase.

## What this tool does NOT do

- **No live cluster mutations, ever.** This is a permanent rule, not
  a transitional posture. CD adapters are read-only by design (no
  `sync` / `rollback` methods on the ABC). The only sanctioned write
  path is via the git-host adapter — commit to the config repo, let
  the CD system reconcile. Don't add `cluster_apply` or similar.
- **No raw shell escape hatches.** If a tool needs `subprocess.run`,
  it's a typed wrapper around a specific CLI (gh, glab, kubectl get,
  …), not a generic "run this string."
- **No automatic PR/MR creation without an explicit user gate.**
  Workflow B's per-turn approval pattern is non-negotiable.

## License

By contributing, you agree your contribution is licensed under
[Apache-2.0](LICENSE).
