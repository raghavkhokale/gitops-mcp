<!-- One sentence describing what this PR does. -->

## What changed

<!-- Bullet points of substantive changes. For a refactor PR, list
the moved/renamed pieces. For a fix, name the bug. -->

## Why

<!-- The motivation, in your own words. -->

## Test plan

- [ ] `make test` is green locally
- [ ] `make format` ran clean
- [ ] If touching MCP tool docstrings, `make skills` was run and the
      regenerated `build/skills/` was inspected
- [ ] If touching `claude/` templates, both fixtures (`p1as.yaml` +
      `acme.yaml`) render without leaking forbidden tokens
- [ ] If adding a new adapter, contract tests under `tests/adapters/`
      cover it

## Backward compat

<!-- Does this change any public surface? Does the _compat shim need
an entry? Are tool names or CLI command shapes changing? -->

## Out of scope

<!-- What this PR deliberately doesn't do. -->
