#!/usr/bin/env python3
"""
Turnkey installer for Living Wiki v2 (stdlib only, Windows/macOS/Linux, Cyrillic-safe).

Installs the lean core, CLI, templates, vendored skills (caveman + living-wiki),
IDE rule pointers, and initializes a clean MEMORY.md from templates/MEMORY.md
(NEVER from the repo root's development MEMORY.md, and NEVER overwrites an
existing MEMORY.md or existing AGENTS.md without --force-rules).

Usage:
    python scripts/install.py [TARGET_DIR] [--ide auto|all|antigravity|cursor|windsurf|cline|copilot|kiro|junie|qoder|none]
                              [--force-rules] [--skip-doctor]
"""

import sys
import shutil
import argparse
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

IDE_POINTER_MAP = {
    "antigravity": (".agents/rules/living-wiki.md", [".agents"]),
    "cline": (".clinerules", [".clinerules", ".cline"]),
    "cursor": (".cursor/rules/living-wiki.md", [".cursor"]),
    "copilot": (".github/copilot-instructions.md", [".github"]),
    "junie": (".junie/guidelines.md", [".junie"]),
    "kiro": (".kiro/steering/living-wiki.md", [".kiro"]),
    "qoder": (".qoder/rules/living-wiki.md", [".qoder"]),
    "windsurf": (".windsurf/rules/living-wiki.md", [".windsurf"]),
}

TEMPLATE_FILES = [
    "MEMORY.md",
    "skill.md",
    "study-report.md",
    "rule-pointer.md",
]


def _copy_text_lf(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    dst.write_text(text, encoding="utf-8", newline="\n")


def _detect_ide_targets(target_dir: Path, ide_arg: str):
    mode = (ide_arg or "auto").lower()
    if mode == "none":
        return []
    if mode == "all":
        return [rel for rel, _ in IDE_POINTER_MAP.values()]
    if mode in IDE_POINTER_MAP:
        return [IDE_POINTER_MAP[mode][0]]
    # auto: match any IDE config markers already in the project; default to antigravity/agents pointer
    detected = []
    for name, (rel, markers) in IDE_POINTER_MAP.items():
        if any((target_dir / m).exists() for m in markers):
            detected.append(rel)
    if not detected:
        detected.append(IDE_POINTER_MAP["antigravity"][0])
    return detected


def install_into(target_dir: Path, ide: str = "auto", force_rules: bool = False, skip_doctor: bool = False):
    target_dir = target_dir.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    actions = []
    warnings = []

    # 1. AGENTS.md (preserve existing unless --force-rules)
    src_agents = ROOT / "AGENTS.md"
    dst_agents = target_dir / "AGENTS.md"
    if dst_agents.is_file() and not force_rules:
        if dst_agents.read_bytes().replace(b"\r", b"") != src_agents.read_bytes().replace(b"\r", b""):
            warnings.append("AGENTS.md already exists and differs — kept existing (move domain rules to PROJECT_RULES.md or pass --force-rules).")
        actions.append(("kept", "AGENTS.md"))
    else:
        _copy_text_lf(src_agents, dst_agents)
        actions.append(("installed", "AGENTS.md"))

    # 2. MEMORY.md from templates/MEMORY.md (NEVER overwrite existing)
    src_mem_tpl = ROOT / "templates" / "MEMORY.md"
    dst_mem = target_dir / "MEMORY.md"
    if dst_mem.is_file():
        actions.append(("kept", "MEMORY.md"))
    else:
        _copy_text_lf(src_mem_tpl, dst_mem)
        actions.append(("created", "MEMORY.md (from templates/MEMORY.md)"))

    # 3. CLI script (always safe to install/update)
    src_cli = ROOT / "scripts" / "living_wiki_cli.py"
    dst_cli = target_dir / "scripts" / "living_wiki_cli.py"
    _copy_text_lf(src_cli, dst_cli)
    actions.append(("installed", "scripts/living_wiki_cli.py"))

    # 4. Templates
    for name in TEMPLATE_FILES:
        src_tpl = ROOT / "templates" / name
        if src_tpl.is_file():
            dst_tpl = target_dir / "templates" / name
            _copy_text_lf(src_tpl, dst_tpl)
            actions.append(("installed", f"templates/{name}"))

    # 5. Built-in skills: living-wiki + caveman (preserve existing user edits unless --force-rules)
    for sk_name in ("living-wiki", "caveman"):
        src_sk_dir = ROOT / "skills" / sk_name
        if not src_sk_dir.is_dir():
            continue
        dst_sk_dir = target_dir / "skills" / sk_name
        if (dst_sk_dir / "SKILL.md").is_file() and not force_rules:
            actions.append(("kept", f"skills/{sk_name}/"))
            continue
        dst_sk_dir.mkdir(parents=True, exist_ok=True)
        for item in sorted(src_sk_dir.iterdir()):
            if item.is_file():
                _copy_text_lf(item, dst_sk_dir / item.name)
        actions.append(("installed", f"skills/{sk_name}/"))

    # 6. IDE rule pointers
    src_ptr = ROOT / "templates" / "rule-pointer.md"
    pointer_targets = _detect_ide_targets(target_dir, ide)
    for rel in pointer_targets:
        dst_ptr = target_dir / rel
        if rel == ".clinerules" and dst_ptr.is_dir():
            shutil.rmtree(dst_ptr)
        _copy_text_lf(src_ptr, dst_ptr)
        actions.append(("installed", rel))

    # Print concise report
    print(f"Living Wiki v2 installed into: {target_dir}")
    for status, item in actions:
        print(f"  [{status}] {item}")
    for w in warnings:
        print(f"  [WARN] {w}")
    if ".agents/rules/living-wiki.md" in pointer_targets:
        print("  [NOTE] Antigravity: enable .agents/rules/living-wiki.md in Settings -> Rules (Always On).")

    # 7. Run doctor check (never blocks install exit unless target has structural error? return doctor code)
    doctor_rc = 0
    if not skip_doctor and dst_cli.is_file():
        print("\nRunning doctor check...")
        proc = subprocess.run(
            [sys.executable, str(dst_cli), "doctor", "--dir", str(target_dir)],
            check=False,
        )
        doctor_rc = proc.returncode

    print("\nNext step for AI agent: inspect the project (README, configs, layout) and populate MEMORY.md with real verified facts.")
    return doctor_rc


def main():
    parser = argparse.ArgumentParser(description="Turnkey installer for Living Wiki v2")
    parser.add_argument("target", nargs="?", default=".", help="Target project directory (default: current directory)")
    parser.add_argument(
        "--ide",
        default="auto",
        choices=["auto", "all", "none", *IDE_POINTER_MAP.keys()],
        help="Which IDE rule pointer(s) to install (default: auto)",
    )
    parser.add_argument("--force-rules", action="store_true", help="Overwrite existing AGENTS.md and built-in skills")
    parser.add_argument("--skip-doctor", action="store_true", help="Skip running doctor after install")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    return install_into(Path(args.target), ide=args.ide, force_rules=args.force_rules, skip_doctor=args.skip_doctor)


if __name__ == "__main__":
    sys.exit(main())
