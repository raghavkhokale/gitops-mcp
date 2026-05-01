#!/usr/bin/env bash
# build-plugin.sh — Mirror p1as-mcp Claude Code surface into the p1as-claude-plugins repo.
#
# Usage:
#   ./scripts/build-plugin.sh [<target-plugin-repo-path>]
#
# Defaults:
#   target = ../p1as-claude-plugins (sibling directory)
#
# What it does:
#   1. Validates that .claude/skills/, .claude/agents/, and .mcp.json exist in this repo.
#   2. Mirrors .claude/skills/ → <target>/p1as/skills/
#   3. Mirrors .claude/agents/ → <target>/p1as/agents/
#   4. Mirrors .mcp.json       → <target>/p1as/.mcp.json
#   5. Reads version from setup.py and updates <target>/p1as/.claude-plugin/plugin.json.
#   6. Prints a summary of everything mirrored.
#
# Prerequisites: bash 4+, rsync, python3 (for version extraction).

set -euo pipefail

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
TARGET_REPO="${1:-${REPO_ROOT}/../p1as-claude-plugins}"
TARGET_REPO="$(cd "${TARGET_REPO}" && pwd)"  # resolve to absolute path

SKILLS_SRC="${REPO_ROOT}/.claude/skills"
AGENTS_SRC="${REPO_ROOT}/.claude/agents"
HOOKS_SRC="${REPO_ROOT}/.claude/hooks"
MCP_SRC="${REPO_ROOT}/.mcp.json"
CLAUDE_MD_SRC="${REPO_ROOT}/CLAUDE.md"
# CLAUDE.md is split into smaller files (claude-*.md) loaded via @-imports
# from the top-level CLAUDE.md. Mirror all of them as siblings so the imports
# resolve in the plugin cache and in ~/.claude/ when the SessionStart hook
# copies them into place.

