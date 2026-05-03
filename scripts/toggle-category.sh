#!/usr/bin/env bash
# toggle-category.sh — enable or disable a feature category across all surfaces.
#
# Usage:
#   scripts/toggle-category.sh enable cluster
#   scripts/toggle-category.sh disable cluster
#
# What it does:
#   1. Toggles the category in .mcp.json's GITOPS_DISABLED_CATEGORIES env var
#      (so the MCP server stops/starts registering category tools).
#   2. Splices the category overlay (.claude/_categories/<cat>.md) into / out of
#      CLAUDE.md between matching <!-- CATEGORY:<cat>:START --> markers.
#   3. Adds / removes category-specific Bash allowlist entries from
#      .claude/settings.json using the deltas in
#      .claude/_categories/<cat>-allowlist.json.
#   4. Moves category-affiliated skills and agents between .claude/skills/ and
#      .claude/skills/_disabled/ (and the same for agents). Files matching the
#      patterns in .claude/_categories/<cat>-files.txt move together.
#   5. Re-runs scripts/gen-operation-skills.py and scripts/build-plugin.sh.
#
# Idempotent — running enable when already enabled (or vice versa) is a no-op.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_ROOT}"

ACTION="${1:-}"
CATEGORY="${2:-}"

if [[ -z "${ACTION}" ]] || [[ -z "${CATEGORY}" ]]; then
    echo "Usage: $0 enable|disable <category>"
    echo ""
    echo "Available categories (have a .claude/_categories/<name>.md overlay):"
    ls .claude/_categories/ 2>/dev/null | grep '\.md$' | sed 's/\.md$//' | sed 's/^/  - /' || echo "  (none)"
    exit 2
fi

case "${ACTION}" in
    enable|disable) ;;
    *) echo "ERROR: action must be 'enable' or 'disable', got '${ACTION}'" >&2; exit 2 ;;
esac

CATEGORY_OVERLAY=".claude/_categories/${CATEGORY}.md"
ALLOWLIST_DELTA=".claude/_categories/${CATEGORY}-allowlist.json"
FILES_LIST=".claude/_categories/${CATEGORY}-files.txt"
MCP_JSON=".mcp.json"
CLAUDE_MD="CLAUDE.md"
SETTINGS_JSON=".claude/settings.json"
SKILLS_DIR=".claude/skills"
AGENTS_DIR=".claude/agents"
DISABLED_SKILLS_DIR="${SKILLS_DIR}/_disabled"
DISABLED_AGENTS_DIR="${AGENTS_DIR}/_disabled"

if [[ ! -f "${CATEGORY_OVERLAY}" ]]; then
    echo "ERROR: no overlay file at ${CATEGORY_OVERLAY}" >&2
    exit 1
fi

# NOTE: Splice markers in CLAUDE.md follow the pattern
#   <!-- CATEGORY:<cat>:<section>:START --> ... <!-- CATEGORY:<cat>:<section>:END -->
# where <section> is a name that matches a <!-- SECTION: <section>:START/END -->
# block in the overlay file. A category may have multiple sections (e.g. cluster
# has both `docs` and `k8s_safety`); each is spliced independently.

# ---------------------------------------------------------------------------
# Step 1: Toggle env var in .mcp.json
# ---------------------------------------------------------------------------
python3 - <<PYEOF
import json, sys
from pathlib import Path

action = "${ACTION}"
category = "${CATEGORY}"
mcp_path = Path("${MCP_JSON}")
data = json.loads(mcp_path.read_text())

server = data.get("mcpServers", {}).get("server", {})
env = server.setdefault("env", {})
disabled = set(filter(None, env.get("GITOPS_DISABLED_CATEGORIES", "").split(",")))

if action == "disable":
    disabled.add(category)
elif action == "enable":
    disabled.discard(category)

if disabled:
    env["GITOPS_DISABLED_CATEGORIES"] = ",".join(sorted(disabled))
else:
    env.pop("GITOPS_DISABLED_CATEGORIES", None)
    if not env:
        server.pop("env", None)

mcp_path.write_text(json.dumps(data, indent=2) + "\n")
print(f"  [.mcp.json] disabled categories: {sorted(disabled) or '(none)'}")
PYEOF

# ---------------------------------------------------------------------------
# Step 2: Splice each <section> from the overlay file into matching markers
#         in CLAUDE.md. Disabled state replaces the spliced content with a
#         per-section stub comment.
# ---------------------------------------------------------------------------
python3 - <<PYEOF
import re
from pathlib import Path

action = "${ACTION}"
category = "${CATEGORY}"
overlay_path = Path("${CATEGORY_OVERLAY}")
claude_md = Path("${CLAUDE_MD}")

content = claude_md.read_text()
overlay = overlay_path.read_text()

# Find every <!-- CATEGORY:<cat>:<section>:START --> ... :END --> pair in CLAUDE.md
marker_pattern = re.compile(
    r"<!-- CATEGORY:" + re.escape(category) + r":(\w+):START -->.*?"
    r"<!-- CATEGORY:" + re.escape(category) + r":\1:END -->",
    re.S,
)
sections_in_claude = set(re.findall(
    r"<!-- CATEGORY:" + re.escape(category) + r":(\w+):START -->", content
))

if not sections_in_claude:
    print(f"  [CLAUDE.md] WARNING: no CATEGORY:{category}:*:START markers found — skipping splice")
