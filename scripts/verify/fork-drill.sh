#!/usr/bin/env bash
# fork-drill.sh — manual end-to-end verification of the
# "stranger forks the repo" path. Walks through install, scaffold,
# config-show round-trip, and a smoke check of the rendered
# documentation. Run this on a fresh laptop / VM / container before
# cutting a release tag.
#
# Usage:
#   ./scripts/verify/fork-drill.sh
#
# Time-to-first-success target: under 10 minutes.
#
# What this drill does NOT cover:
#   - Real git-host adapter calls (need a real GitHub/GitLab account
#     + auth tokens). Run the matching contract tests under
#     tests/adapters/ with E2E_GITHUB_TOKEN etc. set.
#   - The Claude Code plugin install path. See plugin-install-drill.sh
#     for that.

set -euo pipefail

DRILL_DIR="${DRILL_DIR:-${TMPDIR:-/tmp}/gitops-mcp-fork-drill-$$}"
GITOPS_MCP_REPO="${GITOPS_MCP_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"

red() { printf '\033[31m%s\033[0m\n' "$*"; }
green() { printf '\033[32m%s\033[0m\n' "$*"; }
blue() { printf '\033[34m%s\033[0m\n' "$*"; }

step() { blue "=== $* ==="; }
ok() { green "  OK  $*"; }
fail() { red "  FAIL  $*"; exit 1; }

cleanup() {
    if [[ -n "${KEEP:-}" ]]; then
        blue "[KEEP=1] leaving drill dir at $DRILL_DIR"
    else
        rm -rf "$DRILL_DIR"
    fi
}
trap cleanup EXIT

step "Setup"
mkdir -p "$DRILL_DIR"
cd "$DRILL_DIR"
ok "drill dir: $DRILL_DIR"
ok "gitops-mcp source: $GITOPS_MCP_REPO"

step "1. CLI is on PATH"
if ! command -v gitops-mcp >/dev/null 2>&1; then
    fail "gitops-mcp not on PATH. Run: pipx install '$GITOPS_MCP_REPO'"
fi
gitops-mcp --version 2>/dev/null || gitops-mcp --help >/dev/null
ok "gitops-mcp invocable"

step "2. Init the Acme example into a fresh dir"
gitops-mcp init "$DRILL_DIR/acme-project" \
    --config-from "$GITOPS_MCP_REPO/tests/fixtures/config/acme.yaml" \
    >/dev/null
[[ -f "$DRILL_DIR/acme-project/gitops.yaml" ]] || fail "gitops.yaml missing"
[[ -f "$DRILL_DIR/acme-project/CLAUDE.md" ]] || fail "CLAUDE.md missing"
[[ -f "$DRILL_DIR/acme-project/.mcp.json" ]] || fail ".mcp.json missing"
ok "scaffold rendered with all expected files"

step "3. config show round-trips through the loader"
cd "$DRILL_DIR/acme-project"
got="$(gitops-mcp config show --no-sources --format json 2>/dev/null \
    | python3 -c "import json,sys; print(json.load(sys.stdin)['org']['name'])")"
[[ "$got" == "AcmeCorp" ]] || fail "org.name round-trip failed: got '$got'"
ok "org.name round-trips: AcmeCorp"

step "4. No company-brand leaks in the rendered scaffold"
# Delegate to the pytest where the forbidden-token list lives — keeps
# the brand tokens in exactly one place (the test code's local
# obfuscated set) instead of duplicating them in this script.
if (cd "$GITOPS_MCP_REPO" && pytest tests/e2e/test_fresh_install.py::test_acme_scaffold_has_zero_brand_leaks -q >/dev/null 2>&1); then
    ok "Acme scaffold is brand-clean"
else
    fail "brand-leak test failed — run pytest in $GITOPS_MCP_REPO to see the offending tokens"
fi

step "5. .mcp.json server name derives from product_prefix"
server_name="$(python3 -c "
import json
mcp = json.load(open('$DRILL_DIR/acme-project/.mcp.json'))
print(list(mcp['mcpServers'])[0])
")"
# Acme fixture has product_prefix=platform → server name 'platform'
[[ "$server_name" == "platform" ]] || fail "expected 'platform', got '$server_name'"
ok "MCP server name = $server_name"

step "6. Workflow B uses gh (not glab) for the GitHub fixture"
if ! grep -q 'gh pr create' "$DRILL_DIR/acme-project/claude-workflow-b.md"; then
    fail "claude-workflow-b.md missing 'gh pr create' for GitHub-flavored fixture"
fi
if grep -q 'glab mr create' "$DRILL_DIR/acme-project/claude-workflow-b.md"; then
    fail "claude-workflow-b.md contains 'glab mr create' — wrong provider"
fi
ok "Workflow B PR command matches the configured git host"

step "7. ArgoCD-CLI rule absent for Flux fixture"
if grep -q 'ArgoCD — never use the CLI' \
        "$DRILL_DIR/acme-project/claude-universal-rules.md"; then
    fail "Acme uses Flux but the ArgoCD-CLI rule is rendered"
fi
ok "ArgoCD-CLI rule correctly omitted (Acme uses Flux)"

green ""
green "=== fork drill PASSED ==="
green "Time to repeat for a real fork: clone the repo, run pipx install, then this script."
green ""
echo "Next steps for a real fork:"
echo "  1. Set GITOPS_GIT_HOST__BASE_URL and run gitops-mcp config show — confirm override."
echo "  2. Set up an auth token (GH_TOKEN, GITLAB_TOKEN) for your git host."
echo "  3. Run a real read-only tool (e.g. gitops-mcp tenant list against your config)."
echo "  4. Install the Claude Code plugin — see scripts/verify/plugin-install-drill.md."
