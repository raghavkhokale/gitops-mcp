# Verification

Pre-release reconciliation. Run before tagging.

## Test totals

```
make test
# → all green
```

## Drills

### Synthetic fork drill

```bash
./scripts/verify/fork-drill.sh
```

7 checkpoints, runs in <2s. CI runs the equivalent in the
`templates` job.

### Plugin install drill

Manual checklist at [`scripts/verify/plugin-install-drill.md`](scripts/verify/plugin-install-drill.md).
Run on every release — Claude Code's `/plugin install` flow has no
CLI hook to drive it from CI.

### Real-fork drill

Documented in [`SETUP.md`](SETUP.md). The 5-step path from `pipx
install` to a smoke-test of a read-only tool against a real
configured backend. Time-to-first-success target: under 10 minutes.

## Brand-leak invariant

The strongest invariant: rendering the Acme fixture produces zero
company-brand tokens in any rendered file. The forbidden-token list
itself lives in the test code and the CI workflow — see
`tests/e2e/test_fresh_install.py::FORBIDDEN_TOKENS` and the
`templates` job in `.github/workflows/ci.yml`. Enforced by:

- `tests/e2e/test_fresh_install.py` — checks every file in the
  rendered scaffold for forbidden tokens.
- `tests/config/test_claude_templates.py` — checks each
  claude-context render against the forbidden list.
- `.github/workflows/ci.yml` `templates` job — same grep, runs on
  every PR + push.

## Pre-release checklist

- [ ] `make test` is green
- [ ] `./scripts/verify/fork-drill.sh` is green (7/7)
- [ ] `make skills` regenerates without changes (or the diff is intentional)
- [ ] Version bumped in `setup.py` and the matching `gitops-plugins`
      release
- [ ] Plugin-install drill walked through manually — see
      `scripts/verify/plugin-install-drill.md`
