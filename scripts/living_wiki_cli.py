#!/usr/bin/env python3
"""
Living Wiki CLI — Cross-platform management and verification tool.
Usage:
    python scripts/living_wiki_cli.py hash [--check] [--update]
    python scripts/living_wiki_cli.py sync-pointers
    python scripts/living_wiki_cli.py check-pointers
    python scripts/living_wiki_cli.py check-version
    python scripts/living_wiki_cli.py check-json
    python scripts/living_wiki_cli.py check-size [FILE] [--profile compact|standard|expanded]
    python scripts/living_wiki_cli.py doctor [--dir PATH] [--profile compact|standard|expanded] [--strict] [--json]
    python scripts/living_wiki_cli.py skill-index [--dir PATH] [--all] [--json]
    python scripts/living_wiki_cli.py search QUERY [--dir PATH] [--type TYPE] [--compact] [--limit N] [--all] [--json]
    python scripts/living_wiki_cli.py slice FILE LINE [--context N] [--dir PATH] [--json]
    python scripts/living_wiki_cli.py constants [--dir PATH] [--scope SCOPE] [--conflicts-only] [--export-json PATH] [--force] [--json]
    python scripts/living_wiki_cli.py check-upstream [--dir PATH] [--skill NAME] [--interval-days N] [--update] [--quiet] [--force] [--json]
    python scripts/living_wiki_cli.py lock {acquire|release|status} [--agent AGENT] [--ttl SECONDS] [--timeout SECONDS]
    python scripts/living_wiki_cli.py journal {append|consolidate|status} [--agent AGENT] [--section SECTION] [FACT]
    python scripts/living_wiki_cli.py pack [INPUT] [-o OUTPUT] [--mode {auto,trace,arch,code}]
    python scripts/living_wiki_cli.py unpack INPUT [-o OUTPUT_DIR] [--reconstruct-sections]
    python scripts/living_wiki_cli.py query INPUT QUERY [--budget TOKENS] [--tokenizer TOKENIZER]
    python scripts/living_wiki_cli.py stats INPUT
    python scripts/living_wiki_cli.py migrate {--to-almf|--to-md} [--input PATH] [--output PATH] [--force]
"""

import sys
import os
import re
import json
import time
import uuid
import hashlib
import shutil
import argparse
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def resolve_memory_path(path_str="MEMORY.md"):
    """Путь к файлу памяти: относительный ищем сначала в текущей папке, потом в корне.

    Без этого check-size, запущенный из проекта, клеил путь к ROOT и молча мерил
    MEMORY.md самого инструмента вместо файла проекта.
    """
    candidate = Path(path_str)
    if candidate.is_absolute():
        return candidate
    if candidate.exists():
        return candidate.resolve()
    return ROOT / candidate
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from almf.types import (
        EntityType,
        SectionType,
        MemoryGraph,
        ALMFHeader,
        SectionEntry,
        Entity,
        HEADER_SIZE,
        SECTION_ENTRY_SIZE,
    )
    from almf.codec import save_to_file, load_from_file
    from almf.parser import parse_markdown, parse_directory, parse_file
    from almf.index import SimHashIndex
    from almf.query import render_context
    from almf.cli import _cmd_stats as almf_stats_cmd
    _ALMF_AVAILABLE = True
    _ALMF_IMPORT_ERROR = None
except ImportError as err:
    _ALMF_AVAILABLE = False
    _ALMF_IMPORT_ERROR = str(err)

TARGET_POINTERS = [
    ".agents/rules/living-wiki.md",
    ".clinerules",
    ".cursor/rules/living-wiki.md",
    ".github/copilot-instructions.md",
    ".junie/guidelines.md",
    ".kiro/steering/living-wiki.md",
    ".qoder/rules/living-wiki.md",
    ".windsurf/rules/living-wiki.md",
]

PROFILES = {
    "compact": {"warning": 5400, "ceiling": 6000},
    "standard": {"warning": 13500, "ceiling": 15000},
    "expanded": {"warning": 45000, "ceiling": 50000},
}

CANONICAL_SECTIONS = [
    "О пользователе",
    "Проект и стек",
    "Решения",
    "Грабли",
    "Открытые вопросы",
]

VALID_SKILL_KINDS = {"procedure", "registry"}
VALID_SKILL_STATUSES = {"active", "superseded", "archived"}
AGENTS_WARN_BYTES = 16000
AGENTS_ERROR_BYTES = 20000
TOPIC_WARN_BYTES = 15 * 1024
FACT_WARN_CHARS = 200
SKILL_WARN_LINES = 150
SKILL_INDEX_HINT_COUNT = 7


def _compute_agents_hash(agents_file: Path):
    raw_bytes = agents_file.read_bytes()
    lines = [
        line.replace(b"\r", b"")
        for line in raw_bytes.splitlines(keepends=True)
        if not line.startswith(b"rules_hash:")
    ]
    computed = hashlib.sha256(b"".join(lines)).hexdigest()
    m = re.search(r"^rules_hash:\s*([0-9a-f]+)", raw_bytes.decode("utf-8", errors="replace"), re.M)
    stored = m.group(1) if m else None
    return stored, computed


def _parse_frontmatter(text: str):
    """Parse flat YAML frontmatter (including '>' and '|' block scalars) without external dependencies."""
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---\n"):
        return {}, norm
    end_idx = norm.find("\n---", 4)
    if end_idx == -1:
        return {}, norm
    after = norm[end_idx + 4:]
    if after and not after.startswith("\n"):
        return {}, norm
    fm_block = norm[4:end_idx]
    body = after[1:] if after.startswith("\n") else after
    meta = {}
    fm_lines = fm_block.splitlines()
    i = 0
    while i < len(fm_lines):
        line = fm_lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            i += 1
            continue
        key, val = stripped.split(":", 1)
        key = key.strip()
        val = val.strip()
        if val in (">", "|", ">-", "|-"):
            fold = val.startswith(">")
            block = []
            i += 1
            while i < len(fm_lines):
                nxt = fm_lines[i]
                if nxt.startswith((" ", "\t")) or not nxt.strip():
                    block.append(nxt.strip())
                    i += 1
                else:
                    break
            sep = " " if fold else "\n"
            meta[key] = sep.join(p for p in block if p).strip()
            continue
        if val and val[0] not in ("'", '"'):
            val = re.split(r"\s+#", val, maxsplit=1)[0].strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        meta[key] = val
        i += 1
    return meta, body


