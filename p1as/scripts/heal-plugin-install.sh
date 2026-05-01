#!/usr/bin/env bash
# heal-plugin-install.sh — restore a clean user-scoped, globally-enabled plugin install.
#
# Use this when slash commands stop showing up in Claude Code (CLI or VS Code), or
# when something has written a project-scoped install / project-local disable that's
# overriding the user-global setup. Idempotent — safe to re-run.
#
# Flags:
#   --check    Don't make changes; exit 0 if state is healthy, 1 if something needs healing.
#   --quiet    Suppress per-step output (useful for hooks).
#
# What it does (when state needs healing):
#   1. Re-mirrors the plugin from p1as-mcp/.claude/* to the plugin repo
#   2. Bumps the patch version in setup.py so Claude treats it as a fresh install
#   3. Copies the plugin contents into ~/.claude/plugins/cache/ at the new version
#   4. Writes a user-scoped install entry into ~/.claude/plugins/installed_plugins.json
#   5. Sets enabledPlugins[p1as@p1as-claude-plugins] = true in ~/.claude/settings.json
#   6. Sweeps every .claude/settings.local.json under ~/pingcloud/ and removes any
#      project-local enabledPlugins entry for this plugin (so user-global wins everywhere)
#
# After running, restart your CLI Claude session and reload the VS Code window.

set -euo pipefail

# Resolve REPO_ROOT by walking up from this script's location looking for
# setup.py (the marker of the source repo root). This works regardless of
# whether the script lives at <repo>/scripts/, <repo>/p1as/scripts/, a symlink,
# or has been pip-installed via package_data.
SCRIPT_PATH="$(readlink -f "${BASH_SOURCE[0]}" 2>/dev/null || python3 -c "import os,sys; print(os.path.realpath(sys.argv[1]))" "${BASH_SOURCE[0]}")"
REPO_ROOT=""
_dir="$(dirname "${SCRIPT_PATH}")"
for _ in 1 2 3 4 5; do
    if [[ -f "${_dir}/setup.py" ]]; then
        REPO_ROOT="${_dir}"
        break
    fi
    _dir="$(dirname "${_dir}")"
done

# Fallback to the canonical dev-clone location if walk-up didn't find setup.py.
if [[ -z "${REPO_ROOT}" && -f "${HOME}/pingcloud/upgrades/p1as-mcp/setup.py" ]]; then
    REPO_ROOT="${HOME}/pingcloud/upgrades/p1as-mcp"
fi

if [[ -z "${REPO_ROOT}" ]]; then
    echo "[heal-plugin-install] ERROR: cannot locate p1as-mcp source repo." >&2
    echo "  This script needs the source clone (with setup.py + .claude/) to do" >&2
    echo "  its full job (re-mirror + version bump). Either:" >&2
    echo "    (a) clone p1as-mcp to ~/pingcloud/upgrades/p1as-mcp/, or" >&2
    echo "    (b) skip this and use Claude Code's built-in /plugin install p1as@p1as-claude-plugins" >&2
    exit 1
fi

PLUGIN_REPO="$(cd "${REPO_ROOT}/.." && pwd)/p1as-claude-plugins"
PLUGIN_KEY="p1as@p1as-claude-plugins"

CHECK_ONLY=0
QUIET=0
for arg in "$@"; do
    case "${arg}" in
        --check) CHECK_ONLY=1 ;;
        --quiet) QUIET=1 ;;
        -h|--help)
            sed -n '2,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \?//'
            exit 0
            ;;
    esac
done

log() { [[ "${QUIET}" -eq 0 ]] && echo "$@"; return 0; }

cd "${REPO_ROOT}"

# ---------------------------------------------------------------------------
# Health check — exit 0 if state is healthy, otherwise continue (or exit 1 in --check mode)
# ---------------------------------------------------------------------------
HEALTHY=$(python3 - "${PLUGIN_KEY}" <<'PYEOF'
import json
import subprocess
import sys
from pathlib import Path

plugin_key = sys.argv[1]
home = Path.home()
issues = []

# 1. Install entry exists at user scope?
ip = home / ".claude" / "plugins" / "installed_plugins.json"
if not ip.exists():
    issues.append("no installed_plugins.json")
else:
    data = json.loads(ip.read_text())
    entries = data.get("plugins", {}).get(plugin_key, [])
    if not entries:
        issues.append("plugin not in installed_plugins.json")
    else:
        for e in entries:
            if e.get("scope") != "user":
                issues.append(f"install scope is {e.get('scope')!r}, expected user")
            if "projectPath" in e:
                issues.append(f"install has projectPath={e['projectPath']!r}")

# 2. User-global enabled?
sp = home / ".claude" / "settings.json"
if sp.exists():
    s = json.loads(sp.read_text())
    if s.get("enabledPlugins", {}).get(plugin_key) is not True:
        issues.append(f"user-global enabledPlugins[{plugin_key}] is not True")

# 3. No project-local override?
result = subprocess.run(
    ["find", str(home / "pingcloud"), "-maxdepth", "5",
     "-name", "settings.local.json", "-path", "*/.claude/*"],
    capture_output=True, text=True
)
for path in filter(None, result.stdout.strip().split("\n")):
    try:
        d = json.loads(Path(path).read_text())
        if plugin_key in d.get("enabledPlugins", {}):
            issues.append(f"project-local override at {path}")
    except Exception:
        pass

if issues:
    print("BROKEN")
    for i in issues:
        print(f"  - {i}", file=sys.stderr)
else:
    print("HEALTHY")
PYEOF
)

