#!/usr/bin/env bash
# С v1/v2 версия — константа схемы: единая версия, без подверсий и минорных номеров.
# Свежесть развёрнутой копии определяется rules_hash (scripts/rules-hash.sh),
# а не цифрой. Здесь проверяются только согласованность маркера и semver пакета:
#  1. AGENTS.md bootstrap_version и inline «skill vN» в SKILL.md — одно и то же
#     число в двух форматах, обязаны совпадать (если SKILL.md присутствует).
#  2. plugin.json (major.minor) >= версии схемы: Claude Code предлагает
#     обновление только когда растёт version в plugin.json.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

plugin_version=$(grep -oE '"version"[[:space:]]*:[[:space:]]*"[0-9]+\.[0-9]+' .claude-plugin/plugin.json | grep -oE '[0-9]+\.[0-9]+$')
agents_raw=$(grep -oE '^bootstrap_version:[[:space:]]*v?[0-9]+(\.[0-9]+)?' AGENTS.md | grep -oE '[0-9]+(\.[0-9]+)?$')

echo "plugin.json version (major.minor): $plugin_version"
echo "AGENTS.md bootstrap_version:        ${agents_raw:-<none>}"

if [[ -z "$plugin_version" || -z "$agents_raw" ]]; then
  echo "::error::Could not extract version fields — check plugin.json or AGENTS.md format." >&2
  exit 1
fi

normalize() {
  local v="$1"
  [[ "$v" == *.* ]] || v="${v}.0"
  printf '%s' "$v"
}

if [[ -f "skills/living-wiki/SKILL.md" ]]; then
  skill_raw=$(grep -oE '\(skill v[0-9]+(\.[0-9]+)?\)' skills/living-wiki/SKILL.md | grep -oE '[0-9]+(\.[0-9]+)?' || true)
  echo "SKILL.md skill version:             ${skill_raw:-<none>}"
  if [[ -n "$skill_raw" && "$(normalize "$agents_raw")" != "$(normalize "$skill_raw")" ]]; then
    echo "::error::AGENTS.md bootstrap_version ($agents_raw) and SKILL.md (skill v$skill_raw) must match exactly — they are the same marker." >&2
    exit 1
  fi
fi

ver_ge() {
  local a_major=${1%%.*} a_minor=${1#*.} b_major=${2%%.*} b_minor=${2#*.}
  if (( 10#$a_major != 10#$b_major )); then
    (( 10#$a_major > 10#$b_major ))
  else
    (( 10#$a_minor >= 10#$b_minor ))
  fi
}

if ! ver_ge "$plugin_version" "$(normalize "$agents_raw")"; then
  echo "::error::plugin.json version ($plugin_version) is behind the rules marker ($agents_raw) — bump plugin.json." >&2
  exit 1
fi

# Verify rules_hash sync between AGENTS.md and skills/living-wiki/SKILL.md
if [[ -f "skills/living-wiki/SKILL.md" ]]; then
  agents_hash=$(grep -oE '^rules_hash:[[:space:]]*[0-9a-f]+' AGENTS.md | awk '{print $2}' || true)
  skill_hash=$(grep -oE '^rules_hash:[[:space:]]*[0-9a-f]+' skills/living-wiki/SKILL.md | awk '{print $2}' || true)
  if [[ -n "$agents_hash" && -n "$skill_hash" && "$agents_hash" != "$skill_hash" ]]; then
    echo "::error::rules_hash mismatch between AGENTS.md ($agents_hash) and skills/living-wiki/SKILL.md ($skill_hash)." >&2
    exit 1
  fi
fi

# Verify marketplace.json living-wiki displayName matches plugin.json version
full_plugin_ver=$(grep -oE '"version"[[:space:]]*:[[:space:]]*"[0-9]+\.[0-9]+\.[0-9]+' .claude-plugin/plugin.json | grep -oE '[0-9]+\.[0-9]+\.[0-9]+$' || true)
if [[ -n "$full_plugin_ver" && -f ".claude-plugin/marketplace.json" ]]; then
  PYTHON_CMD="python3"
  command -v python3 &>/dev/null || PYTHON_CMD="python"
  "$PYTHON_CMD" - "$full_plugin_ver" <<'PY'
import json, sys
ver = sys.argv[1]
data = json.load(open(".claude-plugin/marketplace.json", encoding="utf-8"))
for item in data.get("plugins", []):
    if item.get("name") == "living-wiki":
        dn = item.get("displayName", "")
        if f"v{ver}" not in dn:
            print(f"::error::marketplace.json displayName ({dn}) does not match plugin version v{ver}", file=sys.stderr)
            sys.exit(1)
PY
fi

echo "OK: plugin.json ($plugin_version) >= rules marker ($agents_raw)"