else:
    for section in sorted(sections_in_claude):
        start_marker = f"<!-- CATEGORY:{category}:{section}:START -->"
        end_marker = f"<!-- CATEGORY:{category}:{section}:END -->"

        if action == "enable":
            # Find <!-- SECTION: <section>:START --> ... <!-- SECTION: <section>:END --> in overlay
            sec_pattern = re.compile(
                r"<!-- SECTION: " + re.escape(section) + r":START -->\n?(.*?)\n?<!-- SECTION: " + re.escape(section) + r":END -->",
                re.S,
            )
            m = sec_pattern.search(overlay)
            if not m:
                print(f"  [CLAUDE.md] WARNING: no SECTION '{section}' in overlay — leaving stub")
                continue
            section_body = m.group(1).strip()
            new_block = f"{start_marker}\n{section_body}\n{end_marker}"
        else:
            new_block = (
                f"{start_marker}\n"
                f"<!-- {category} category currently disabled (section: {section}). "
                f"Overlay lives in {overlay_path} (SECTION: {section}). "
                f"Re-enable with: scripts/toggle-category.sh enable {category} -->\n"
                f"{end_marker}"
            )

        sec_marker_pattern = re.compile(
            re.escape(start_marker) + r".*?" + re.escape(end_marker),
            re.S,
        )
        content = sec_marker_pattern.sub(new_block, content)
        print(f"  [CLAUDE.md] {action}d {category}:{section}")

    claude_md.write_text(content)
PYEOF

# ---------------------------------------------------------------------------
# Step 3: Add / remove allowlist entries in .claude/settings.json
# ---------------------------------------------------------------------------
if [[ -f "${ALLOWLIST_DELTA}" ]]; then
    python3 - <<PYEOF
import json
from pathlib import Path

action = "${ACTION}"
delta_path = Path("${ALLOWLIST_DELTA}")
settings_path = Path("${SETTINGS_JSON}")

delta = json.loads(delta_path.read_text())
add_entries = delta.get("permissions_allow_add", [])
settings = json.loads(settings_path.read_text())
allow = settings.setdefault("permissions", {}).setdefault("allow", [])
allow_set = set(allow)

if action == "enable":
    for entry in add_entries:
        if entry not in allow_set:
            allow.append(entry)
            allow_set.add(entry)
else:
    allow[:] = [e for e in allow if e not in set(add_entries)]

settings["permissions"]["allow"] = allow
settings_path.write_text(json.dumps(settings, indent=2) + "\n")
print(f"  [.claude/settings.json] {action}d {len(add_entries)} allowlist entries")
PYEOF
else
    echo "  [.claude/settings.json] no allowlist delta for ${CATEGORY} — skipping"
fi

# ---------------------------------------------------------------------------
# Step 4: Move skills and agents between active and _disabled
# ---------------------------------------------------------------------------
mkdir -p "${DISABLED_SKILLS_DIR}" "${DISABLED_AGENTS_DIR}"

# Default file patterns: anything starting with the category name + dash
SKILL_PATTERN_DEFAULT="${CATEGORY}-*"
AGENT_PATTERN_DEFAULT="${CATEGORY}.md"

# Override via .claude/_categories/<cat>-files.txt if present (one pattern per line,
# either skills/<pat> or agents/<pat>)
SKILL_PATTERNS=("${SKILL_PATTERN_DEFAULT}")
AGENT_PATTERNS=("${AGENT_PATTERN_DEFAULT}")
if [[ -f "${FILES_LIST}" ]]; then
    SKILL_PATTERNS=()
    AGENT_PATTERNS=()
    while IFS= read -r line; do
        [[ -z "${line}" || "${line}" =~ ^# ]] && continue
        if [[ "${line}" == skills/* ]]; then
            SKILL_PATTERNS+=("${line#skills/}")
        elif [[ "${line}" == agents/* ]]; then
            AGENT_PATTERNS+=("${line#agents/}")
        fi
    done < "${FILES_LIST}"
fi

move_files() {
    local kind="$1" src="$2" dst="$3"
    shift 3
    local moved=0
    for pattern in "$@"; do
        for path in ${src}/${pattern}; do
            [[ -e "${path}" ]] || continue
            local name
            name="$(basename "${path}")"
            mv "${path}" "${dst}/${name}"
            moved=$((moved + 1))
        done
    done
    echo "  [.claude/${kind}/] moved ${moved} entries → ${dst#.claude/}"
}

if [[ "${ACTION}" == "disable" ]]; then
    move_files "skills" "${SKILLS_DIR}" "${DISABLED_SKILLS_DIR}" "${SKILL_PATTERNS[@]}"
    move_files "agents" "${AGENTS_DIR}" "${DISABLED_AGENTS_DIR}" "${AGENT_PATTERNS[@]}"
else
    move_files "skills" "${DISABLED_SKILLS_DIR}" "${SKILLS_DIR}" "${SKILL_PATTERNS[@]}"
    move_files "agents" "${DISABLED_AGENTS_DIR}" "${AGENTS_DIR}" "${AGENT_PATTERNS[@]}"
fi

# ---------------------------------------------------------------------------
# Step 5: Regenerate operation skills + mirror to plugin
# ---------------------------------------------------------------------------
echo ""
echo "[toggle-category] regenerating operation skills..."
GITOPS_DISABLED_CATEGORIES="$(python3 -c "
import json
data = json.load(open('${MCP_JSON}'))
print(data.get('mcpServers', {}).get('server', {}).get('env', {}).get('GITOPS_DISABLED_CATEGORIES', ''))
")" python3 scripts/gen-operation-skills.py

echo ""
echo "[toggle-category] mirroring to plugin repo..."
bash scripts/build-plugin.sh > /dev/null

echo ""
echo "================================================================"
echo "  Category '${CATEGORY}' is now ${ACTION}d."
echo "================================================================"
if [[ "${ACTION}" == "enable" ]]; then
    echo "  Restart Claude Code to pick up the new tools/skills/agents."
else
    echo "  Restart Claude Code so it stops seeing the category."
fi