if [[ "${HEALTHY}" == "HEALTHY" ]]; then
    log "[heal-plugin-install] state is healthy — nothing to do"
    exit 0
fi

if [[ "${CHECK_ONLY}" -eq 1 ]]; then
    log "[heal-plugin-install] state needs healing (run without --check to fix)"
    exit 1
fi

log "[heal-plugin-install] state needs healing — proceeding"

echo "================================================================"
echo "  heal-plugin-install.sh"
echo "================================================================"
echo "  Source repo : ${REPO_ROOT}"
echo "  Plugin repo : ${PLUGIN_REPO}"
echo ""

# Step 1 — bump version
CURRENT_VERSION="$(grep -oE 'version="[0-9]+\.[0-9]+\.[0-9]+"' setup.py | head -1 | sed 's/version="//;s/"//')"
IFS='.' read -r MAJOR MINOR PATCH <<< "${CURRENT_VERSION}"
NEW_PATCH=$((PATCH + 1))
NEW_VERSION="${MAJOR}.${MINOR}.${NEW_PATCH}"
sed -i '' "s/version=\"${CURRENT_VERSION}\"/version=\"${NEW_VERSION}\"/" setup.py
echo "[1/6] Bumped setup.py version: ${CURRENT_VERSION} → ${NEW_VERSION}"

# Step 2 — re-mirror
echo "[2/6] Re-mirroring plugin..."
bash scripts/build-plugin.sh > /dev/null
echo "      ✓ mirrored to ${PLUGIN_REPO}"

# Step 3 — populate cache at new version
CACHE_BASE="${HOME}/.claude/plugins/cache/p1as-claude-plugins/p1as"
NEW_CACHE="${CACHE_BASE}/${NEW_VERSION}"
mkdir -p "${CACHE_BASE}"
# Remove old cached versions (clean slate)
find "${CACHE_BASE}" -mindepth 1 -maxdepth 1 -type d -exec rm -rf {} +
cp -R "${PLUGIN_REPO}/p1as/." "${NEW_CACHE}/"
echo "[3/6] Cache populated at ${NEW_CACHE}"

# Step 4 — write user-scoped install entry
python3 - "${NEW_VERSION}" "${NEW_CACHE}" "${PLUGIN_KEY}" <<'PYEOF'
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

new_version, new_cache, plugin_key = sys.argv[1], sys.argv[2], sys.argv[3]
ip = Path.home() / ".claude" / "plugins" / "installed_plugins.json"
data = json.loads(ip.read_text()) if ip.exists() else {"version": 2, "plugins": {}}
data.setdefault("plugins", {})
now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
data["plugins"][plugin_key] = [{
    "scope": "user",
    "installPath": new_cache,
    "version": new_version,
    "installedAt": now,
    "lastUpdated": now,
}]
ip.write_text(json.dumps(data, indent=2) + "\n")
print(f"[4/6] installed_plugins.json: {plugin_key} → user scope, v{new_version}")
PYEOF

# Step 5 — enable in user-global settings
python3 - "${PLUGIN_KEY}" <<'PYEOF'
import json
import sys
from pathlib import Path

plugin_key = sys.argv[1]
sp = Path.home() / ".claude" / "settings.json"
sd = json.loads(sp.read_text()) if sp.exists() else {}
sd.setdefault("enabledPlugins", {})[plugin_key] = True
sp.write_text(json.dumps(sd, indent=2) + "\n")
print(f"[5/6] ~/.claude/settings.json: enabledPlugins[{plugin_key}] = true")
PYEOF

# Step 6 — sweep project-local settings.local.json files
python3 - "${PLUGIN_KEY}" <<'PYEOF'
import json
import subprocess
import sys
from pathlib import Path

plugin_key = sys.argv[1]
result = subprocess.run(
    ["find", str(Path.home() / "pingcloud"), "-maxdepth", "5",
     "-name", "settings.local.json", "-path", "*/.claude/*"],
    capture_output=True, text=True
)
swept = 0
for path in filter(None, result.stdout.strip().split("\n")):
    p = Path(path)
    pd = json.loads(p.read_text())
    ep = pd.get("enabledPlugins", {})
    if plugin_key in ep:
        del ep[plugin_key]
        if ep:
            pd["enabledPlugins"] = ep
        else:
            pd.pop("enabledPlugins", None)
        p.write_text(json.dumps(pd, indent=2) + "\n")
        swept += 1
print(f"[6/6] Scrubbed plugin entry from {swept} project-local settings file(s)")
PYEOF

echo ""
echo "================================================================"
echo "  Done. Plugin v${NEW_VERSION} installed at user scope, enabled globally."
echo "================================================================"
echo "  Next steps:"
echo "    1. Exit any active Claude Code CLI session and re-run 'claude'"
echo "    2. Reload your VS Code window (Cmd+Shift+P → Developer: Reload Window)"
echo "    3. Test: /p1as:do (with no args) should ask one open-ended question"
echo ""
