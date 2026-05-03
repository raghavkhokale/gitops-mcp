# Verification

End-of-refactor reconciliation. Run before tagging a release.

## Test totals

```
make test
# → 228 passed, 5 skipped
```

Suites by category:

| Suite | Tests |
|---|---|
| `tests/config/` | 31 (loader + init + claude templates) |
| `tests/adapters/` | 56 (factory + git-host contract + other contracts) |
| `tests/tools/` | ~80 (artifact + cluster + drift + patch + secret) |
| `tests/manifest/` | ~25 (cache + render + binaries) |
| `tests/e2e/` | 9 (fresh install + scaffold round-trip + tenant_gotchas wiring) |
| `tests/test_approval.py` | 20 (approval-store contract) |
| `tests/test_compat.py` | 14 (deprecated-name aliases) |

## Drills

### Synthetic fork drill

```bash
./scripts/verify/fork-drill.sh
```

7 checkpoints — runs in <2s. CI runs the equivalent in the
`templates` job.

### Plugin install drill

Manual checklist at [`scripts/verify/plugin-install-drill.md`](scripts/verify/plugin-install-drill.md).
Run on every release — there's no way to drive Claude Code's
`/plugin install` flow from CI.

### Real-fork drill

Documented in [`SETUP.md`](SETUP.md). The 5-step path from `pipx
install` to a smoke-test of a read-only tool against a real
configured backend. Time-to-first-success target: under 10 minutes.

## Audit reconciliation

### Phase-0 baseline

```
$ wc -l audit.txt
2643 audit.txt
```

That count was a broad grep including substring noise (`ping` matches
`pingfederate`, `csr` matches `csr_path`, `customer` matches every
docstring example, etc.). Useful as a burn-down marker but not as a
final-state metric.

### High-signal audit (post-refactor)

The metric that actually matters — tokens that would leak the
original company's identity into an OSS install:

```
$ grep -rIn -E \
    'pingidentity|forgeblocks|p1as_query|p1as_references|p1as-mcp|p1as-cli|P1AS_DISABLED|gitlab\.corp\.pingidentity|deloitte|accor|axa|boeing|centene|gartner' \
    --exclude-dir=examples --exclude-dir=.venv --exclude-dir=__pycache__ \
    --exclude-dir=build --exclude-dir=docs/refactor --exclude-dir=.git \
    --exclude=audit.txt \
    . | wc -l
33
```

Breakdown of the 33 (all intentional):

| Location | Count | Why it stays |
|---|---|---|
| `tests/fixtures/config/p1as.yaml` | 7 | Regression fixture — its job is to be P1AS-flavored. |
| `tests/e2e/test_fresh_install.py` | 5 | Tests assert P1AS fixture renders correctly + tests the no-leaks invariant (the forbidden-token list is in the test code). |
| `tests/config/test_claude_templates.py` | 4 | Same — verifies P1AS-fixture render + checks Acme has no leaks. |
| `gitops_mcp/_compat.py` | 4 | Public contract of the deprecation shim — MUST mention `p1as_query` and `p1as_references` until removal. |
| `gitops_mcp/misc/logging.py` | 3 | Hardcoded `com.pingidentity.*` Java logger namespaces — match real PingFederate log lines that the tool sets log levels on. Renaming would break the regex match against real user data. |
| `tests/test_compat.py` | 2 | Tests the deprecation shim's contract by name. |
| `tests/config/test_loader.py` | 2 | P1AS fixture round-trip assertions. |
| `scripts/verify/fork-drill.sh` | 2 | The fork-drill greps for forbidden tokens to confirm their absence; the tokens are inside its grep pattern. |
| `tests/manifest/test_binaries.py` | 1 | P1AS fixture round-trip. |
| `tests/config/test_init.py` | 1 | P1AS fixture round-trip. |
| `scripts/verify/plugin-install-drill.md` | 1 | Mentions `p1as-references` as a deprecated alias name. |
| `.github/workflows/ci.yml` | 1 | The no-leaks CI job greps for the forbidden tokens. |

**Net**: 0 P1AS leaks anywhere a fork user would see them. Every
remaining match is either a test fixture (intentional regression),
the deprecation shim (intentional public contract), the no-leak
verification machinery (intentional grep-pattern), or a real product
log namespace (functional, not branding).

### Acme scaffold leak check

The strongest invariant: rendering the Acme fixture produces zero
P1AS / pingidentity / forgeblocks / beluga / deloitte tokens in
ANY rendered file. Enforced by:

- `tests/e2e/test_fresh_install.py::test_acme_scaffold_has_zero_p1as_leaks`
- `tests/config/test_claude_templates.py::test_acme_render_has_no_leftover_p1as_strings`
- The `templates` job in `.github/workflows/ci.yml`

All three currently green.

## Pre-release checklist

Before tagging a new release:

- [ ] `make test` is green (228 + 5 skipped)
- [ ] `./scripts/verify/fork-drill.sh` is green (7/7)
- [ ] `make skills` regenerates without changes (or the diff is intentional)
- [ ] Version bumped in `setup.py`, `gitops/.claude-plugin/plugin.json`,
      and `.claude-plugin/marketplace.json` in the `gitops-plugins` repo
- [ ] Plugin-install drill walked through manually — see
      `scripts/verify/plugin-install-drill.md`
- [ ] Audit reconciliation re-run: high-signal count still ≤33,
      no new locations
