# P1AS-flavored example

This directory snapshots the original P1AS (PingOne Advanced Services)
configuration and the five Claude-context Markdown files it produced
**before** the OSS refactor. They live here as a regression reference
— `gitops-mcp init --config-from tests/fixtures/config/p1as.yaml`
should re-render markdown that's structurally equivalent to what's
checked in here.

The files in this directory are NOT loaded by the tool at runtime;
the live versions are rendered into the user's project tree via the
templates under [`gitops_mcp/config/templates/claude/`](../../gitops_mcp/config/templates/claude/).

## Contents

| File | Source |
|---|---|
| `CLAUDE.md` | Original index file (pre-refactor) |
| `claude-workflow-a.md` | Original info-retrieval workflow |
| `claude-workflow-b.md` | Original repo-modification workflow |
| `claude-universal-rules.md` | Original universal rules + source-of-truth matrix |
| `claude-reference.md` | Original reference data (Jira / Confluence / GitLab patterns) |

## To regenerate the equivalent

```bash
# Render the P1AS-flavored config through the new templates:
gitops-mcp init /tmp/p1as-render --config-from tests/fixtures/config/p1as.yaml

# Compare against the golden:
diff -u /tmp/p1as-render/CLAUDE.md examples/p1as/CLAUDE.md
```

The rendered output won't be byte-identical (the genericized
templates use neutralized phrasing — "tenant" vs "customer", "config
repo" vs "CSR", etc.) but the *structure* and *semantics* match.