SKILLS_DST="${TARGET_REPO}/p1as/skills"
AGENTS_DST="${TARGET_REPO}/p1as/agents"
HOOKS_DST="${TARGET_REPO}/p1as/hooks"
MCP_DST="${TARGET_REPO}/p1as/.mcp.json"
CLAUDE_MD_DST="${TARGET_REPO}/p1as/CLAUDE.md"
CLAUDE_PARTS_DST_DIR="${TARGET_REPO}/p1as"
PLUGIN_JSON="${TARGET_REPO}/p1as/.claude-plugin/plugin.json"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
info()  { echo "[build-plugin] $*"; }
error() { echo "[build-plugin] ERROR: $*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# Validation — source files must exist (Phase A creates them)
# ---------------------------------------------------------------------------
info "Validating source files in ${REPO_ROOT} ..."

missing=()
[[ -d "${SKILLS_SRC}" ]] || missing+=(".claude/skills/")
[[ -d "${AGENTS_SRC}" ]] || missing+=(".claude/agents/")
[[ -d "${HOOKS_SRC}" ]]  || missing+=(".claude/hooks/")
[[ -f "${MCP_SRC}" ]]    || missing+=(".mcp.json")
[[ -f "${CLAUDE_MD_SRC}" ]] || missing+=("CLAUDE.md")

if [[ ${#missing[@]} -gt 0 ]]; then
    error "The following required source paths do not exist in ${REPO_ROOT}:
$(printf '  - %s\n' "${missing[@]}")

These are created by Phase A of the refactor. Run Phase A first, or confirm you
are executing this script from the correct repo root."
fi

info "All source paths validated."

# ---------------------------------------------------------------------------
# Validate target repo
# ---------------------------------------------------------------------------
[[ -d "${TARGET_REPO}" ]] || error "Target repo not found: ${TARGET_REPO}"
[[ -f "${PLUGIN_JSON}" ]] || error "plugin.json not found at ${PLUGIN_JSON} — target repo may be incomplete."

info "Target repo: ${TARGET_REPO}"

# ---------------------------------------------------------------------------
# Mirror skills
# ---------------------------------------------------------------------------
info "Mirroring .claude/skills/ → p1as/skills/ ..."
mkdir -p "${SKILLS_DST}"
rsync -av --delete --exclude='_*' "${SKILLS_SRC}/" "${SKILLS_DST}/"
SKILLS_COUNT="$(find "${SKILLS_DST}" -name "SKILL.md" | wc -l | tr -d ' ')"

# ---------------------------------------------------------------------------
# Mirror agents
# ---------------------------------------------------------------------------
info "Mirroring .claude/agents/ → p1as/agents/ ..."
mkdir -p "${AGENTS_DST}"
rsync -av --delete --exclude='_*' "${AGENTS_SRC}/" "${AGENTS_DST}/"
AGENTS_COUNT="$(find "${AGENTS_DST}" -name "*.md" | wc -l | tr -d ' ')"

# ---------------------------------------------------------------------------
# Mirror hooks (SessionStart hook injects CLAUDE.md into context)
# ---------------------------------------------------------------------------
info "Mirroring .claude/hooks/ → p1as/hooks/ ..."
mkdir -p "${HOOKS_DST}"
rsync -av --delete --exclude='_*' "${HOOKS_SRC}/" "${HOOKS_DST}/"
chmod +x "${HOOKS_DST}"/*.sh 2>/dev/null || true

# ---------------------------------------------------------------------------
# Mirror CLAUDE.md + claude-*.md split files (loaded via @-imports)
# ---------------------------------------------------------------------------
info "Mirroring CLAUDE.md → p1as/CLAUDE.md ..."
cp -f "${CLAUDE_MD_SRC}" "${CLAUDE_MD_DST}"

PARTS_FOUND=0
for part in "${REPO_ROOT}"/claude-*.md; do
    if [[ -f "${part}" ]]; then
        cp -f "${part}" "${CLAUDE_PARTS_DST_DIR}/$(basename "${part}")"
        PARTS_FOUND=$((PARTS_FOUND + 1))
    fi
done
info "Mirrored ${PARTS_FOUND} claude-*.md split file(s) → p1as/"

# ---------------------------------------------------------------------------
# Mirror .mcp.json
# ---------------------------------------------------------------------------
info "Mirroring .mcp.json → p1as/.mcp.json ..."
cp -f "${MCP_SRC}" "${MCP_DST}"

# ---------------------------------------------------------------------------
# Sync version from setup.py → plugin.json AND marketplace.json
# (single source of truth: setup.py. Both downstream files mirror it.)
# ---------------------------------------------------------------------------
info "Reading version from setup.py ..."
VERSION="$(grep -E '^\s*version\s*=' "${REPO_ROOT}/setup.py" | head -1 | sed -E 's/.*version[[:space:]]*=[[:space:]]*["'"'"']([^"'"'"']+)["'"'"'].*/\1/')"
if [[ -z "${VERSION}" ]]; then
    err "Could not parse version from setup.py"
    exit 1
fi
info "Found version: ${VERSION}"

MARKETPLACE_JSON="${TARGET_REPO}/.claude-plugin/marketplace.json"

# Update plugin.json AND marketplace.json so they stay in lockstep
VERSION="${VERSION}" PLUGIN_JSON="${PLUGIN_JSON}" MARKETPLACE_JSON="${MARKETPLACE_JSON}" python3 - <<'PYEOF'
import json, os, sys

version = os.environ["VERSION"]
plugin_json_path = os.environ["PLUGIN_JSON"]
marketplace_json_path = os.environ["MARKETPLACE_JSON"]

# 1. plugin.json — single 'version' field
with open(plugin_json_path) as f:
    plugin = json.load(f)
plugin["version"] = version
with open(plugin_json_path, "w") as f:
    json.dump(plugin, f, indent=2)
    f.write("\n")
print(f"[build-plugin] plugin.json version set to {version}")

# 2. marketplace.json — version lives inside plugins[<name='p1as'>].version
if os.path.exists(marketplace_json_path):
    with open(marketplace_json_path) as f:
        marketplace = json.load(f)
    updated = False
    for p in marketplace.get("plugins", []):
        if p.get("name") == "p1as":
            p["version"] = version
            updated = True
    if updated:
        with open(marketplace_json_path, "w") as f:
            json.dump(marketplace, f, indent=2)
            f.write("\n")
        print(f"[build-plugin] marketplace.json plugins[name=p1as].version set to {version}")
    else:
        print(f"[build-plugin] WARN: no plugins[name=p1as] entry found in marketplace.json")
else:
    print(f"[build-plugin] WARN: {marketplace_json_path} not found — skipping marketplace.json sync")
PYEOF

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo ""
echo "================================================================"
echo "  build-plugin.sh — Mirror complete"
echo "================================================================"
echo "  Source repo   : ${REPO_ROOT}"
echo "  Target repo   : ${TARGET_REPO}"
echo "  Skills mirrored : ${SKILLS_COUNT} SKILL.md files → p1as/skills/"
echo "  Agents mirrored : ${AGENTS_COUNT} .md files     → p1as/agents/"
echo "  MCP config    : .mcp.json → p1as/.mcp.json"
echo "  Plugin version  : ${VERSION} (written to p1as/.claude-plugin/plugin.json)"
echo "================================================================"
echo ""
echo "Next steps:"
echo "  cd ${TARGET_REPO}"
echo "  git add -A"
echo "  git commit -m \"chore: mirror p1as plugin v${VERSION}\""
echo "  git tag v${VERSION}"
echo "  git push && git push --tags"