def _strip_code_spans_and_blocks(text: str) -> str:
    """Remove fenced code blocks and inline code spans before link/wikilink checks."""
    out_lines = []
    in_fence = False
    for line in text.replace("\r", "").splitlines():
        if re.match(r"^\s*```", line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        cleaned = re.sub(r"`[^`\n]*`", "", line)
        out_lines.append(cleaned)
    return "\n".join(out_lines)


def _find_wikilinks(text: str):
    cleaned = _strip_code_spans_and_blocks(text)
    return re.findall(r"\[\[[^\]\n]+\]\]", cleaned)


def _collect_skill_records(project_dir: Path):
    skills_dir = project_dir / "skills"
    if not skills_dir.is_dir():
        return []
    records = []
    for entry in sorted(skills_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        skill_file = entry / "SKILL.md"
        if not skill_file.is_file():
            continue
        raw = skill_file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        meta, body = _parse_frontmatter(raw)
        lines = raw.splitlines()
        records.append({
            "dir_name": entry.name,
            "path": skill_file,
            "rel_path": f"skills/{entry.name}/SKILL.md",
            "meta": meta,
            "body": body,
            "raw": raw,
            "line_count": len(lines),
            "name": meta.get("name", "") or entry.name,
            "description": meta.get("description", ""),
            "updated": meta.get("updated", ""),
            "kind": (meta.get("kind", "") or "procedure").lower(),
            "status": (meta.get("status", "") or "active").lower(),
            "superseded_by": meta.get("superseded_by", ""),
            "rules_hash": meta.get("rules_hash", ""),
            "vendored": (entry / "upstream.json").is_file(),
            "upstream_file": entry / "upstream.json",
        })
    return records


def cmd_hash(args):
    agents_file = ROOT / "AGENTS.md"
    if not agents_file.exists():
        print("::error::AGENTS.md not found", file=sys.stderr)
        return 1

    raw_bytes = agents_file.read_bytes()
    stored, computed = _compute_agents_hash(agents_file)

    if getattr(args, "check", False):
        if not stored:
            print("::error::No rules_hash found in AGENTS.md frontmatter", file=sys.stderr)
            return 1
        if computed != stored:
            print(f"::error::rules_hash mismatch: stored ({stored}) != computed ({computed})", file=sys.stderr)
            return 1
        print(f"OK: rules_hash {computed} matches content")
        return 0

    if getattr(args, "update", False):
        text = raw_bytes.decode("utf-8")
        if re.search(r"^rules_hash:\s*[0-9a-f]+", text, re.M):
            new_text = re.sub(r"^rules_hash:\s*[0-9a-f]+", f"rules_hash: {computed}", text, flags=re.M)
        else:
            new_text = f"rules_hash: {computed}\n" + text
        with open(agents_file, "wb") as f:
            f.write(new_text.encode("utf-8"))
        print(f"Updated rules_hash in AGENTS.md to {computed}")
        return 0

    print(computed)
    return 0


def cmd_sync_pointers(args):
    source = ROOT / "templates" / "rule-pointer.md"
    if not source.exists():
        print(f"::error::Template not found: {source}", file=sys.stderr)
        return 1

    content = source.read_text(encoding="utf-8").replace("\r\n", "\n")

    # Clean up legacy .clinerules directory if present
    cline_dir = ROOT / ".clinerules"
    if cline_dir.is_dir():
        print("Removing legacy .clinerules directory...")
        shutil.rmtree(cline_dir)

    for rel_path in TARGET_POINTERS:
        dest = ROOT / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8", newline="\n")
        print(f"synced {rel_path}")

    print("OK: all rule pointers synced successfully")
    return 0


def cmd_check_pointers(args):
    source = ROOT / "templates" / "rule-pointer.md"
    if not source.exists():
        print(f"::error::Template not found: {source}", file=sys.stderr)
        return 1

    expected = source.read_text(encoding="utf-8").replace("\r\n", "\n")
    failed = False

    for rel_path in TARGET_POINTERS:
        dest = ROOT / rel_path
        if not dest.is_file():
            print(f"::error::{rel_path} does not exist — run sync-pointers", file=sys.stderr)
            failed = True
            continue
        actual = dest.read_text(encoding="utf-8").replace("\r\n", "\n")
        if actual != expected:
            print(f"::error::{rel_path} is out of sync with {source} — run sync-pointers", file=sys.stderr)
            failed = True

    if failed:
        return 1
    print("OK: all rule pointer files are in sync")
    return 0


def cmd_check_version(args):
    plugin_path = ROOT / ".claude-plugin" / "plugin.json"
    agents_path = ROOT / "AGENTS.md"
    skill_path = ROOT / "skills" / "living-wiki" / "SKILL.md"

    plugin_ver = None
    if plugin_path.exists():
        try:
            data = json.loads(plugin_path.read_text(encoding="utf-8"))
            plugin_ver = data.get("version")
        except Exception as e:
            print(f"::error::Failed to parse {plugin_path}: {e}", file=sys.stderr)
            return 1

    agents_ver = None
    if agents_path.exists():
        text = agents_path.read_text(encoding="utf-8")
        m = re.search(r"^bootstrap_version:\s*v?([0-9]+(?:\.[0-9]+)?)", text, re.M)
        if m:
            agents_ver = m.group(1)

    skill_ver = None
    if skill_path.exists():
        text = skill_path.read_text(encoding="utf-8")
        m = re.search(r"\(skill v([0-9]+(?:\.[0-9]+)?)\)", text)
        if m:
            skill_ver = m.group(1)

    print(f"plugin.json version:        {plugin_ver or '<none>'}")
    print(f"AGENTS.md bootstrap_version: {agents_ver or '<none>'}")
    print(f"SKILL.md skill version:      {skill_ver or '<none>'}")

    if not plugin_ver or not agents_ver:
        print("::error::Could not extract version fields from plugin.json or AGENTS.md", file=sys.stderr)
        return 1

    if skill_ver and agents_ver != skill_ver:
        print(f"::error::AGENTS.md bootstrap_version ({agents_ver}) and SKILL.md ({skill_ver}) mismatch", file=sys.stderr)
        return 1

    def to_tuple(v):
        parts = v.split(".")
        return (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)

    if to_tuple(plugin_ver) < to_tuple(agents_ver):
        print(f"::error::plugin.json ({plugin_ver}) is behind rules marker ({agents_ver})", file=sys.stderr)
        return 1

    if agents_path.exists() and skill_path.exists():
        agents_hash, _ = _compute_agents_hash(agents_path)
        skill_meta, _ = _parse_frontmatter(skill_path.read_text(encoding="utf-8"))
        skill_hash = skill_meta.get("rules_hash")
        if agents_hash and skill_hash and agents_hash != skill_hash:
            print(
                f"::error::rules_hash mismatch between AGENTS.md ({agents_hash}) and SKILL.md ({skill_hash})",
                file=sys.stderr,
            )
            return 1

    marketplace_path = ROOT / ".claude-plugin" / "marketplace.json"
    if marketplace_path.exists():
        try:
            mp = json.loads(marketplace_path.read_text(encoding="utf-8"))
            for item in mp.get("plugins", []):
                if item.get("name") == "living-wiki":
                    dn = item.get("displayName", "")
                    if f"v{plugin_ver}" not in dn:
                        print(
                            f"::error::marketplace.json living-wiki displayName ({dn}) does not match plugin version v{plugin_ver}",
                            file=sys.stderr,
                        )
                        return 1
        except Exception as e:
            print(f"::error::Failed to parse {marketplace_path}: {e}", file=sys.stderr)
            return 1

    print(f"OK: version synchronization verified (plugin {plugin_ver} >= rules {agents_ver})")
    return 0


def cmd_check_json(args):
    json_files = [
        ROOT / ".claude-plugin" / "plugin.json",
        ROOT / ".claude-plugin" / "marketplace.json",
        ROOT / "hooks" / "hooks.json",
    ]
    failed = False
    for jf in json_files:
        if not jf.exists():
            continue
        try:
            json.loads(jf.read_text(encoding="utf-8"))
            print(f"OK: {jf.relative_to(ROOT)}")
        except Exception as e:
            print(f"::error::{jf.relative_to(ROOT)} is not valid JSON: {e}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


def cmd_check_size(args):
    target = resolve_memory_path(args.file or "MEMORY.md")

    if not target.exists():
        print(f"::error::Target file {target} does not exist", file=sys.stderr)
        return 1

    raw_text = target.read_text(encoding="utf-8")
    clean_text = raw_text.replace("\r", "")
    char_count = len(clean_text)
    byte_count = len(clean_text.encode("utf-8"))
    token_est = int(char_count / 1.5)

    profile = PROFILES.get(args.profile, PROFILES["compact"])
    warning = profile["warning"]
    ceiling = profile["ceiling"]

    pct = (char_count / ceiling) * 100
    status = "OK"
    exit_code = 0

    if char_count > ceiling:
        status = "OVERFLOW (Eviction Required)"
        exit_code = 1
    elif char_count >= warning:
        status = "WARNING (Approaching Threshold)"

    print("=" * 60)
    print(f"File:               {target.name}")
    print(f"Characters:         {char_count:,} / {ceiling:,} ({pct:.1f}%)")
    print(f"Warning Threshold:  {warning:,} characters")
    print(f"UTF-8 Bytes:        {byte_count:,} bytes")
    print(f"Estimated Tokens:   ~{token_est:,} tokens (Cyrillic ~1.5 ch/tok)")
    print(f"Status:             {status}")
    print("=" * 60)
    return exit_code


def _parse_const_scalar(raw_value: str, quoted: bool):
    if quoted:
        return raw_value
    low = raw_value.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if re.fullmatch(r"-?\d+", raw_value):
        try:
            return int(raw_value)
        except ValueError:
            pass
    if re.fullmatch(r"-?\d+\.\d+", raw_value):
        try:
            return float(raw_value)
        except ValueError:
            pass
    return raw_value


def _const_norm_key(val):
    if isinstance(val, bool):
        return ("bool", val)
    if isinstance(val, (int, float)):
        return ("num", float(val))
    return ("str", str(val).strip())


def _collect_default_constants(project_dir: Path):
    """Collect all `- [default] key = value [scope: ...]` entries across Markdown layers."""
    targets = []
    for top in ("MEMORY.md", "PROJECT_RULES.md"):
        p = project_dir / top
        if p.is_file():
            targets.append((top, p))
    memory_dir = project_dir / "memory"
    if memory_dir.is_dir():
        for p in sorted(memory_dir.glob("*.md"), key=lambda x: x.name.lower()):
            targets.append((f"memory/{p.name}", p))
    for sk in _collect_skill_records(project_dir):
        if sk["status"] == "active":
            targets.append((sk["rel_path"], sk["path"]))

    default_re = re.compile(r"^\s*-\s+\[default\]\s*(.*)$", re.I)
    scope_re = re.compile(r"\[scope:\s*([^\]]+?)\s*\]", re.I)
    prov_re = re.compile(r"\s*\((?:ист|было):[^)]*\)\s*", re.I)
    placeholder_re = re.compile(r"^(?:<[^>]*>|\?+|tbd|todo|позже|n/a)$", re.I)

    entries = []
    invalid = []
    for rel, path in targets:
        try:
            text = path.read_text(encoding="utf-8", errors="replace").replace("\r", "")
        except Exception:
            continue
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), 1):
            if re.match(r"^\s*```", line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            m = default_re.match(line)
            if not m:
                continue
            payload = m.group(1).strip()
            if "=" not in payload:
                invalid.append({"path": rel, "line": lineno, "raw": payload, "reason": "missing '='"})
                continue
            raw_key, raw_rest = payload.split("=", 1)
            key = raw_key.strip().strip("`")
            if not key or re.search(r"\s", key) or "<" in key or ">" in key:
                invalid.append({"path": rel, "line": lineno, "raw": payload, "reason": f"invalid key '{key}'"})
                continue
            scope = "global"
            sm = scope_re.search(raw_rest)
            if sm:
                scope = sm.group(1).strip().lower() or "global"
                raw_rest = scope_re.sub(" ", raw_rest)
            raw_rest = prov_re.sub(" ", raw_rest).strip()
            quoted = False
            val_str = raw_rest
            if len(val_str) >= 2 and val_str[0] == val_str[-1] and val_str[0] in ('"', "'"):
                quoted = True
                val_str = val_str[1:-1]
            elif len(val_str) >= 2 and val_str[0] == "`" and val_str[-1] == "`":
                val_str = val_str[1:-1].strip()
            else:
                val_str = val_str.strip()
            if not val_str or placeholder_re.match(val_str):
                invalid.append({"path": rel, "line": lineno, "raw": payload, "reason": "empty or placeholder value"})
                continue
            typed = _parse_const_scalar(val_str, quoted)
            entries.append({
                "key": key.lower(),
                "display_key": key,
                "scope": scope,
                "value": typed,
                "raw_value": val_str,
                "norm": _const_norm_key(typed),
                "path": rel,
                "line": lineno,
            })

    grouped = {}
    for e in entries:
        grouped.setdefault((e["key"], e["scope"]), []).append(e)

    conflicts = []
    for (k, sc), items in sorted(grouped.items()):
        distinct = {it["norm"] for it in items}
        if len(distinct) > 1:
            conflicts.append({"key": k, "scope": sc, "entries": items})

    return entries, invalid, conflicts


def cmd_constants(args):
    """List active `[default] key = value [scope: ...]` constants and optionally export JSON."""
    project_dir = Path(getattr(args, "dir", None) or Path.cwd()).resolve()
    scope_filter = (getattr(args, "scope", None) or "").strip().lower()
    conflicts_only = bool(getattr(args, "conflicts_only", False))
    export_path_arg = getattr(args, "export_json", None)
    force = bool(getattr(args, "force", False))
    as_json = bool(getattr(args, "json", False))

    if not project_dir.is_dir():
        print(f"::error::Directory does not exist: {project_dir}", file=sys.stderr)
        return 1

    entries, invalid, conflicts = _collect_default_constants(project_dir)
    if scope_filter:
        entries = [e for e in entries if e["scope"] == scope_filter]
        conflicts = [c for c in conflicts if c["scope"] == scope_filter]

    conflict_keys = {(c["key"], c["scope"]) for c in conflicts}
    if conflicts_only:
        entries = [e for e in entries if (e["key"], e["scope"]) in conflict_keys]

    if export_path_arg:
        if conflicts and not force:
            print(
                f"::error::Refusing to export JSON: {len(conflicts)} conflict(s) found. Resolve conflicts or pass --force.",
                file=sys.stderr,
            )
            return 1
        out_path = Path(export_path_arg)
        if not out_path.is_absolute():
            out_path = (project_dir / out_path).resolve()
        scopes_present = sorted({e["scope"] for e in entries})
        if scope_filter or scopes_present == ["global"] or not scopes_present:
            payload = {e["key"]: e["value"] for e in entries}
        else:
            payload = {}
            for e in entries:
                payload.setdefault(e["scope"], {})[e["key"]] = e["value"]
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        tmp_out.replace(out_path)
        print(f"OK: exported {len(entries)} constant(s) -> {out_path}")
        return 0

    if as_json:
        print(json.dumps({
            "dir": str(project_dir),
            "entries": [{k: v for k, v in e.items() if k != "norm"} for e in entries],
            "invalid": invalid,
            "conflicts": [
                {
                    "key": c["key"],
                    "scope": c["scope"],
                    "entries": [{k: v for k, v in it.items() if k != "norm"} for it in c["entries"]],
                }
                for c in conflicts
            ],
        }, ensure_ascii=False, indent=2))
        return 1 if conflicts else 0

    if not entries and not invalid:
        print("No [default] constants found.")
        return 0

    by_scope = {}
    for e in entries:
        by_scope.setdefault(e["scope"], []).append(e)

    for sc in sorted(by_scope):
        print(f"[{sc}]")
        for e in by_scope[sc]:
            flag = " [CONFLICT]" if (e["key"], e["scope"]) in conflict_keys else ""
            print(f"  - {e['key']} = {e['raw_value']} ({e['path']}:{e['line']}){flag}")
    for inv in invalid:
        print(f"  [INVALID] {inv['path']}:{inv['line']}: {inv['reason']} ({inv['raw']})")
    if conflicts:
        print(f"Conflicts: {len(conflicts)}")
        return 1
    return 0


def cmd_doctor(args):
    """Audit a Living Wiki project directory for structural, size, link, rules, and skill issues."""
    project_dir = Path(getattr(args, "dir", None) or Path.cwd()).resolve()
    profile_name = getattr(args, "profile", "compact") or "compact"
    profile = PROFILES.get(profile_name, PROFILES["compact"])
    strict = bool(getattr(args, "strict", False))
    as_json = bool(getattr(args, "json", False))

    if not project_dir.is_dir():
        print(f"::error::Directory does not exist: {project_dir}", file=sys.stderr)
        return 1

    findings = []

    def add(level, code, path, message):
        findings.append({"level": level, "code": code, "path": path, "message": message})

    is_self_repo = (project_dir == ROOT.resolve())
    agents_stored_hash = None

    # 1. Root cleanliness & parallel memory check
    try:
        root_names = {p.name for p in project_dir.iterdir()}
    except Exception as err:
        add("error", "DIR_READ_ERROR", ".", f"Cannot read directory: {err}")
        root_names = set()

    for bad_dir in ("notes", "brain"):
        if bad_dir in root_names and (project_dir / bad_dir).is_dir():
            add("warning", "PARALLEL_MEMORY", bad_dir, f"Parallel memory directory '{bad_dir}/' found; merge into MEMORY.md / memory/.")
    if "memory.md" in root_names and (project_dir / "memory.md").is_file():
        add("warning", "PARALLEL_MEMORY", "memory.md", "Lowercase 'memory.md' found alongside canonical MEMORY.md.")

    # 2. AGENTS.md checks
    agents_file = project_dir / "AGENTS.md"
    if agents_file.is_file():
        try:
            raw_bytes = agents_file.read_bytes()
            agents_text = raw_bytes.decode("utf-8")
            agents_size = len(raw_bytes)
            if agents_size > AGENTS_ERROR_BYTES:
                add(
                    "error",
                    "AGENTS_TOO_LARGE",
                    "AGENTS.md",
                    f"{agents_size:,} bytes (> {AGENTS_ERROR_BYTES:,}): high truncation risk on ~24 KB prompt limits; move domain rules to PROJECT_RULES.md.",
                )
            elif agents_size > AGENTS_WARN_BYTES:
                add(
                    "warning",
                    "AGENTS_LARGE",
                    "AGENTS.md",
                    f"{agents_size:,} bytes (> {AGENTS_WARN_BYTES:,}): consider moving domain rules to PROJECT_RULES.md.",
                )
            stored, computed = _compute_agents_hash(agents_file)
            agents_stored_hash = stored
            if not stored:
                add("warning", "AGENTS_NO_HASH", "AGENTS.md", "Missing rules_hash in AGENTS.md frontmatter.")
            elif stored != computed:
                lvl = "error" if is_self_repo else "warning"
                add(
                    lvl,
                    "AGENTS_HASH_DRIFT",
                    "AGENTS.md",
                    f"rules_hash mismatch (stored {stored[:12]}... != computed {computed[:12]}...). Do not auto-overwrite; diff against upstream or move domain rules to PROJECT_RULES.md.",
                )
        except UnicodeDecodeError as err:
            add("error", "INVALID_UTF8", "AGENTS.md", f"Invalid UTF-8 encoding: {err}")
    else:
        add("warning", "AGENTS_MISSING", "AGENTS.md", "AGENTS.md not found in project root.")

    # 3. MEMORY.md checks
    mem_file = project_dir / "MEMORY.md"
    mem_text = ""
    mem_clean = ""
    if not mem_file.is_file():
        add("error", "MEM_MISSING", "MEMORY.md", "MEMORY.md not found in project root.")
    else:
        try:
            mem_raw = mem_file.read_bytes()
            mem_text = mem_raw.decode("utf-8")
            mem_clean = mem_text.replace("\r", "")
            char_count = len(mem_clean)
            if char_count > profile["ceiling"]:
                add(
                    "error",
                    "MEM_OVERFLOW",
                    "MEMORY.md",
                    f"{char_count:,} / {profile['ceiling']:,} chars (profile: {profile_name}): eviction required.",
                )
            elif char_count >= profile["warning"]:
                add(
                    "warning",
                    "MEM_WARNING",
                    "MEMORY.md",
                    f"{char_count:,} / {profile['ceiling']:,} chars (>= {profile['warning']:,}, profile: {profile_name}).",
                )

            for sec in CANONICAL_SECTIONS:
                if f"## {sec}" not in mem_clean:
                    add("warning", "MEM_SECTION_MISSING", "MEMORY.md", f"Missing canonical section '## {sec}'.")

            wikilinks = _find_wikilinks(mem_clean)
            if wikilinks:
                add("error", "WIKILINK_BANNED", "MEMORY.md", f"Found forbidden wikilinks: {', '.join(wikilinks[:5])}.")

            pointer_re = re.compile(r"memory/[^\s\)\]>\"'`]+\.md")
            long_lines = []
            for idx, line in enumerate(mem_clean.splitlines(), 1):
                s = line.strip()
                if s.startswith("- ") and len(s) > FACT_WARN_CHARS and not re.match(r"^-\s+.*—\s+memory/", s):
                    long_lines.append((idx, len(s)))
            if long_lines:
                sample = ", ".join(f"L{ln}({sz})" for ln, sz in long_lines[:5])
                add("warning", "FACT_TOO_LONG", "MEMORY.md", f"{len(long_lines)} bullet line(s) > {FACT_WARN_CHARS} chars: {sample}.")

            log_noise_prefix_re = re.compile(
                r"^-\s+(?:\*\*)?(?:Итог|Сделано|Выполнено|Готово|Релиз|Выпуск|Отчёт|Отчет)(?:\b|[:\s])",
                re.I,
            )
            final_artifact_re = re.compile(r"(?:_FINAL\.mp4|\bFINAL\.mp4|\b_FINAL\b)")
            noise_lines = []
            for idx, line in enumerate(mem_clean.splitlines(), 1):
                s = line.strip()
                if not s.startswith("- "):
                    continue
                if "[default]" in s.lower() or "— memory/" in s or s.startswith("- ⚠"):
                    continue
                if log_noise_prefix_re.match(s) or final_artifact_re.search(s):
                    noise_lines.append(idx)
            if noise_lines:
                sample = ", ".join(f"L{ln}" for ln in noise_lines[:5])
                add(
                    "warning",
                    "MEM_LOG_NOISE",
                    "MEMORY.md",
                    f"{len(noise_lines)} session/release log line(s) in hot MEMORY.md ({sample}); extract [default] constants or move logs to memory/<release>.md.",
                )

            mem_stripped = _strip_code_spans_and_blocks(mem_clean)
            checked_refs = set()
            for m in pointer_re.finditer(mem_stripped):
                ref = m.group(0)
                if "<" in ref or ">" in ref or "*" in ref or ref in checked_refs:
                    continue
                checked_refs.add(ref)
                ref_path = project_dir / ref
                if not ref_path.is_file():
                    add("error", "BROKEN_MEMORY_LINK", "MEMORY.md", f"Referenced topic file does not exist: {ref}.")
        except UnicodeDecodeError as err:
            add("error", "INVALID_UTF8", "MEMORY.md", f"Invalid UTF-8 encoding: {err}")

    # 4. memory/ cold storage checks
    memory_dir = project_dir / "memory"
    if memory_dir.is_dir():
        for entry in sorted(memory_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir():
                add("error", "MEMORY_NESTED_DIR", f"memory/{entry.name}", "Nested subdirectories inside memory/ are forbidden; use flat memory/<topic>-<subtopic>.md.")
                continue
            if entry.suffix.lower() != ".md":
                continue
            rel = f"memory/{entry.name}"
            try:
                raw_bytes = entry.read_bytes()
                topic_text = raw_bytes.decode("utf-8")
                if len(raw_bytes) > TOPIC_WARN_BYTES:
                    add("warning", "TOPIC_TOO_LARGE", rel, f"{len(raw_bytes):,} bytes (> {TOPIC_WARN_BYTES:,}): split into flat subtopics.")
                wl = _find_wikilinks(topic_text)
                if wl:
                    add("error", "WIKILINK_BANNED", rel, f"Found forbidden wikilinks: {', '.join(wl[:5])}.")
                if mem_clean and entry.name not in mem_clean:
                    add("warning", "TOPIC_ORPHAN", rel, "Topic file is not referenced in MEMORY.md.")
            except UnicodeDecodeError as err:
                add("error", "INVALID_UTF8", rel, f"Invalid UTF-8 encoding: {err}")

    # 5. skills/ checks
    skills = _collect_skill_records(project_dir)
    skill_dir_names = {s["dir_name"] for s in skills}
    active_count = 0
    for sk in skills:
        rel = sk["rel_path"]
        meta = sk["meta"]
        if not meta.get("name"):
            add("error", "SKILL_NO_NAME", rel, "Missing 'name' in SKILL.md frontmatter.")
        if not sk["description"]:
            add("error", "SKILL_NO_DESC", rel, "Missing 'description' in SKILL.md frontmatter.")
        elif not sk["vendored"] and "use when" not in sk["description"].lower():
            add("warning", "SKILL_TRIGGER_MISSING", rel, "Description should include a 'Use when ...' trigger.")
        if not sk["updated"] and not sk["vendored"]:
            add("warning", "SKILL_NO_UPDATED", rel, "Missing 'updated' date in SKILL.md frontmatter.")

        if sk["kind"] not in VALID_SKILL_KINDS:
            add("error", "SKILL_INVALID_KIND", rel, f"Invalid kind '{sk['kind']}' (expected: procedure | registry).")
        if sk["status"] not in VALID_SKILL_STATUSES:
            add("error", "SKILL_INVALID_STATUS", rel, f"Invalid status '{sk['status']}' (expected: active | superseded | archived).")

        if sk["status"] == "superseded":
            if not sk["superseded_by"]:
                add("error", "SKILL_MISSING_SUPERSEDED_BY", rel, "Status is 'superseded' but 'superseded_by' is empty.")
            elif sk["superseded_by"] not in skill_dir_names:
                add("warning", "SKILL_BROKEN_SUPERSEDED_BY", rel, f"superseded_by target '{sk['superseded_by']}' not found in skills/.")

        if sk["dir_name"] == "living-wiki" and sk["rules_hash"] and agents_stored_hash:
            if sk["rules_hash"] != agents_stored_hash:
                lvl = "error" if is_self_repo else "warning"
                add(
                    lvl,
                    "SKILL_HASH_DRIFT",
                    rel,
                    f"rules_hash in skills/living-wiki/SKILL.md ({sk['rules_hash'][:12]}...) != AGENTS.md ({agents_stored_hash[:12]}...).",
                )

        if sk["status"] == "active":
            active_count += 1
            if sk["line_count"] > SKILL_WARN_LINES:
                add("warning", "SKILL_TOO_LONG", rel, f"{sk['line_count']} lines (> {SKILL_WARN_LINES}): move details into details.md.")
            if not sk["vendored"]:
                body = sk["body"]
                if sk["kind"] == "procedure":
                    req_sections = ["Когда применять", "Шаги", "Грабли", "Проверка"]
                else:
                    req_sections = ["Когда применять", "Правила"]
                for sec in req_sections:
                    if not re.search(rf"^##\s+{re.escape(sec)}\b", body, re.M):
                        add("warning", "SKILL_SECTION_MISSING", rel, f"Missing recommended section '## {sec}' for kind={sk['kind']}.")
        if sk["vendored"]:
            try:
                u_data = json.loads(sk["upstream_file"].read_text(encoding="utf-8"))
                for req_key in ("repo", "path", "commit_sha"):
                    if not u_data.get(req_key):
                        add("error", "UPSTREAM_INVALID", f"skills/{sk['dir_name']}/upstream.json", f"Missing required field '{req_key}'.")
            except Exception as err:
                add("error", "UPSTREAM_INVALID", f"skills/{sk['dir_name']}/upstream.json", f"Invalid JSON: {err}")

    if active_count > SKILL_INDEX_HINT_COUNT:
        add("info", "SKILL_INDEX_HINT", "skills/", f"{active_count} active skills found (> {SKILL_INDEX_HINT_COUNT}); use 'living_wiki_cli.py skill-index' for a compact view.")

    # 6. [default] constants, conflicts, and defaults.json drift checks
    const_entries, const_invalid, const_conflicts = _collect_default_constants(project_dir)
    for inv in const_invalid:
        add("warning", "CONST_INVALID", f"{inv['path']}:{inv['line']}", f"Invalid [default] entry ({inv['reason']}): {inv['raw']}")
    for conf in const_conflicts:
        locs = ", ".join(f"{it['path']}:{it['line']}={it['raw_value']}" for it in conf["entries"])
        add("warning", "CONST_CONFLICT", conf["scope"], f"Conflicting [default] '{conf['key']}' in scope '{conf['scope']}': {locs}")

    defaults_json = project_dir / "scripts" / "presets" / "defaults.json"
    if defaults_json.is_file():
        try:
            d_data = json.loads(defaults_json.read_text(encoding="utf-8"))
            if isinstance(d_data, dict):
                global_map = d_data.get("global") if isinstance(d_data.get("global"), dict) else d_data
                for ce in const_entries:
                    if ce["scope"] == "global":
                        cfg_map = global_map
                    elif isinstance(d_data.get(ce["scope"]), dict):
                        cfg_map = d_data[ce["scope"]]
                    else:
                        continue
                    if ce["key"] in cfg_map and _const_norm_key(cfg_map[ce["key"]]) != ce["norm"]:
                        add(
                            "warning",
                            "CONFIG_DRIFT",
                            f"{ce['path']}:{ce['line']}",
                            f"'{ce['key']}' [{ce['scope']}] is '{ce['raw_value']}' in Markdown vs '{cfg_map[ce['key']]}' in scripts/presets/defaults.json.",
                        )
        except Exception as err:
            add("warning", "CONFIG_INVALID", "scripts/presets/defaults.json", f"Invalid JSON: {err}")

    errors = sum(1 for f in findings if f["level"] == "error")
    warnings = sum(1 for f in findings if f["level"] == "warning")
    exit_code = 1 if (errors > 0 or (strict and warnings > 0)) else 0

    if as_json:
        print(json.dumps({
            "dir": str(project_dir),
            "profile": profile_name,
            "errors": errors,
            "warnings": warnings,
            "findings": findings,
        }, ensure_ascii=False, indent=2))
        return exit_code

    print(f"Living Wiki Doctor: {project_dir} (profile={profile_name})")
    for f in findings:
        tag = {"error": "[ERROR]", "warning": "[WARN] ", "info": "[INFO] "}[f["level"]]
        print(f"  {tag} {f['code']} ({f['path']}): {f['message']}")
    status_lbl = "FAIL" if exit_code else "OK"
    print(f"Result: {status_lbl} ({errors} error(s), {warnings} warning(s))")
    return exit_code


def cmd_skill_index(args):
    """Print a compact index of skills in a project directory."""
    project_dir = Path(getattr(args, "dir", None) or Path.cwd()).resolve()
    show_all = bool(getattr(args, "all", False))
    as_json = bool(getattr(args, "json", False))

    if not project_dir.is_dir():
        print(f"::error::Directory does not exist: {project_dir}", file=sys.stderr)
        return 1

    records = _collect_skill_records(project_dir)
    if not show_all:
        records = [r for r in records if r["status"] == "active"]

    if as_json:
        payload = [
            {
                "name": r["name"],
                "dir": r["dir_name"],
                "path": r["rel_path"],
                "kind": r["kind"],
                "status": r["status"],
                "superseded_by": r["superseded_by"],
                "updated": r["updated"],
                "description": r["description"],
                "lines": r["line_count"],
            }
            for r in records
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if not records:
        print("No matching skills found.")
        return 0

    print(f"Skills ({len(records)}):")
    for r in records:
        extra = f", superseded_by={r['superseded_by']}" if r["status"] == "superseded" and r["superseded_by"] else ""
        upd = r["updated"] or "n/a"
        desc = r["description"].replace("\n", " ").strip()
        if len(desc) > 140:
            desc = desc[:137] + "..."
        print(f"  - {r['name']} [kind={r['kind']}, status={r['status']}{extra}, updated={upd}]: {desc}")
    return 0


def cmd_search(args):
    """Search directly across Markdown memory and skills without packing into ALMF."""
    project_dir = Path(getattr(args, "dir", None) or Path.cwd()).resolve()
    query = (args.query or "").strip()
    limit = max(1, int(getattr(args, "limit", 10) or 10))
    include_all = bool(getattr(args, "all", False))
    compact = bool(getattr(args, "compact", False))
    kind_filter = (getattr(args, "type", "all") or "all").lower()
    as_json = bool(getattr(args, "json", False))

    if not project_dir.is_dir():
        print(f"::error::Directory does not exist: {project_dir}", file=sys.stderr)
        return 1
    if not query:
        print("::error::Empty search query", file=sys.stderr)
        return 1

    q_lower = query.lower()
    tokens = re.findall(r"[\w\u0400-\u04FF]+", q_lower)
    if not tokens:
        tokens = [q_lower]

    targets = []
    if kind_filter in ("all", "memory", "pitfall", "decision"):
        p = project_dir / "MEMORY.md"
        if p.is_file():
            targets.append(("MEMORY.md", p, 1.25))
    if kind_filter in ("all", "rules", "decision"):
        p = project_dir / "PROJECT_RULES.md"
        if p.is_file():
            targets.append(("PROJECT_RULES.md", p, 1.15))
    if kind_filter in ("all", "topic", "pitfall", "decision"):
        memory_dir = project_dir / "memory"
        if memory_dir.is_dir():
            for p in sorted(memory_dir.glob("*.md"), key=lambda x: x.name.lower()):
                targets.append((f"memory/{p.name}", p, 1.0))
    if kind_filter in ("all", "skill", "pitfall", "decision"):
        for sk in _collect_skill_records(project_dir):
            if include_all or sk["status"] == "active":
                targets.append((sk["rel_path"], sk["path"], 1.05))

    hits = []
    for rel, path, boost in targets:
        try:
            text = path.read_text(encoding="utf-8", errors="replace").replace("\r", "")
        except Exception:
            continue
        section = ""
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                section = stripped.lstrip("#").strip()
            sec_lower = section.lower()
            if kind_filter == "pitfall" and not re.search(r"грабл|pitfall|bug|ловуш|ошибк|анти-паттерн|провал", sec_lower):
                continue
            if kind_filter == "decision" and not re.search(r"решен|decision|правил|архитектур|rules", sec_lower):
                continue
            l_lower = stripped.lower()
            score = 0.0
            if q_lower in l_lower:
                score += 4.0
            matched_tokens = 0
            for tok in tokens:
                if tok in l_lower:
                    score += 2.0
                    matched_tokens += 1
                elif len(tok) >= 4 and tok[:4] in l_lower:
                    score += 1.0
                    matched_tokens += 1
                elif tok in sec_lower:
                    score += 0.5
            if score <= 0 or matched_tokens == 0:
                continue
            if "грабли" in sec_lower:
                score += 0.25
            hits.append({
                "path": rel,
                "line": lineno,
                "section": section,
                "score": round(score * boost, 2),
                "text": stripped,
            })

    hits.sort(key=lambda h: (-h["score"], h["path"], h["line"]))
    top_hits = hits[:limit]

    if as_json:
        out = (
            [{"path": h["path"], "line": h["line"], "section": h["section"], "score": h["score"]} for h in top_hits]
            if compact else top_hits
        )
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if not top_hits:
        print("[No matching Markdown lines found]")
        return 0

    for h in top_hits:
        sec_info = f" [{h['section']}]" if h["section"] else ""
        if compact:
            print(f"{h['path']}:{h['line']} ({h['score']:.2f}){sec_info}")
            continue
        snippet = h["text"]
        if len(snippet) > 180:
            snippet = snippet[:177] + "..."
        print(f"{h['path']}:{h['line']} ({h['score']:.2f}){sec_info}: {snippet}")
    return 0


def cmd_slice(args):
    """Show lines around a search hit (progressive disclosure without loading whole files)."""
    project_dir = Path(getattr(args, "dir", None) or Path.cwd()).resolve()
    rel_file = args.file
    target_line = max(1, int(args.line))
    context = max(0, int(getattr(args, "context", 5) if getattr(args, "context", None) is not None else 5))
    as_json = bool(getattr(args, "json", False))

    if not project_dir.is_dir():
        print(f"::error::Directory does not exist: {project_dir}", file=sys.stderr)
        return 1

    candidate = (project_dir / rel_file).resolve()
    try:
        candidate.relative_to(project_dir)
    except ValueError:
        print(f"::error::Path escapes project directory: {rel_file}", file=sys.stderr)
        return 1

    if not candidate.is_file():
        print(f"::error::File not found: {rel_file}", file=sys.stderr)
        return 1

    lines = candidate.read_text(encoding="utf-8", errors="replace").replace("\r", "").splitlines()
    start = max(1, target_line - context)
    end = min(len(lines), target_line + context)
    rel_norm = candidate.relative_to(project_dir).as_posix()

    rows = [{"line": idx, "target": idx == target_line, "text": lines[idx - 1]} for idx in range(start, end + 1)]
    if as_json:
        print(json.dumps({"path": rel_norm, "line": target_line, "start": start, "end": end, "lines": rows}, ensure_ascii=False, indent=2))
        return 0

    print(f"=== {rel_norm}:{start}-{end} ===")
    for r in rows:
        marker = ">" if r["target"] else " "
        print(f"{marker} {r['line']:>4}: {r['text']}")
    return 0


def _default_http_get_text(url: str, timeout: float = 4.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "living-wiki-cli/2.2"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _validate_upstream_skill_md(content: str, expected_name: str):
    norm = content.replace("\r\n", "\n").replace("\r", "\n")
    size = len(norm.encode("utf-8"))
    if size < 150 or size > 100000:
        return False, f"unexpected size ({size} bytes)"
    meta, _ = _parse_frontmatter(norm)
    if not meta.get("name"):
        return False, "missing 'name' in YAML frontmatter"
    if expected_name and meta.get("name") != expected_name:
        return False, f"frontmatter name '{meta.get('name')}' != '{expected_name}'"
    return True, ""


def cmd_check_upstream(args, _fetch_fn=None):
    """Weekly, offline-safe upstream version check (and optional pinned update) for vendored skills."""
    if getattr(args, "dir", None):
        project_dir = Path(args.dir).resolve()
    elif (Path.cwd() / "skills").is_dir():
        project_dir = Path.cwd().resolve()
    else:
        project_dir = ROOT.resolve()

    skills_dir = project_dir / "skills"
    if not skills_dir.is_dir():
        if not getattr(args, "quiet", False):
            print("No skills/ directory found.")
        return 0

    only_skill = getattr(args, "skill", None)
    do_update = bool(getattr(args, "update", False))
    quiet = bool(getattr(args, "quiet", False))
    force = bool(getattr(args, "force", False))
    as_json = bool(getattr(args, "json", False))
    override_days = getattr(args, "interval_days", None)
    fetch = _fetch_fn or _default_http_get_text

    cache_path = project_dir / ".cache" / "living-wiki-upstream.json"
    cache = {}
    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    now = time.time()
    results = []
    cache_dirty = False
    retry_backoff = 6 * 3600  # avoid hammering network when offline

    for entry in sorted(skills_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir():
            continue
        if only_skill and entry.name != only_skill:
            continue
        up_file = entry / "upstream.json"
        if not up_file.is_file():
            continue
        try:
            meta = json.loads(up_file.read_text(encoding="utf-8"))
        except Exception as err:
            results.append({"skill": entry.name, "status": "error", "message": f"invalid upstream.json: {err}"})
            continue

        repo = meta.get("repo", "").strip()
        rel_path = meta.get("path", "").strip()
        local_sha = meta.get("commit_sha", "").strip()
        local_tag = meta.get("tag", "").strip()
        interval_days = float(override_days if override_days is not None else meta.get("interval_days", 7))
        key = f"{entry.name}:{repo}:{rel_path}"
        state = cache.get(key, {})

        if not repo or not rel_path or not local_sha:
            results.append({"skill": entry.name, "status": "error", "message": "upstream.json missing repo/path/commit_sha"})
            continue

        last_checked = float(state.get("last_checked", 0) or 0)
        last_error_at = float(state.get("last_error_at", 0) or 0)
        if not force:
            if last_checked and (now - last_checked) < interval_days * 86400:
                results.append({"skill": entry.name, "status": "cached", "local_sha": local_sha[:7], "tag": local_tag})
                continue
            if last_error_at and (now - last_error_at) < retry_backoff:
                results.append({"skill": entry.name, "status": "backoff", "local_sha": local_sha[:7], "tag": local_tag})
                continue

        try:
            commits_url = f"https://api.github.com/repos/{repo}/commits?path={rel_path}&per_page=1"
            commits = json.loads(fetch(commits_url))
            if not commits or not isinstance(commits, list) or not commits[0].get("sha"):
                raise ValueError("empty commits response")
            remote_sha = commits[0]["sha"].strip()
            remote_date = (commits[0].get("commit", {}).get("committer", {}).get("date") or "")[:10]
            remote_tag = local_tag
            try:
                tags_url = f"https://api.github.com/repos/{repo}/tags?per_page=1"
                tags = json.loads(fetch(tags_url))
                if tags and isinstance(tags, list) and tags[0].get("name"):
                    remote_tag = tags[0]["name"].strip()
            except Exception:
                pass
        except Exception as err:
            cache[key] = {"last_checked": last_checked, "last_error_at": now, "last_error": str(err)}
            cache_dirty = True
            results.append({"skill": entry.name, "status": "offline", "message": str(err), "local_sha": local_sha[:7]})
            continue

        if remote_sha == local_sha:
            cache[key] = {"last_checked": now, "remote_sha": remote_sha, "remote_tag": remote_tag}
            cache_dirty = True
            results.append({"skill": entry.name, "status": "up_to_date", "local_sha": local_sha[:7], "tag": remote_tag})
            continue

        if do_update:
            try:
                raw_url = f"https://raw.githubusercontent.com/{repo}/{remote_sha}/{rel_path}"
                new_content = fetch(raw_url).replace("\r\n", "\n")
                ok, reason = _validate_upstream_skill_md(new_content, entry.name)
                if not ok:
                    raise ValueError(f"validation failed: {reason}")
                skill_file = entry / "SKILL.md"
                tmp_skill = entry / "SKILL.md.tmp"
                tmp_skill.write_text(new_content, encoding="utf-8", newline="\n")
                tmp_skill.replace(skill_file)

                meta["commit_sha"] = remote_sha
                meta["tag"] = remote_tag
                if remote_date:
                    meta["updated_at"] = remote_date
                tmp_up = entry / "upstream.json.tmp"
                tmp_up.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
                tmp_up.replace(up_file)

                cache[key] = {"last_checked": now, "remote_sha": remote_sha, "remote_tag": remote_tag}
                cache_dirty = True
                results.append({
                    "skill": entry.name,
                    "status": "updated",
                    "old_sha": local_sha[:7],
                    "new_sha": remote_sha[:7],
                    "tag": remote_tag,
                })
            except Exception as err:
                cache[key] = {"last_checked": last_checked, "last_error_at": now, "last_error": str(err)}
                cache_dirty = True
                results.append({"skill": entry.name, "status": "error", "message": f"update failed: {err}"})
        else:
            cache[key] = {"last_checked": now, "remote_sha": remote_sha, "remote_tag": remote_tag, "available": True}
            cache_dirty = True
            results.append({
                "skill": entry.name,
                "status": "update_available",
                "old_sha": local_sha[:7],
                "new_sha": remote_sha[:7],
                "tag": remote_tag,
            })

    if cache_dirty:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_c = cache_path.with_suffix(".tmp")
            tmp_c.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            tmp_c.replace(cache_path)
        except Exception:
            pass

    if as_json:
        print(json.dumps({"dir": str(project_dir), "results": results}, ensure_ascii=False, indent=2))
        return 0

    for r in results:
        st = r["status"]
        if st == "updated":
            print(f"[UPDATED] {r['skill']}: {r['old_sha']} -> {r['new_sha']} ({r['tag']})")
        elif st == "update_available":
            print(f"[UPDATE] {r['skill']}: {r['old_sha']} -> {r['new_sha']} ({r['tag']}). Run: python scripts/living_wiki_cli.py check-upstream --skill {r['skill']} --update")
        elif not quiet:
            if st in ("up_to_date", "cached"):
                print(f"[OK] {r['skill']}: {r.get('local_sha', '')} ({r.get('tag', '')}) [{st}]")
            elif st in ("offline", "backoff"):
                print(f"[SKIP] {r['skill']}: {st} ({r.get('message', '')})")
            else:
                print(f"[WARN] {r['skill']}: {r.get('message', st)}")
    return 0


def cmd_lock(args):
    lock_file = ROOT / "MEMORY.md.lock"
    action = args.action

    if action == "status":
        if not lock_file.exists():
            print("Lock status: FREE")
            return 0
        try:
            data = json.loads(lock_file.read_text(encoding="utf-8"))
            exp = data.get("expires_at", 0)
            remaining = max(0, exp - time.time())
            print(f"Lock status: HELD by {data.get('agent')} (PID {data.get('pid')}), expires in {remaining:.1f}s")
            return 0
        except Exception as e:
            print(f"Lock status: CORRUPT ({e})")
            return 1

    if action == "acquire":
        agent_name = args.agent or "agent"
        ttl = args.ttl or 15.0
        token = str(uuid.uuid4())
        start_time = time.time()
        timeout = args.timeout or 3.0

        while time.time() - start_time < timeout:
            now = time.time()
            payload = {
                "version": 1,
                "agent": agent_name,
                "pid": os.getpid(),
                "token": token,
                "acquired_at": now,
                "expires_at": now + ttl,
            }
            try:
                fd = os.open(str(lock_file), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                print(f"OK: lock acquired (token {token})")
                return 0
            except FileExistsError:
                try:
                    existing = json.loads(lock_file.read_text(encoding="utf-8"))
                    if time.time() > existing.get("expires_at", 0):
                        os.unlink(str(lock_file))
                        continue
                except Exception:
                    pass
                time.sleep(0.2)

        print("::error::Could not acquire lock before timeout", file=sys.stderr)
        return 1

    if action == "release":
        if not lock_file.exists():
            print("OK: lock already free")
            return 0
        try:
            os.unlink(str(lock_file))
            print("OK: lock released")
            return 0
        except Exception as e:
            print(f"::error::Failed to release lock: {e}", file=sys.stderr)
            return 1

    return 0


def cmd_journal(args):
    journal_file = ROOT / "memory" / "journal.log"
    memory_file = ROOT / "MEMORY.md"
    action = args.action

    if action == "status":
        if not journal_file.exists():
            print("Journal: empty (0 entries)")
            return 0
        lines = [l for l in journal_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        print(f"Journal: {len(lines)} pending entries")
        return 0

    if action == "append":
        if not args.fact:
            print("::error::No fact text provided", file=sys.stderr)
            return 1
        journal_file.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        agent = args.agent or "unknown"
        section = args.section or "Решения"
        entry = f"[{ts}] [agent:{agent}] [section:{section}] {args.fact}\n"
        with open(journal_file, "a", encoding="utf-8") as f:
            f.write(entry)
        print(f"OK: appended to journal: {args.fact}")
        return 0

    if action == "consolidate":
        if not journal_file.exists():
            print("Journal is empty, nothing to consolidate.")
            return 0
        raw_lines = journal_file.read_text(encoding="utf-8").splitlines()
        entries = [l.strip() for l in raw_lines if l.strip()]
        if not entries:
            print("No entries to consolidate.")
            return 0

        grouped = {}
        pattern = re.compile(r"^\[.*?\]\s*\[agent:.*?\]\s*\[section:(.*?)\]\s*(.*)$")
        for e in entries:
            m = pattern.match(e)
            if m:
                sec, text = m.group(1).strip(), m.group(2).strip()
            else:
                sec, text = "Решения", e
            grouped.setdefault(sec, []).append(text)

        mem_text = memory_file.read_text(encoding="utf-8") if memory_file.exists() else ""
        for sec, facts in grouped.items():
            header = f"## {sec}"
            if header in mem_text:
                new_block = "\n".join(f"- {fact}" for fact in facts) + "\n"
                mem_text = mem_text.replace(header, f"{header}\n{new_block}", 1)
            else:
                mem_text += f"\n\n{header}\n" + "\n".join(f"- {fact}" for fact in facts) + "\n"

        tmp_mem = memory_file.with_suffix(".tmp")
        tmp_mem.write_text(mem_text, encoding="utf-8")
        tmp_mem.replace(memory_file)

        journal_file.unlink()
        print(f"OK: consolidated {len(entries)} entries into {memory_file.name}")
        return 0

    return 0


def reconstruct_living_wiki_markdown(graph: "MemoryGraph") -> tuple:
    """
    Reconstructs canonical Living Wiki 5-section MEMORY.md and any topic files from MemoryGraph.
    Returns (memory_md_content, {relative_path: file_content}).
    """
    canonical_sections = [
        "О пользователе",
        "Проект и стек",
        "Решения",
        "Грабли",
        "Открытые вопросы",
    ]

    scope_map = {
        "user_profile": "О пользователе",
        "project_stack": "Проект и стек",
        "architecture_decisions": "Решения",
        "architecture": "Решения",
        "gotchas_and_pitfalls": "Грабли",
        "rules_and_invariants": "Грабли",
        "open_questions": "Открытые вопросы",
    }

    type_map = {
        EntityType.ACTOR: "О пользователе",
        EntityType.ARTIFACT: "Проект и стек",
        EntityType.DECISION: "Решения",
        EntityType.CONSTRAINT: "Грабли",
        EntityType.ERROR: "Грабли",
        EntityType.CONCEPT: "Открытые вопросы",
        EntityType.CONFIGURATION: "Проект и стек",
        EntityType.METRIC: "Проект и стек",
    }

    doc_entities = {}
    for ent in graph.entities.values():
        if ent.type == EntityType.ARTIFACT and ent.attributes.get("source") == "markdown":
            doc_entities[ent.id] = ent
        elif ent.name == "MEMORY.md" or ent.attributes.get("path", "").endswith("MEMORY.md"):
            doc_entities[ent.id] = ent

    memory_doc_id = None
    for did, dent in doc_entities.items():
        if dent.name == "MEMORY.md" or dent.attributes.get("path", "").endswith("MEMORY.md"):
            memory_doc_id = did
            break

    if memory_doc_id is None and doc_entities:
        memory_doc_id = next(iter(doc_entities.keys()))

    doc_edges = {}
    for h in graph.hyperedges:
        if h.predicate in ("records_fact", "points_to_topic", "enforces_rule", "configures"):
            doc_edges.setdefault(h.subject_id, []).append(h)

    def format_bullet(ent: "Entity", scope: str = "") -> str:
        if ent.attributes.get("cold_pointer"):
            ptr = ent.attributes["cold_pointer"]
            return f"- {ent.name} — {ptr}"
        if ent.attributes.get("rule_text"):
            return f"- !RULE: {ent.attributes['rule_text']}"
        if ent.attributes.get("fact_text"):
            return f"- {ent.attributes['fact_text']}"
        if ent.attributes.get("raw"):
            return f"- {ent.attributes['raw']}"
        custom_attrs = {
            k: v for k, v in ent.attributes.items()
            if k not in ("line", "scope", "path", "source", "section", "cold_pointer", "fact_text", "rule_text", "raw")
        }
        if custom_attrs:
            k, v = next(iter(custom_attrs.items()))
            return f"- {k}: {v}"
        return f"- {ent.name}"

    def get_canonical_section(ent: "Entity", scope: str = "") -> str:
        if scope in scope_map:
            return scope_map[scope]
        ent_scope = ent.attributes.get("scope", "")
        if ent_scope in scope_map:
            return scope_map[ent_scope]
        if ent.type in type_map:
            return type_map[ent.type]
        return "Решения"

    memory_facts = {sec: [] for sec in canonical_sections}
    handled_entities = set()

    if memory_doc_id is not None and memory_doc_id in doc_edges:
        for h in doc_edges[memory_doc_id]:
            ent = graph.entities.get(h.object_id)
            if not ent or ent.id in handled_entities:
                continue
            handled_entities.add(ent.id)
            sec = get_canonical_section(ent, h.scope)
            bullet = format_bullet(ent, h.scope)
            if bullet not in memory_facts[sec]:
                memory_facts[sec].append(bullet)
    elif not doc_entities:
        for ent in graph.entities.values():
            if ent.type == EntityType.ARTIFACT and ("::" in ent.name or ent.name.endswith(".md")):
                continue
            if ent.attributes.get("section") and "::" in ent.name:
                continue
            sec = get_canonical_section(ent)
            bullet = format_bullet(ent)
            if bullet not in memory_facts[sec]:
                memory_facts[sec].append(bullet)

    mem_lines = ["# Память\n"]
    for sec in canonical_sections:
        mem_lines.append(f"## {sec}")
        for b in memory_facts[sec]:
            mem_lines.append(b)
        mem_lines.append("")

    memory_md_content = "\n".join(mem_lines).rstrip() + "\n"

    topic_files = {}
    for did, dent in doc_entities.items():
        if did == memory_doc_id:
            continue
        rel_path = dent.attributes.get("path") or f"memory/{dent.name}"
        if not rel_path.startswith("memory/"):
            rel_path = f"memory/{os.path.basename(rel_path)}"

        topic_title = dent.name
        if topic_title.endswith(".md"):
            topic_title = topic_title[:-3]

        topic_lines = [f"# {topic_title}\n"]
        if did in doc_edges:
            for h in doc_edges[did]:
                ent = graph.entities.get(h.object_id)
                if not ent:
                    continue
                topic_lines.append(format_bullet(ent, h.scope))
        topic_files[rel_path] = "\n".join(topic_lines).rstrip() + "\n"

    return memory_md_content, topic_files


def cmd_pack(args):
    if not _ALMF_AVAILABLE:
        print(f"::error::ALMF engine unavailable: {_ALMF_IMPORT_ERROR}", file=sys.stderr)
        return 1

    input_arg = getattr(args, "input", None)
    if not input_arg:
        if (Path.cwd() / "MEMORY.md").exists():
            input_path = Path.cwd() / "MEMORY.md"
        elif (ROOT / "MEMORY.md").exists():
            input_path = ROOT / "MEMORY.md"
        else:
            print("::error::No input provided and MEMORY.md not found in working directory", file=sys.stderr)
            return 1
    else:
        input_path = Path(input_arg)
        if not input_path.is_absolute():
            input_path = Path.cwd() / input_path

    if not input_path.exists():
        print(f"::error::Input path does not exist: {input_path}", file=sys.stderr)
        return 1

    output_path = Path(args.output) if getattr(args, "output", None) else Path.cwd() / "memory.almf"
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path

    mode = getattr(args, "mode", "auto") or "auto"
    raw_bytes = 0

    if input_path.is_dir():
        for root, _, files in os.walk(str(input_path)):
            for f in files:
                raw_bytes += os.path.getsize(os.path.join(root, f))
        graph = parse_directory(str(input_path), modality=mode)
    else:
        raw_bytes = os.path.getsize(str(input_path))
        graph = MemoryGraph()
        epoch = 0
        parse_file(str(input_path), modality=mode, graph=graph, epoch=epoch)

        memory_dir = input_path.parent / "memory"
        if memory_dir.is_dir():
            for root, _, files in os.walk(str(memory_dir)):
                for f in sorted(files):
                    if f.endswith(".md"):
                        fpath = os.path.join(root, f)
                        raw_bytes += os.path.getsize(fpath)
                        epoch += 1
                        parse_file(fpath, modality=mode, graph=graph, epoch=epoch)

    indexer = SimHashIndex()
    indexer.index_graph(graph)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    out_size = save_to_file(graph, str(output_path))

    ratio = (raw_bytes / max(1, out_size)) if raw_bytes > 0 else 1.0
    print(f"Packed {input_path} -> {output_path}")
    print(f"  Raw Input:      {raw_bytes:,} bytes")
    print(f"  ALMF Container: {out_size:,} bytes")
    print(f"  Compression:    {ratio:.1f}:1")
    print(f"  Entities:       {len(graph.entities):,}")
    print(f"  Hyperedges:     {len(graph.hyperedges):,}")
    print(f"  Episodic Nodes: {len(graph.episodic_nodes):,}")
    return 0


def cmd_unpack(args):
    if not _ALMF_AVAILABLE:
        print(f"::error::ALMF engine unavailable: {_ALMF_IMPORT_ERROR}", file=sys.stderr)
        return 1

    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = Path.cwd() / input_path

    if not input_path.is_file():
        print(f"::error::Container file does not exist: {input_path}", file=sys.stderr)
        return 1

    output_dir = Path(args.output_dir) if getattr(args, "output_dir", None) else Path.cwd()
    if not output_dir.is_absolute():
        output_dir = Path.cwd() / output_dir

    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        graph = load_from_file(str(input_path))
    except Exception as err:
        print(f"::error::Failed to unpack ALMF container: {err}", file=sys.stderr)
        return 1

    memory_md_content, topic_files = reconstruct_living_wiki_markdown(graph)
    memory_path = output_dir / "MEMORY.md"
    memory_path.write_text(memory_md_content, encoding="utf-8")

    for rel_path, content in topic_files.items():
        topic_path = output_dir / rel_path
        topic_path.parent.mkdir(parents=True, exist_ok=True)
        topic_path.write_text(content, encoding="utf-8")

    entities_path = output_dir / "entities.json"
    with open(entities_path, "w", encoding="utf-8") as f:
        json.dump([e.to_dict() for e in graph.entities.values()], f, indent=2, ensure_ascii=False)

    edges_path = output_dir / "hyperedges.json"
    with open(edges_path, "w", encoding="utf-8") as f:
        json.dump([h.to_dict() for h in graph.hyperedges], f, indent=2, ensure_ascii=False)

    episodes_path = output_dir / "episodic_nodes.json"
    with open(episodes_path, "w", encoding="utf-8") as f:
        json.dump([n.to_dict() for n in graph.episodic_nodes], f, indent=2, ensure_ascii=False)

    if graph.vault and len(graph.vault) > 0:
        vault_dir = output_dir / "vault"
        vault_dir.mkdir(parents=True, exist_ok=True)
        for ptr in graph.vault.list_pointers():
            try:
                raw_data = graph.vault.get(ptr)
                b_name = ptr.metadata.get("name") or f"blob_{ptr.hash}.bin"
                with open(vault_dir / b_name, "wb") as bf:
                    bf.write(raw_data)
            except Exception:
                pass

    print(f"Unpacked {input_path} -> {output_dir}")
    print(f"  Entities: {len(graph.entities):,} -> entities.json")
    print(f"  Hyperedges: {len(graph.hyperedges):,} -> hyperedges.json")
    print(f"  Episodic Nodes: {len(graph.episodic_nodes):,} -> episodic_nodes.json")
    print(f"  Reconstructed: MEMORY.md (5 canonical sections)")
    if topic_files:
        print(f"  Reconstructed Topics: {len(topic_files)} files in memory/")
    return 0


def cmd_query(args):
    if not _ALMF_AVAILABLE:
        print(f"::error::ALMF engine unavailable: {_ALMF_IMPORT_ERROR}", file=sys.stderr)
        return 1

    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = Path.cwd() / input_path

    if not input_path.is_file():
        print(f"::error::Container file does not exist: {input_path}", file=sys.stderr)
        return 1

    budget = args.budget if getattr(args, "budget", None) is not None else 500
    tokenizer = getattr(args, "tokenizer", "o200k_base") or "o200k_base"

    try:
        graph = load_from_file(str(input_path))
    except Exception as err:
        print(f"::error::Failed to load ALMF container: {err}", file=sys.stderr)
        return 1

    rendered = render_context(
        graph=graph,
        query=args.query,
        token_budget=budget,
        tokenizer_name=tokenizer,
    )

    if not rendered:
        print("[No matching context found within budget]")
    else:
        print(rendered)
    return 0


def cmd_stats(args):
    if not _ALMF_AVAILABLE:
        print(f"::error::ALMF engine unavailable: {_ALMF_IMPORT_ERROR}", file=sys.stderr)
        return 1

    input_path = Path(args.input)
    if not input_path.is_absolute():
        input_path = Path.cwd() / input_path

    if not input_path.is_file():
        print(f"::error::Container file does not exist: {input_path}", file=sys.stderr)
        return 1

    ns = argparse.Namespace(input_path=str(input_path))
    try:
        return almf_stats_cmd(ns)
    except Exception as err:
        print(f"::error::Failed to read ALMF container stats: {err}", file=sys.stderr)
        return 1


def cmd_migrate(args):
    if not _ALMF_AVAILABLE:
        print(f"::error::ALMF engine unavailable: {_ALMF_IMPORT_ERROR}", file=sys.stderr)
        return 1

    force = getattr(args, "force", False)

    if getattr(args, "to_almf", False):
        in_path = Path(args.input) if getattr(args, "input", None) else (Path.cwd() / "MEMORY.md")
        if not in_path.is_absolute():
            in_path = Path.cwd() / in_path

        if not in_path.exists() and not getattr(args, "input", None):
            in_path = ROOT / "MEMORY.md"

        if not in_path.exists():
            print(f"::error::Input Markdown not found: {in_path}", file=sys.stderr)
            return 1

        out_path = Path(args.output) if getattr(args, "output", None) else (Path.cwd() / "memory.almf")
        if not out_path.is_absolute():
            out_path = Path.cwd() / out_path

        if out_path.exists() and not force:
            print(f"::error::Target file already exists: {out_path}. Use --force to overwrite.", file=sys.stderr)
            return 1

        pack_args = argparse.Namespace(
            input=str(in_path),
            output=str(out_path),
            mode="auto",
        )
        res = cmd_pack(pack_args)
        if res == 0:
            print(f"OK: successfully migrated Markdown -> ALMF ({out_path}) [non-destructive]")
        return res

    elif getattr(args, "to_md", False):
        in_path = Path(args.input) if getattr(args, "input", None) else (Path.cwd() / "memory.almf")
        if not in_path.is_absolute():
            in_path = Path.cwd() / in_path

        if not in_path.is_file():
            print(f"::error::Input ALMF container not found: {in_path}", file=sys.stderr)
            return 1

        out_dir = Path(args.output) if getattr(args, "output", None) else Path.cwd()
        if not out_dir.is_absolute():
            out_dir = Path.cwd() / out_dir

        target_mem = out_dir / "MEMORY.md"
        if target_mem.exists() and not force:
            print(f"::error::Target file already exists: {target_mem}. Use --force to overwrite.", file=sys.stderr)
            return 1

        try:
            graph = load_from_file(str(in_path))
        except Exception as err:
            print(f"::error::Failed to load ALMF container: {err}", file=sys.stderr)
            return 1
        memory_md_content, topic_files = reconstruct_living_wiki_markdown(graph)

        out_dir.mkdir(parents=True, exist_ok=True)
        target_mem.write_text(memory_md_content, encoding="utf-8")

        for rel_path, content in topic_files.items():
            topic_path = out_dir / rel_path
            if topic_path.exists() and not force:
                print(f"::error::Target topic file already exists: {topic_path}. Use --force to overwrite.", file=sys.stderr)
                return 1
            topic_path.parent.mkdir(parents=True, exist_ok=True)
            topic_path.write_text(content, encoding="utf-8")

        print(f"OK: successfully migrated ALMF -> Markdown ({target_mem}) [non-destructive]")
        if topic_files:
            print(f"  Reconstructed {len(topic_files)} topic file(s) in {out_dir / 'memory'}")
        return 0

    return 1


def main():
    parser = argparse.ArgumentParser(description="Living Wiki Management CLI")
    subparsers = parser.add_subparsers(dest="command")

    # hash
    p_hash = subparsers.add_parser("hash", help="Calculate or verify rules_hash")
    p_hash.add_argument("--check", action="store_true", help="Verify hash matches AGENTS.md frontmatter")
    p_hash.add_argument("--update", action="store_true", help="Update rules_hash in AGENTS.md")

    # sync-pointers
    subparsers.add_parser("sync-pointers", help="Sync templates/rule-pointer.md to all tool targets")

    # check-pointers
    subparsers.add_parser("check-pointers", help="Check that all tool rule-pointers match template")

    # check-version
    subparsers.add_parser("check-version", help="Verify version synchronization")

    # check-json
    subparsers.add_parser("check-json", help="Validate plugin and marketplace JSON manifests")

    # check-size
    p_size = subparsers.add_parser("check-size", help="Check MEMORY.md character and byte capacity")
    p_size.add_argument("file", nargs="?", default="MEMORY.md", help="File to check (default: MEMORY.md)")
    p_size.add_argument("--profile", choices=["compact", "standard", "expanded"], default="compact", help="Memory profile")

    # doctor
    p_doc = subparsers.add_parser("doctor", help="Audit MEMORY.md, memory/, AGENTS.md, and skills/ in a project directory")
    p_doc.add_argument("--dir", help="Target project directory (default: current directory)")
    p_doc.add_argument("--profile", choices=["compact", "standard", "expanded"], default="compact", help="Memory profile")
    p_doc.add_argument("--strict", action="store_true", help="Exit 1 on warnings as well as errors")
    p_doc.add_argument("--json", action="store_true", help="Emit JSON report")

    # skill-index
    p_ski = subparsers.add_parser("skill-index", help="List compact index of active skills")
    p_ski.add_argument("--dir", help="Target project directory (default: current directory)")
    p_ski.add_argument("--all", action="store_true", help="Include superseded and archived skills")
    p_ski.add_argument("--json", action="store_true", help="Emit JSON index")

    # search
    p_src = subparsers.add_parser("search", help="Search Markdown memory and skills directly without ALMF")
    p_src.add_argument("query", help="Search query string")
    p_src.add_argument("--dir", help="Target project directory (default: current directory)")
    p_src.add_argument("--type", choices=["all", "memory", "rules", "topic", "pitfall", "decision", "skill"], default="all", help="Filter by layer/section type")
    p_src.add_argument("--compact", action="store_true", help="Print compact index rows only (path:line + score + section)")
    p_src.add_argument("--limit", type=int, default=10, help="Max results (default: 10)")
    p_src.add_argument("--all", action="store_true", help="Include superseded and archived skills")
    p_src.add_argument("--json", action="store_true", help="Emit JSON results")

    # slice
    p_slc = subparsers.add_parser("slice", help="Read surrounding lines around a search hit")
    p_slc.add_argument("file", help="Relative path inside project directory")
    p_slc.add_argument("line", type=int, help="Target line number (1-based)")
    p_slc.add_argument("--context", type=int, default=5, help="Context lines before and after (default: 5)")
    p_slc.add_argument("--dir", help="Target project directory (default: current directory)")
    p_slc.add_argument("--json", action="store_true", help="Emit JSON slice")

    # constants
    p_con = subparsers.add_parser("constants", help="List active [default] key = value constants and detect conflicts")
    p_con.add_argument("--dir", help="Target project directory (default: current directory)")
    p_con.add_argument("--scope", help="Filter by scope (e.g. global, cs2, dota2)")
    p_con.add_argument("--conflicts-only", action="store_true", help="Show only conflicting entries")
    p_con.add_argument("--export-json", help="Export resolved constants to a JSON config file")
    p_con.add_argument("--force", action="store_true", help="Allow export even when conflicts exist")
    p_con.add_argument("--json", action="store_true", help="Emit JSON output")

    # check-upstream
    p_up = subparsers.add_parser("check-upstream", help="Weekly offline-safe upstream check/update for vendored skills (e.g. caveman)")
    p_up.add_argument("--dir", help="Target project directory (default: cwd with skills/ or repo root)")
    p_up.add_argument("--skill", help="Check only one vendored skill directory name")
    p_up.add_argument("--interval-days", type=float, help="Override check interval in days (default: upstream.json or 7)")
    p_up.add_argument("--update", action="store_true", help="Download and atomically apply newer verified SKILL.md")
    p_up.add_argument("--quiet", action="store_true", help="Stay silent unless an update is available or applied")
    p_up.add_argument("--force", action="store_true", help="Ignore weekly cooldown and check immediately")
    p_up.add_argument("--json", action="store_true", help="Emit JSON results")

    # lock
    p_lock = subparsers.add_parser("lock", help="Manage advisory lockfile MEMORY.md.lock")
    p_lock.add_argument("action", choices=["acquire", "release", "status"])
    p_lock.add_argument("--agent", default="agent", help="Agent identifier")
    p_lock.add_argument("--ttl", type=float, default=15.0, help="Lock TTL in seconds")
    p_lock.add_argument("--timeout", type=float, default=3.0, help="Lock acquisition timeout in seconds")

    # journal
    p_jour = subparsers.add_parser("journal", help="Manage append-only staging journal")
    p_jour.add_argument("action", choices=["append", "consolidate", "status"])
    p_jour.add_argument("fact", nargs="?", help="Fact text to append")
    p_jour.add_argument("--agent", default="agent", help="Agent identifier")
    p_jour.add_argument("--section", default="Решения", help="Target section in MEMORY.md")

    # pack
    p_pack = subparsers.add_parser("pack", help="Ingest Markdown or directory into .almf binary container")
    p_pack.add_argument("input", nargs="?", help="Input file or directory (default: MEMORY.md)")
    p_pack.add_argument("-o", "--output", default="memory.almf", help="Output .almf file (default: memory.almf)")
    p_pack.add_argument("--mode", choices=["auto", "trace", "arch", "code"], default="auto", help="Compression mode")

    # unpack
    p_unpack = subparsers.add_parser("unpack", help="Decompress .almf container and reconstruct canonical 5-section Markdown")
    p_unpack.add_argument("input", help="Input .almf file")
    p_unpack.add_argument("-o", "--output-dir", default=".", help="Output directory (default: .)")
    p_unpack.add_argument("--reconstruct-sections", action="store_true", default=True, help="Reconstruct canonical 5 sections")

    # query
    p_query = subparsers.add_parser("query", help="Query facts from .almf container within token budget")
    p_query.add_argument("input", help="Input .almf file")
    p_query.add_argument("query", help="Natural language query string")
    p_query.add_argument("--budget", type=int, default=500, help="Token budget (default: 500)")
    p_query.add_argument("--tokenizer", default="o200k_base", help="Tokenizer model name (default: o200k_base)")

    # stats
    p_stats = subparsers.add_parser("stats", help="Display .almf container layout, block stats, and entity counts")
    p_stats.add_argument("input", help="Input .almf file")

    # migrate
    p_mig = subparsers.add_parser("migrate", help="Non-destructive migration between Markdown and ALMF")
    g_mig = p_mig.add_mutually_exclusive_group(required=True)
    g_mig.add_argument("--to-almf", action="store_true", help="Migrate Markdown memory to ALMF binary container")
    g_mig.add_argument("--to-md", action="store_true", help="Migrate ALMF binary container to canonical Markdown memory")
    p_mig.add_argument("--input", "-i", help="Input path (default: MEMORY.md for --to-almf, memory.almf for --to-md)")
    p_mig.add_argument("--output", "-o", help="Output path (default: memory.almf for --to-almf, . for --to-md)")
    p_mig.add_argument("--force", "-f", action="store_true", help="Overwrite existing target file(s)")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return 1

    cmds = {
        "hash": cmd_hash,
        "sync-pointers": cmd_sync_pointers,
        "check-pointers": cmd_check_pointers,
        "check-version": cmd_check_version,
        "check-json": cmd_check_json,
        "check-size": cmd_check_size,
        "doctor": cmd_doctor,
        "skill-index": cmd_skill_index,
        "search": cmd_search,
        "slice": cmd_slice,
        "constants": cmd_constants,
        "check-upstream": cmd_check_upstream,
        "lock": cmd_lock,
        "journal": cmd_journal,
        "pack": cmd_pack,
        "unpack": cmd_unpack,
        "query": cmd_query,
        "stats": cmd_stats,
        "migrate": cmd_migrate,
    }
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    return cmds[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
