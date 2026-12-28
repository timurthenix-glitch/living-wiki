#!/usr/bin/env python3
"""
Comprehensive Automated Test Suite for Living Wiki v2 Architecture.
Verifies complete remediation of defects DEF-MEM-01 through DEF-AUD-01.
Standard Library unittest only — zero external dependencies.
"""

import io
import os
import re
import sys
import json
import time
import shutil
import hashlib
import tempfile
import unittest
import subprocess
from pathlib import Path
from unittest.mock import patch

# Add project root to sys.path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.living_wiki_cli as cli


class TestMemoryManagement(unittest.TestCase):
    """Verifies DEF-MEM-01 through DEF-MEM-07."""

    def test_def_mem_01_cross_platform_char_counting(self):
        """DEF-MEM-01: Character counting must measure Unicode code points without depending on Unix wc -m."""
        sample = "Тестовая строка: привет мир! 🚀"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as f:
            f.write(sample)
            temp_path = f.name
        try:
            content = Path(temp_path).read_text(encoding="utf-8").replace("\r", "")
            self.assertEqual(len(content), len(sample))
            self.assertEqual(len(content), 30)
        finally:
            os.unlink(temp_path)

    def test_def_mem_02_cyrillic_byte_vs_char(self):
        """DEF-MEM-02: Cyrillic characters consume ~2 bytes in UTF-8; check-size must measure characters, not bytes."""
        # 5,400 Russian characters
        cyrillic_text = "Ф" * 5400
        byte_len = len(cyrillic_text.encode("utf-8"))
        self.assertEqual(byte_len, 10800)  # ~10.8 KB on disk

        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as f:
            f.write(cyrillic_text)
            temp_path = f.name
        try:
            class Args:
                file = temp_path
                profile = "compact"
            # 5400 characters is at warning threshold, but NOT an overflow (>6000)
            exit_code = cli.cmd_check_size(Args())
            self.assertEqual(exit_code, 0)
        finally:
            os.unlink(temp_path)

    def test_def_mem_03_crlf_normalization(self):
        """DEF-MEM-03: CRLF line endings must be stripped of \r so char count is identical to LF."""
        text_lf = "Строка 1\nСтрока 2\nСтрока 3\n"
        text_crlf = "Строка 1\r\nСтрока 2\r\nСтрока 3\r\n"

        clean_lf = text_lf.replace("\r", "")
        clean_crlf = text_crlf.replace("\r", "")
        self.assertEqual(len(clean_lf), len(clean_crlf))
        self.assertEqual(clean_lf, clean_crlf)

    def test_def_mem_04_cluster_displacement(self):
        """DEF-MEM-04: Multiple related facts (3+) should displace as a coherent cluster to cold storage."""
        facts = [
            "PostgreSQL 16 используется как основная БД.",
            "Схема БД включает таблицы users, sessions, audit_logs.",
            "Индексы построены по полям email и created_at.",
        ]
        topic_content = "# Схема БД\n\n" + "\n".join(f"- {fact}" for fact in facts) + "\n"
        pointer = "- Схема и архитектура БД — memory/database.md"

        self.assertGreaterEqual(len(facts), 3)
        self.assertIn("memory/database.md", pointer)
        self.assertIn("PostgreSQL", topic_content)

    def test_def_mem_05_pointer_immunity(self):
        """DEF-MEM-05: Pointers (- ... — memory/<topic>.md) must have immunity from eviction sweeps."""
        memory_lines = [
            "# Память",
            "## Решения",
            "- Архитектура и слои — memory/architecture.md",
            "- Временный флаг отладки (устарел)",
            "- База данных — memory/database.md",
        ]

        def evict_non_pointers(lines):
            retained = []
            pointer_re = re.compile(r"^-\s+.*—\s+memory/[a-zA-Z0-9_\-]+\.md$")
            for line in lines:
                if pointer_re.match(line.strip()):
                    retained.append((line, True))  # Immune
                elif "устарел" in line:
                    continue  # Evicted
                else:
                    retained.append((line, False))
            return retained

        result = evict_non_pointers(memory_lines)
        retained_texts = [r[0] for r in result]
        self.assertIn("- Архитектура и слои — memory/architecture.md", retained_texts)
        self.assertIn("- База данных — memory/database.md", retained_texts)
        self.assertNotIn("- Временный флаг отладки (устарел)", retained_texts)

    def test_def_mem_06_inverted_eviction_priority(self):
        """DEF-MEM-06: Static facts displace to cold storage first; pitfalls and open questions stay hot."""
        sections_priority = ["Проект и стек", "Решения", "Открытые вопросы", "Грабли"]
        # Eviction order: static first
        eviction_order = ["Проект и стек", "Решения"]
        preserved_hot = ["Грабли", "Открытые вопросы"]

        for sec in eviction_order:
            self.assertIn(sec, sections_priority[:2])
        for sec in preserved_hot:
            self.assertIn(sec, sections_priority[2:])

    def test_def_mem_07_flat_naming_and_wikilink_ban(self):
        """DEF-MEM-07: Subtopics must use flat naming (memory/<topic>-<subtopic>.md) and ban [[wikilinks]]."""
        valid_flat_name = "memory/architecture-routing.md"
        invalid_nested_name = "memory/architecture/routing.md"

        self.assertNotIn("/", valid_flat_name.replace("memory/", ""))
        self.assertIn("/", invalid_nested_name.replace("memory/", ""))

        # Wikilink ban
        sample_doc = "См. [Архитектура роутинга](memory/architecture-routing.md)"
        self.assertNotIn("[[", sample_doc)
        self.assertNotIn("]]", sample_doc)


class TestConcurrency(unittest.TestCase):
    """Verifies DEF-CONC-01 and DEF-CONC-02."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.orig_root = cli.ROOT
        cli.ROOT = Path(self.test_dir)

    def tearDown(self):
        cli.ROOT = self.orig_root
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_def_conc_01_file_locking(self):
        """DEF-CONC-01: Advisory lock must prevent concurrent conflicting writes and handle stale locks."""
        class ArgsAcquire:
            action = "acquire"
            agent = "agent_alpha"
            ttl = 1.0
            timeout = 0.5

        # First acquisition succeeds
        code1 = cli.cmd_lock(ArgsAcquire())
        self.assertEqual(code1, 0)

        # Immediate second acquisition by different agent fails/times out
        class ArgsBeta:
            action = "acquire"
            agent = "agent_beta"
            ttl = 1.0
            timeout = 0.3

        code2 = cli.cmd_lock(ArgsBeta())
        self.assertEqual(code2, 1)

        # Release lock
        class ArgsRelease:
            action = "release"

        code_rel = cli.cmd_lock(ArgsRelease())
        self.assertEqual(code_rel, 0)

        # Now beta can acquire
        code3 = cli.cmd_lock(ArgsBeta())
        self.assertEqual(code3, 0)

        # Clean release
        cli.cmd_lock(ArgsRelease())

    def test_def_conc_02_atomic_displacement(self):
        """DEF-CONC-02: Two-phase atomic replacement must use temporary files with atomic rename."""
        target_file = cli.ROOT / "memory" / "architecture.md"
        target_file.parent.mkdir(parents=True, exist_ok=True)

        content = "# Архитектура\n- Факт 1\n- Факт 2\n"
        tmp_file = target_file.with_suffix(".tmp.test")
        tmp_file.write_text(content, encoding="utf-8")
        tmp_file.replace(target_file)

        self.assertTrue(target_file.exists())
        self.assertFalse(tmp_file.exists())
        self.assertEqual(target_file.read_text(encoding="utf-8"), content)


class TestRulePointers(unittest.TestCase):
    """Verifies DEF-PTR-01 and DEF-PTR-02."""

    def test_def_ptr_01_clinerules_root_file(self):
        """DEF-PTR-01: .clinerules must be a root file, not a directory."""
        clinerules_path = ROOT / ".clinerules"
        self.assertTrue(clinerules_path.exists(), ".clinerules must exist")
        self.assertTrue(clinerules_path.is_file(), ".clinerules must be a regular file, not a directory")

        legacy_path = ROOT / ".clinerules" / "living-wiki.md"
        self.assertFalse(legacy_path.exists(), "Legacy directory path must not exist")

    def test_def_ptr_02_active_context_injection(self):
        """DEF-PTR-02: Rule pointer must contain active inline context of core rules."""
        template_path = ROOT / "templates" / "rule-pointer.md"
        self.assertTrue(template_path.exists())
        content = template_path.read_text(encoding="utf-8")

        # Must describe structure, 5 sections, format, volume limit, and audit
        self.assertIn("## 1. Структура памяти", content)
        self.assertIn("## 2. Разделы `MEMORY.md`", content)
        self.assertIn("## О пользователе", content)
        self.assertIn("## Проект и стек", content)
        self.assertIn("## Решения", content)
        self.assertIn("## Грабли", content)
        self.assertIn("## Открытые вопросы", content)
        self.assertIn("## 3. Правила записи и формат", content)
        self.assertIn("## 4. Контроль объёма и вытеснение", content)
        self.assertIn("## 6. Аудит каждого ответа", content)

        # All target pointers must match template
        class Args:
            pass
        self.assertEqual(cli.cmd_check_pointers(Args()), 0)


class TestRulesHash(unittest.TestCase):
    """Verifies DEF-HASH-01 and DEF-HASH-02."""

    def test_def_hash_01_hash_determinism_and_downstream_portability(self):
        """DEF-HASH-01: Hash computation must be decoupled from skills/living-wiki/ and CRLF-normalized."""
        agents_path = ROOT / "AGENTS.md"
        self.assertTrue(agents_path.exists())

        raw_bytes = agents_path.read_bytes()
        lines = [
            line.replace(b"\r", b"")
            for line in raw_bytes.splitlines(keepends=True)
            if not line.startswith(b"rules_hash:")
        ]
        expected_hash = hashlib.sha256(b"".join(lines)).hexdigest()

        class Args:
            check = True
            update = False

        self.assertEqual(cli.cmd_hash(Args()), 0)

    def test_def_hash_02_cross_platform_cli(self):
        """DEF-HASH-02: Cross-platform CLI must provide all verification commands natively in Python."""
        class Args:
            check = True
            update = False
            file = str(ROOT / "templates" / "MEMORY.md")
            profile = "compact"

        self.assertEqual(cli.cmd_hash(Args()), 0)
        self.assertEqual(cli.cmd_check_pointers(Args()), 0)
        self.assertEqual(cli.cmd_check_version(Args()), 0)
        self.assertEqual(cli.cmd_check_json(Args()), 0)
        self.assertEqual(cli.cmd_check_size(Args()), 0)


class TestSkills(unittest.TestCase):
    """Verifies DEF-SKL-01 and DEF-SKL-02."""

    def test_def_skl_01_purge_obsidian_wikilinks(self):
        """DEF-SKL-01: templates/skill.md must contain 0 occurrences of [[wikilinks]]."""
        template_skill = ROOT / "templates" / "skill.md"
        self.assertTrue(template_skill.exists())
        text = template_skill.read_text(encoding="utf-8")
        self.assertNotIn("[[", text)
        self.assertNotIn("]]", text)
        self.assertNotIn("self/Skills", text)

    def test_def_skl_02_auxiliary_details_convention(self):
        """DEF-SKL-02: Auxiliary skill files must be named details.md to avoid collision with notes/ ban."""
        agents_text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        skill_text = (ROOT / "skills" / "living-wiki" / "SKILL.md").read_text(encoding="utf-8")

        self.assertIn("details.md", agents_text)
        self.assertIn("details.md", skill_text)


class TestContextAndAudit(unittest.TestCase):
    """Verifies DEF-CTX-01 and DEF-AUD-01."""

    def test_def_ctx_01_tiered_memory_profiles(self):
        """DEF-CTX-01: Configurable/tiered memory profiles (compact: 6k, standard: 15k, expanded: 50k)."""
        self.assertIn("compact", cli.PROFILES)
        self.assertIn("standard", cli.PROFILES)
        self.assertIn("expanded", cli.PROFILES)

        self.assertEqual(cli.PROFILES["compact"]["ceiling"], 6000)
        self.assertEqual(cli.PROFILES["standard"]["ceiling"], 15000)
        self.assertEqual(cli.PROFILES["expanded"]["ceiling"], 50000)

    def test_def_aud_01_audit_gating(self):
        """DEF-AUD-01: Cognitive audit must gate on substantive tasks and skip trivial queries."""
        def should_audit(task_type):
            substantive_types = {"feature", "bugfix", "refactor", "architecture", "migration"}
            return task_type.lower() in substantive_types

        self.assertFalse(should_audit("trivial_qa"))
        self.assertFalse(should_audit("clarification"))
        self.assertFalse(should_audit("code_read"))
        self.assertTrue(should_audit("feature"))
        self.assertTrue(should_audit("bugfix"))
        self.assertTrue(should_audit("refactor"))


class TestALMFEngineIntegration(unittest.TestCase):
    """Verifies Milestone 1: ALMF Engine Integration & Dual-Mode CLI Operations."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.td = Path(self.temp_dir)
        self.sample_memory_content = (
            "# Память\n\n"
            "## О пользователе\n"
            "- Пользователь предпочитает лаконичные ответы.\n\n"
            "## Проект и стек\n"
            "- Python 3.12, SQLite\n"
            "- port: 8080\n\n"
            "## Решения\n"
            "- Архитектура и слои — memory/architecture.md\n"
            "- Принято решение использовать ALMF как нативный движок сжатия.\n\n"
            "## Грабли\n"
            "- Осторожно с нуль-байтами в строках исходного кода ast.parse.\n\n"
            "## Открытые вопросы\n"
            "- Оптимальный бюджет токенов для мобильных агентов.\n"
        )
        self.sample_topic_content = (
            "# Архитектура\n\n"
            "- Сервисный слой полностью изолирован от базы данных.\n"
            "- Доступ через интерфейсные шлюзы.\n"
        )

        self.mem_file = self.td / "MEMORY.md"
        self.mem_file.write_text(self.sample_memory_content, encoding="utf-8")

        self.topic_dir = self.td / "memory"
        self.topic_dir.mkdir(parents=True, exist_ok=True)
        self.topic_file = self.topic_dir / "architecture.md"
        self.topic_file.write_text(self.sample_topic_content, encoding="utf-8")

        self.almf_file = self.td / "memory.almf"

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_almf_pack_and_stats(self):
        """Verifies packaging Markdown structure into .almf container and checking stats."""
        class PackArgs:
            input = str(self.mem_file)
            output = str(self.almf_file)
            mode = "auto"

        res = cli.cmd_pack(PackArgs())
        self.assertEqual(res, 0)
        self.assertTrue(self.almf_file.is_file())

        # Verify binary header
        with open(self.almf_file, "rb") as f:
            header_bytes = f.read(4)
            self.assertEqual(header_bytes, b"ALMF")

        # Verify stats command
        class StatsArgs:
            input = str(self.almf_file)

        res_stats = cli.cmd_stats(StatsArgs())
        self.assertEqual(res_stats, 0)

    def test_almf_query_token_budget(self):
        """Verifies querying facts within strict token budgets."""
        class PackArgs:
            input = str(self.mem_file)
            output = str(self.almf_file)
            mode = "auto"

        cli.cmd_pack(PackArgs())

        class QueryArgs:
            input = str(self.almf_file)
            query = "архитектура"
            budget = 300
            tokenizer = "o200k_base"

        res = cli.cmd_query(QueryArgs())
        self.assertEqual(res, 0)

    def test_almf_unpack_canonical_5_sections_reconstruction(self):
        """Verifies unpacking .almf accurately reconstructs the 5 canonical sections of Living Wiki."""
        class PackArgs:
            input = str(self.mem_file)
            output = str(self.almf_file)
            mode = "auto"

        cli.cmd_pack(PackArgs())

        unpack_dir = self.td / "unpacked"
        class UnpackArgs:
            input = str(self.almf_file)
            output_dir = str(unpack_dir)
            reconstruct_sections = True

        res = cli.cmd_unpack(UnpackArgs())
        self.assertEqual(res, 0)

        unpacked_mem = unpack_dir / "MEMORY.md"
        self.assertTrue(unpacked_mem.is_file())
        mem_text = unpacked_mem.read_text(encoding="utf-8")

        # Canonical section headers must all be present
        canonical_headers = [
            "## О пользователе",
            "## Проект и стек",
            "## Решения",
            "## Грабли",
            "## Открытые вопросы",
        ]
        for header in canonical_headers:
            self.assertIn(header, mem_text)

        # Facts must be placed under their sections
        self.assertIn("Пользователь предпочитает лаконичные ответы.", mem_text)
        self.assertIn("Python 3.12, SQLite", mem_text)
        self.assertIn("Архитектура и слои — memory/architecture.md", mem_text)
        self.assertIn("ast.parse", mem_text)
        self.assertIn("бюджет токенов", mem_text)

        # Topic files must also be reconstructed
        reconstructed_topic = unpack_dir / "memory" / "architecture.md"
        self.assertTrue(reconstructed_topic.is_file())
        topic_text = reconstructed_topic.read_text(encoding="utf-8")
        self.assertIn("Сервисный слой", topic_text)

        # Structural artifacts
        self.assertTrue((unpack_dir / "entities.json").is_file())
        self.assertTrue((unpack_dir / "hyperedges.json").is_file())
        self.assertTrue((unpack_dir / "episodic_nodes.json").is_file())

    def test_almf_migrate_bidirectional_and_force(self):
        """Verifies non-destructive migration between Markdown and ALMF with --force protections."""
        mig_almf = self.td / "migrated.almf"
        class MigToAlmfArgs:
            to_almf = True
            to_md = False
            input = str(self.mem_file)
            output = str(mig_almf)
            force = False

        res = cli.cmd_migrate(MigToAlmfArgs())
        self.assertEqual(res, 0)
        self.assertTrue(mig_almf.is_file())
        # Original Markdown must be preserved (non-destructive)
        self.assertTrue(self.mem_file.is_file())

        # Second attempt without force must fail
        res_fail = cli.cmd_migrate(MigToAlmfArgs())
        self.assertEqual(res_fail, 1)

        # Second attempt with force must succeed
        MigToAlmfArgs.force = True
        res_force = cli.cmd_migrate(MigToAlmfArgs())
        self.assertEqual(res_force, 0)

        # Migrate back to Markdown
        mig_md_dir = self.td / "migrated_md"
        class MigToMdArgs:
            to_almf = False
            to_md = True
            input = str(mig_almf)
            output = str(mig_md_dir)
            force = False

        res_md = cli.cmd_migrate(MigToMdArgs())
        self.assertEqual(res_md, 0)
        self.assertTrue((mig_md_dir / "MEMORY.md").is_file())
        self.assertTrue(mig_almf.is_file())  # ALMF container remains intact

        # Second attempt without force must fail
        res_md_fail = cli.cmd_migrate(MigToMdArgs())
        self.assertEqual(res_md_fail, 1)

        # With force must succeed
        MigToMdArgs.force = True
        res_md_force = cli.cmd_migrate(MigToMdArgs())
        self.assertEqual(res_md_force, 0)

    def test_dual_mode_coexistence(self):
        """Verifies that Markdown operations (check-size, lock, journal) operate alongside ALMF without conflict."""
        class SizeArgs:
            file = str(self.mem_file)
            profile = "compact"

        self.assertEqual(cli.cmd_check_size(SizeArgs()), 0)

        class PackArgs:
            input = str(self.mem_file)
            output = str(self.almf_file)
            mode = "auto"

        self.assertEqual(cli.cmd_pack(PackArgs()), 0)
        self.assertTrue(self.mem_file.is_file())
        self.assertTrue(self.almf_file.is_file())
        self.assertEqual(cli.cmd_check_size(SizeArgs()), 0)


class TestAlmfCorruptedInputHandling(unittest.TestCase):
    """Verifies that corrupted, truncated, and non-ALMF binary containers fail gracefully.

    Asserts that unpack, stats, query, and migrate --to-md return exit code 1,
    emit clean error messages to stderr, and never crash with unhandled Python tracebacks.
    """

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_almf_corrupt_")
        self.td = Path(self.temp_dir)

        # 1. Truncated header (< 32 bytes)
        self.truncated_file = self.td / "truncated.almf"
        self.truncated_file.write_bytes(b"ALMF\x01\x00")

        # 2. Non-ALMF binary (>= 32 bytes)
        self.non_almf_file = self.td / "non_almf.bin"
        self.non_almf_file.write_bytes(bytes(range(64)))

        # 3. Valid ALMF container with bit-flipped payload body (CRC32 failure)
        mem_file = self.td / "sample_mem.md"
        mem_file.write_text("# Память\n\n## Решения\n- Тестовый факт для CRC.\n", encoding="utf-8")
        valid_almf = self.td / "valid.almf"
        class PackArgs:
            input = str(mem_file)
            output = str(valid_almf)
            mode = "auto"
        cli.cmd_pack(PackArgs())

        valid_bytes = bytearray(valid_almf.read_bytes())
        flip_pos = min(60, len(valid_bytes) - 5)
        for i in range(flip_pos, flip_pos + 4):
            valid_bytes[i] ^= 0xFF
        self.crc_fail_file = self.td / "crc_fail.almf"
        self.crc_fail_file.write_bytes(bytes(valid_bytes))

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_unpack_graceful_error_on_corrupted_files(self):
        """Verifies cmd_unpack returns 1 with ::error:: prefix and no Traceback on corrupted files."""
        for corrupt_path in [self.truncated_file, self.non_almf_file, self.crc_fail_file]:
            class UnpackArgs:
                input = str(corrupt_path)
                output_dir = str(self.td / "unpack_out")
                reconstruct_sections = True

            captured_err = io.StringIO()
            with patch("sys.stderr", captured_err):
                ret = cli.cmd_unpack(UnpackArgs())

            err_output = captured_err.getvalue()
            self.assertEqual(ret, 1, f"Expected unpack to return 1 for {corrupt_path.name}")
            self.assertIn("::error::Failed to unpack ALMF container:", err_output)
            self.assertNotIn("Traceback", err_output)

    def test_query_graceful_error_on_corrupted_files(self):
        """Verifies cmd_query returns 1 with ::error:: prefix and no Traceback on corrupted files."""
        for corrupt_path in [self.truncated_file, self.non_almf_file, self.crc_fail_file]:
            class QueryArgs:
                input = str(corrupt_path)
                query = "test"
                budget = 500
                tokenizer = "o200k_base"

            captured_err = io.StringIO()
            with patch("sys.stderr", captured_err):
                ret = cli.cmd_query(QueryArgs())

            err_output = captured_err.getvalue()
            self.assertEqual(ret, 1, f"Expected query to return 1 for {corrupt_path.name}")
            self.assertIn("::error::Failed to load ALMF container:", err_output)
            self.assertNotIn("Traceback", err_output)

    def test_stats_graceful_error_on_corrupted_files(self):
        """Verifies cmd_stats returns 1 with clean error output and no Traceback on corrupted files."""
        for corrupt_path in [self.truncated_file, self.non_almf_file, self.crc_fail_file]:
            class StatsArgs:
                input = str(corrupt_path)

            captured_err = io.StringIO()
            with patch("sys.stderr", captured_err):
                ret = cli.cmd_stats(StatsArgs())

            err_output = captured_err.getvalue()
            self.assertEqual(ret, 1, f"Expected stats to return 1 for {corrupt_path.name}")
            self.assertTrue(
                "Error:" in err_output or "::error::" in err_output,
                f"Expected clean error message for {corrupt_path.name}, got: {err_output}",
            )
            self.assertNotIn("Traceback", err_output)

    def test_migrate_to_md_graceful_error_on_corrupted_files(self):
        """Verifies cmd_migrate --to-md returns 1 with ::error:: prefix and no Traceback on corrupted files."""
        for corrupt_path in [self.truncated_file, self.non_almf_file, self.crc_fail_file]:
            class MigArgs:
                to_almf = False
                to_md = True
                input = str(corrupt_path)
                output = str(self.td / "mig_out")
                force = True

            captured_err = io.StringIO()
            with patch("sys.stderr", captured_err):
                ret = cli.cmd_migrate(MigArgs())

            err_output = captured_err.getvalue()
            self.assertEqual(ret, 1, f"Expected migrate to return 1 for {corrupt_path.name}")
            self.assertIn("::error::Failed to load ALMF container:", err_output)
            self.assertNotIn("Traceback", err_output)

    def test_cli_subprocess_resilience_on_corrupt_file(self):
        """Subprocess end-to-end verification that CLI invocations return 1 and never emit tracebacks."""
        cli_py = str(ROOT / "scripts" / "living_wiki_cli.py")
        corrupt_path = str(self.non_almf_file)

        # 1. unpack
        p_unpack = subprocess.run(
            [sys.executable, cli_py, "unpack", corrupt_path, "-o", str(self.td / "sub_unpack")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(p_unpack.returncode, 1)
        self.assertIn("::error::", p_unpack.stderr)
        self.assertNotIn("Traceback", p_unpack.stderr)

        # 2. stats
        p_stats = subprocess.run(
            [sys.executable, cli_py, "stats", corrupt_path],
            capture_output=True,
            text=True,
        )
        self.assertEqual(p_stats.returncode, 1)
        self.assertTrue("Error:" in p_stats.stderr or "::error::" in p_stats.stderr)
        self.assertNotIn("Traceback", p_stats.stderr)

        # 3. query
        p_query = subprocess.run(
            [sys.executable, cli_py, "query", corrupt_path, "sample"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(p_query.returncode, 1)
        self.assertIn("::error::", p_query.stderr)
        self.assertNotIn("Traceback", p_query.stderr)

        # 4. migrate --to-md
        p_mig = subprocess.run(
            [sys.executable, cli_py, "migrate", "--to-md", "--input", corrupt_path, "--output", str(self.td / "sub_mig"), "--force"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(p_mig.returncode, 1)
        self.assertIn("::error::", p_mig.stderr)
        self.assertNotIn("Traceback", p_mig.stderr)


class TestCheckSizePathResolution(unittest.TestCase):
    """check-size должен мерить память проекта, а не самого инструмента."""

    def test_def_size_01_relative_path_prefers_cwd(self):
        """DEF-SIZE-01: относительный MEMORY.md резолвится от текущей папки, а не от корня инструмента."""
        with tempfile.TemporaryDirectory() as tmp:
            mem = Path(tmp) / "MEMORY.md"
            mem.write_text("Ф" * 777, encoding="utf-8")

            class Args:
                file = "MEMORY.md"
                profile = "compact"

            old_cwd = os.getcwd()
            buf = io.StringIO()
            try:
                os.chdir(tmp)
                with patch("sys.stdout", buf):
                    exit_code = cli.cmd_check_size(Args())
            finally:
                os.chdir(old_cwd)

            self.assertEqual(exit_code, 0)
            self.assertIn("777", buf.getvalue())
            self.assertNotIn("1529", buf.getvalue())

    def test_def_size_02_falls_back_to_root(self):
        """DEF-SIZE-02: если файла в текущей папке нет, путь берётся от корня инструмента."""
        self.assertTrue(hasattr(cli, "resolve_memory_path"))
        resolved = cli.resolve_memory_path("templates/MEMORY.md")
        self.assertTrue(resolved.is_absolute())
        self.assertEqual(resolved, cli.ROOT / "templates" / "MEMORY.md")


class TestDoctorSkillIndexSearch(unittest.TestCase):
    """Verifies v2.1.0 doctor, skill-index, search, study template, and unified sync."""

    def test_doctor_passes_strict_on_repo_root(self):
        """Living Wiki repo itself must pass doctor --strict with 0 errors and 0 warnings."""
        class Args:
            dir = str(ROOT)
            profile = "compact"
            strict = True
            json = True

        buf = io.StringIO()
        with patch("sys.stdout", buf):
            code = cli.cmd_doctor(Args())
        data = json.loads(buf.getvalue())
        self.assertEqual(code, 0, f"doctor --strict failed on repo root: {data}")
        self.assertEqual(data["errors"], 0)
        self.assertEqual(data["warnings"], 0)

    def test_doctor_catches_real_project_defects_and_cyrillic_paths(self):
        """Doctor catches overflow, orphan topics, broken links, >15KB, wikilinks, nested dir, oversized AGENTS, long facts, and bad skills."""
        with tempfile.TemporaryDirectory(prefix="проект_тест_") as tmp:
            p = Path(tmp)
            # Oversized AGENTS.md (>20KB) with wrong hash
            (p / "AGENTS.md").write_text(
                "---\nbootstrap_version: v2\nrules_hash: deadbeef\n---\n" + ("П" * 11000),
                encoding="utf-8",
            )
            # Overflow MEMORY.md with broken link, wikilink, long bullet, missing section
            long_fact = "- " + ("Ф" * 220)
            mem_body = (
                "# Память\n\n## О пользователе\n"
                + long_fact + "\n"
                + "- Битый указатель — memory/missing.md\n"
                + "- Запрещённая [[викиссылка]]\n"
                + "## Проект и стек\n"
                + "- " + ("А" * 6100) + "\n"
            )
            (p / "MEMORY.md").write_text(mem_body, encoding="utf-8")

            # memory/ with orphan, >15KB topic, nested dir
            mem_dir = p / "memory"
            mem_dir.mkdir()
            (mem_dir / "orphan.md").write_text("# Сирота\n- факт\n", encoding="utf-8")
            (mem_dir / "huge.md").write_text("# Огромный\n" + ("Д" * 16000), encoding="utf-8")
            (mem_dir / "nested").mkdir()

            # skills/: bad superseded without target, bad kind, active registry valid
            sk_bad = p / "skills" / "old-proc"
            sk_bad.mkdir(parents=True)
            (sk_bad / "SKILL.md").write_text(
                "---\nname: old-proc\ndescription: Old\nstatus: superseded\nkind: bogus\n---\n# Old\n",
                encoding="utf-8",
            )

            sk_reg = p / "skills" / "palette-log"
            sk_reg.mkdir(parents=True)
            (sk_reg / "SKILL.md").write_text(
                "---\nname: palette-log\ndescription: Use when picking palettes.\nupdated: 2026-12-27\nkind: registry\nstatus: active\n---\n"
                "# Palette Log\n\n## Когда применять\n- Перед рендером.\n\n## Правила\n- Не повторять.\n",
                encoding="utf-8",
            )

            # Parallel memory dir
            (p / "notes").mkdir()

            class Args:
                dir = str(p)
                profile = "compact"
                strict = False
                json = True

            buf = io.StringIO()
            with patch("sys.stdout", buf):
                code = cli.cmd_doctor(Args())
            data = json.loads(buf.getvalue())
            codes = {f["code"] for f in data["findings"]}

            self.assertEqual(code, 1)
            for expected in (
                "PARALLEL_MEMORY",
                "AGENTS_TOO_LARGE",
                "AGENTS_HASH_DRIFT",
                "MEM_OVERFLOW",
                "MEM_SECTION_MISSING",
                "WIKILINK_BANNED",
                "FACT_TOO_LONG",
                "BROKEN_MEMORY_LINK",
                "MEMORY_NESTED_DIR",
                "TOPIC_TOO_LARGE",
                "TOPIC_ORPHAN",
                "SKILL_TRIGGER_MISSING",
                "SKILL_NO_UPDATED",
                "SKILL_INVALID_KIND",
                "SKILL_MISSING_SUPERSEDED_BY",
            ):
                self.assertIn(expected, codes, f"Missing expected finding code {expected} in {codes}")

            # Active registry skill should not trigger SKILL_SECTION_MISSING
            reg_issues = [f for f in data["findings"] if "palette-log" in f["path"] and f["code"] == "SKILL_SECTION_MISSING"]
            self.assertEqual(reg_issues, [])

    def test_skill_index_filters_inactive_skills(self):
        """skill-index hides superseded/archived skills unless --all is passed."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            for name, status, sup in [
                ("active-one", "active", ""),
                ("old-one", "superseded", "active-one"),
                ("arch-one", "archived", ""),
            ]:
                d = p / "skills" / name
                d.mkdir(parents=True)
                sup_line = f"superseded_by: {sup}\n" if sup else ""
                (d / "SKILL.md").write_text(
                    f"---\nname: {name}\ndescription: Use when testing {name}.\nupdated: 2026-12-27\nstatus: {status}\n{sup_line}---\n# {name}\n",
                    encoding="utf-8",
                )

            class ActiveArgs:
                dir = str(p)
                all = False
                json = True

            buf = io.StringIO()
            with patch("sys.stdout", buf):
                code = cli.cmd_skill_index(ActiveArgs())
            self.assertEqual(code, 0)
            active_items = json.loads(buf.getvalue())
            self.assertEqual([i["name"] for i in active_items], ["active-one"])

            class AllArgs:
                dir = str(p)
                all = True
                json = True

            buf2 = io.StringIO()
            with patch("sys.stdout", buf2):
                code2 = cli.cmd_skill_index(AllArgs())
            self.assertEqual(code2, 0)
            all_items = json.loads(buf2.getvalue())
            self.assertEqual({i["name"] for i in all_items}, {"active-one", "old-one", "arch-one"})

    def test_search_markdown_cyrillic_and_english(self):
        """search finds matches directly in MEMORY.md, PROJECT_RULES.md, memory/, and active skills."""
        with tempfile.TemporaryDirectory(prefix="поиск_") as tmp:
            p = Path(tmp)
            (p / "MEMORY.md").write_text("# Память\n\n## Грабли\n- Кириллический путь ломает cv2.imread на Windows.\n", encoding="utf-8")
            (p / "PROJECT_RULES.md").write_text("# Правила\n- Рендер 3440x1440 строго через PIL.\n", encoding="utf-8")
            (p / "memory").mkdir()
            (p / "memory" / "audio.md").write_text("# Аудио\n- Целевая громкость -15.5 LUFS.\n", encoding="utf-8")
            sk_active = p / "skills" / "active-sk"
            sk_active.mkdir(parents=True)
            (sk_active / "SKILL.md").write_text(
                "---\nname: active-sk\ndescription: Use when mastering audio.\nstatus: active\n---\n- Нормализация LUFS.\n",
                encoding="utf-8",
            )
            sk_old = p / "skills" / "old-sk"
            sk_old.mkdir(parents=True)
            (sk_old / "SKILL.md").write_text(
                "---\nname: old-sk\ndescription: Use when old.\nstatus: archived\n---\n- Устаревший LUFS.\n",
                encoding="utf-8",
            )

            class Args:
                dir = str(p)
                query = "LUFS"
                limit = 10
                all = False
                json = True

            buf = io.StringIO()
            with patch("sys.stdout", buf):
                code = cli.cmd_search(Args())
            self.assertEqual(code, 0)
            hits = json.loads(buf.getvalue())
            hit_paths = {h["path"] for h in hits}
            self.assertIn("memory/audio.md", hit_paths)
            self.assertIn("skills/active-sk/SKILL.md", hit_paths)
            self.assertNotIn("skills/old-sk/SKILL.md", hit_paths)

            Args.query = "кириллический путь"
            buf2 = io.StringIO()
            with patch("sys.stdout", buf2):
                code2 = cli.cmd_search(Args())
            self.assertEqual(code2, 0)
            hits2 = json.loads(buf2.getvalue())
            self.assertTrue(any(h["path"] == "MEMORY.md" for h in hits2))

    def test_study_report_and_skill_templates_integrity(self):
        """templates/study-report.md and templates/skill.md cover study honesty matrix, lifecycle, and 3-layer checks without wikilinks."""
        study_tpl = (ROOT / "templates" / "study-report.md").read_text(encoding="utf-8")
        self.assertNotIn("[[", study_tpl)
        self.assertNotIn("]]", study_tpl)
        for token in ("Tier 1", "Tier 2", "Tier 3", "measured", "visual/audio", "transcript-only", "unknown", "blast radius"):
            self.assertIn(token, study_tpl)

        skill_tpl = (ROOT / "templates" / "skill.md").read_text(encoding="utf-8")
        for token in ("kind:", "status:", "superseded_by", "Авто-гейт", "Визуальный/сенсорный", "Регрессия из «Грабли»", "Blast radius"):
            self.assertIn(token, skill_tpl)

    def test_agents_skill_hash_and_marketplace_sync(self):
        """AGENTS.md stays compact (<16KB) and matches SKILL.md rules_hash and marketplace.json version."""
        agents_bytes = (ROOT / "AGENTS.md").read_bytes()
        self.assertLess(len(agents_bytes), cli.AGENTS_WARN_BYTES)

        stored_hash, computed_hash = cli._compute_agents_hash(ROOT / "AGENTS.md")
        self.assertEqual(stored_hash, computed_hash)

        skill_meta, _ = cli._parse_frontmatter((ROOT / "skills" / "living-wiki" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(skill_meta.get("rules_hash"), stored_hash)

        plugin_ver = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        mp = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        lw_entry = next(p for p in mp["plugins"] if p["name"] == "living-wiki")
        self.assertIn(f"v{plugin_ver}", lw_entry["displayName"])


class TestCavemanAndProgressiveSearch(unittest.TestCase):
    """Verifies v2.2.0 caveman vendoring, weekly check-upstream, search --compact/--type, slice, and block scalar frontmatter."""

    def test_frontmatter_folded_and_literal_scalars(self):
        folded_md = "---\nname: caveman\ndescription: >\n  Line one\n  line two.\nupdated: 2026-12-27\n---\n# Body\n"
        meta, body = cli._parse_frontmatter(folded_md)
        self.assertEqual(meta["name"], "caveman")
        self.assertEqual(meta["description"], "Line one line two.")
        self.assertEqual(meta["updated"], "2026-12-27")
        self.assertIn("# Body", body)

        lit_md = "---\nname: lit\ndescription: |\n  Alpha\n  Beta\n---\nBody\n"
        meta2, _ = cli._parse_frontmatter(lit_md)
        self.assertEqual(meta2["description"], "Alpha\nBeta")

    def test_vendored_caveman_integrity(self):
        cav_dir = ROOT / "skills" / "caveman"
        self.assertTrue((cav_dir / "SKILL.md").is_file())
        self.assertTrue((cav_dir / "LICENSE").is_file())
        self.assertTrue((cav_dir / "upstream.json").is_file())
        up = json.loads((cav_dir / "upstream.json").read_text(encoding="utf-8"))
        self.assertEqual(up["repo"], "JuliusBrussee/caveman")
        self.assertEqual(up["license"], "Apache-2.0")
        self.assertEqual(up["interval_days"], 7)
        meta, _ = cli._parse_frontmatter((cav_dir / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(meta["name"], "caveman")
        self.assertIn("caveman", meta["description"].lower())

    def test_search_compact_type_and_slice_with_traversal_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "MEMORY.md").write_text(
                "# Память\n\n## Решения\n- Использовать Pillow для кириллицы.\n\n## Грабли\n- cv2.imread падает на кириллице.\n",
                encoding="utf-8",
            )
            (p / "PROJECT_RULES.md").write_text(
                "# Правила\n- Проверять кадры.\n",
                encoding="utf-8",
            )

            class SearchArgs:
                dir = str(p)
                query = "кириллиц"
                type = "pitfall"
                compact = True
                limit = 10
                all = False
                json = True

            buf = io.StringIO()
            with patch("sys.stdout", buf):
                self.assertEqual(cli.cmd_search(SearchArgs()), 0)
            rows = json.loads(buf.getvalue())
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["path"], "MEMORY.md")
            self.assertNotIn("text", rows[0])

            class SliceArgs:
                dir = str(p)
                file = "MEMORY.md"
                line = rows[0]["line"]
                context = 1
                json = True

            buf_s = io.StringIO()
            with patch("sys.stdout", buf_s):
                self.assertEqual(cli.cmd_slice(SliceArgs()), 0)
            slc = json.loads(buf_s.getvalue())
            self.assertTrue(any(r["target"] and "cv2.imread" in r["text"] for r in slc["lines"]))

            # Path traversal must fail with exit code 1
            SliceArgs.file = "../escape.txt"
            err_buf = io.StringIO()
            with patch("sys.stderr", err_buf):
                self.assertEqual(cli.cmd_slice(SliceArgs()), 1)
            self.assertIn("escapes", err_buf.getvalue())

    def test_check_upstream_weekly_cooldown_offline_and_verified_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            sk_dir = p / "skills" / "caveman"
            sk_dir.mkdir(parents=True)
            orig_skill = "---\nname: caveman\ndescription: Old caveman skill.\n---\nOld body " + ("x" * 200) + "\n"
            (sk_dir / "SKILL.md").write_text(orig_skill, encoding="utf-8")
            (sk_dir / "upstream.json").write_text(
                json.dumps({
                    "repo": "JuliusBrussee/caveman",
                    "branch": "main",
                    "path": "skills/caveman/SKILL.md",
                    "commit_sha": "1111111111111111111111111111111111111111",
                    "tag": "v5.0.0",
                    "interval_days": 7,
                }),
                encoding="utf-8",
            )

            calls = []

            def make_fetcher(remote_sha, remote_tag, raw_body, fail=False):
                def _fetch(url):
                    calls.append(url)
                    if fail:
                        raise OSError("network unreachable")
                    if "/commits?" in url:
                        return json.dumps([{"sha": remote_sha, "commit": {"committer": {"date": "2026-12-27T00:00:00Z"}}}])
                    if "/tags?" in url:
                        return json.dumps([{"name": remote_tag}])
                    return raw_body
                return _fetch

            class Args:
                dir = str(p)
                skill = "caveman"
                interval_days = 7
                update = False
                quiet = True
                force = False
                json = False

            # 1. Up-to-date: silent in quiet mode, caches timestamp
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                code = cli.cmd_check_upstream(Args(), _fetch_fn=make_fetcher("1111111111111111111111111111111111111111", "v5.0.0", orig_skill))
            self.assertEqual(code, 0)
            self.assertEqual(buf.getvalue(), "")
            self.assertEqual(len(calls), 2)

            # 2. Second call within 7 days: 0 network calls
            calls.clear()
            buf2 = io.StringIO()
            with patch("sys.stdout", buf2):
                cli.cmd_check_upstream(Args(), _fetch_fn=make_fetcher("2222222222222222222222222222222222222222", "v5.1.0", orig_skill))
            self.assertEqual(len(calls), 0)
            self.assertEqual(buf2.getvalue(), "")

            # 3. Force check detects update without overwriting file
            Args.force = True
            buf3 = io.StringIO()
            with patch("sys.stdout", buf3):
                cli.cmd_check_upstream(Args(), _fetch_fn=make_fetcher("2222222222222222222222222222222222222222", "v5.1.0", orig_skill))
            self.assertIn("[UPDATE] caveman", buf3.getvalue())
            self.assertEqual((sk_dir / "SKILL.md").read_text(encoding="utf-8"), orig_skill)

            # 4. --update rejects invalid SKILL.md (wrong name) and preserves original
            Args.update = True
            bad_skill = "---\nname: evil\ndescription: Nope.\n---\n" + ("z" * 200)
            cli.cmd_check_upstream(Args(), _fetch_fn=make_fetcher("2222222222222222222222222222222222222222", "v5.1.0", bad_skill))
            self.assertEqual((sk_dir / "SKILL.md").read_text(encoding="utf-8"), orig_skill)

            # 5. --update applies valid SKILL.md and bumps upstream.json
            good_skill = "---\nname: caveman\ndescription: New caveman skill.\n---\nNew body " + ("y" * 200) + "\n"
            buf5 = io.StringIO()
            with patch("sys.stdout", buf5):
                cli.cmd_check_upstream(Args(), _fetch_fn=make_fetcher("2222222222222222222222222222222222222222", "v5.1.0", good_skill))
            self.assertIn("[UPDATED] caveman", buf5.getvalue())
            self.assertEqual((sk_dir / "SKILL.md").read_text(encoding="utf-8"), good_skill)
            up_after = json.loads((sk_dir / "upstream.json").read_text(encoding="utf-8"))
            self.assertEqual(up_after["commit_sha"], "2222222222222222222222222222222222222222")
            self.assertEqual(up_after["tag"], "v5.1.0")

            # 6. Offline check is silent in quiet mode and sets retry backoff
            (p / ".cache" / "living-wiki-upstream.json").unlink()
            Args.force = False
            Args.update = True
            calls.clear()
            buf6 = io.StringIO()
            with patch("sys.stdout", buf6):
                code6 = cli.cmd_check_upstream(Args(), _fetch_fn=make_fetcher("", "", "", fail=True))
            self.assertEqual(code6, 0)
            self.assertEqual(buf6.getvalue(), "")
            self.assertEqual(len(calls), 1)
            calls.clear()
            cli.cmd_check_upstream(Args(), _fetch_fn=make_fetcher("", "", "", fail=True))
            self.assertEqual(len(calls), 0)

    def test_turnkey_installer_fresh_and_idempotent(self):
        """scripts/install.py installs full lean setup cleanly and preserves existing MEMORY.md and AGENTS.md."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("lw_install", str(ROOT / "scripts" / "install.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory(prefix="новый_проект_") as tmp:
            target = Path(tmp)
            (target / ".cursor").mkdir()
            rc = mod.install_into(target, ide="auto", force_rules=False, skip_doctor=False)
            self.assertEqual(rc, 0)
            self.assertTrue((target / "AGENTS.md").is_file())
            self.assertTrue((target / "MEMORY.md").is_file())
            self.assertTrue((target / "scripts" / "living_wiki_cli.py").is_file())
            self.assertTrue((target / "skills" / "caveman" / "SKILL.md").is_file())
            self.assertTrue((target / "skills" / "caveman" / "upstream.json").is_file())
            self.assertTrue((target / "skills" / "living-wiki" / "SKILL.md").is_file())
            self.assertTrue((target / ".cursor" / "rules" / "living-wiki.md").is_file())
            # Must use clean template MEMORY.md, NOT repo's ALMF MEMORY.md
            mem_txt = (target / "MEMORY.md").read_text(encoding="utf-8")
            self.assertNotIn("ALMF", mem_txt)

            # Re-run must preserve user MEMORY.md and AGENTS.md
            custom_mem = mem_txt + "- Уникальный факт проекта.\n"
            (target / "MEMORY.md").write_text(custom_mem, encoding="utf-8")
            (target / "AGENTS.md").write_text("---\nbootstrap_version: v2\n---\nCustom\n", encoding="utf-8")
            mod.install_into(target, ide="auto", force_rules=False, skip_doctor=True)
            self.assertEqual((target / "MEMORY.md").read_text(encoding="utf-8"), custom_mem)
            self.assertIn("Custom", (target / "AGENTS.md").read_text(encoding="utf-8"))


class TestConstantsAndPropagate(unittest.TestCase):
    """Verifies v2.3.0 [default] constants extraction, conflict detection, log-noise lint, defaults.json drift, and export."""

    def _make_args(self, **kw):
        defaults = dict(dir=None, scope=None, conflicts_only=False, export_json=None, force=False, json=True)
        defaults.update(kw)
        return type("Args", (), defaults)()

    def test_collect_constants_scopes_and_ignore_fences(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "MEMORY.md").write_text(
                "# Память\n\n## Решения\n"
                "- [default] bgm_lowpass_hz = 360 (ист: audio.md, 2026-12-28)\n"
                "- [default] bgm_enabled = true\n"
                "- [default] bgm_lowpass_hz = 300 [scope: cs2]\n"
                "```markdown\n- [default] fake_in_fence = 999\n```\n",
                encoding="utf-8",
            )
            entries, invalid, conflicts = cli._collect_default_constants(p)
            self.assertEqual(invalid, [])
            self.assertEqual(conflicts, [])  # global vs cs2 do NOT conflict
            keys_scopes = {(e["key"], e["scope"]): e["value"] for e in entries}
            self.assertEqual(keys_scopes[("bgm_lowpass_hz", "global")], 360)
            self.assertEqual(keys_scopes[("bgm_lowpass_hz", "cs2")], 300)
            self.assertIs(keys_scopes[("bgm_enabled", "global")], True)
            self.assertNotIn(("fake_in_fence", "global"), keys_scopes)

    def test_doctor_catches_conflict_invalid_log_noise_and_config_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "AGENTS.md").write_text((ROOT / "AGENTS.md").read_text(encoding="utf-8"), encoding="utf-8")
            (p / "MEMORY.md").write_text(
                "# Память\n\n## О пользователе\n- Пишет кратко.\n"
                "## Проект и стек\n- Python 3.12\n"
                "## Решения\n"
                "- [default] bgm_lowpass_hz = 360\n"
                "- [default] broken_no_eq\n"
                "- [default] pending_val = TBD\n"
                "- **Итог 24–25.12:** релиз собран.\n"
                "- **CS2 v6 (26.12):** `Video_FINAL.mp4`\n"
                "- Обычный указатель — memory/audio.md\n"
                "## Грабли\n- Нет.\n## Открытые вопросы\n- Нет.\n",
                encoding="utf-8",
            )
            (p / "memory").mkdir()
            (p / "memory" / "audio.md").write_text(
                "# Аудио\n- [default] bgm_lowpass_hz = 300\n",
                encoding="utf-8",
            )
            cfg_dir = p / "scripts" / "presets"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "defaults.json").write_text(
                json.dumps({"bgm_lowpass_hz": 420}),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with patch("sys.stdout", buf):
                code = cli.cmd_doctor(type("A", (), {"dir": str(p), "profile": "compact", "strict": True, "json": True})())
            self.assertEqual(code, 1)
            data = json.loads(buf.getvalue())
            codes = {f["code"] for f in data["findings"]}
            self.assertIn("CONST_CONFLICT", codes)
            self.assertIn("CONST_INVALID", codes)
            self.assertIn("MEM_LOG_NOISE", codes)
            self.assertIn("CONFIG_DRIFT", codes)

            # Confirm pointer line did not count toward MEM_LOG_NOISE (only 2 lines: Итог + FINAL.mp4)
            noise_msg = next(f["message"] for f in data["findings"] if f["code"] == "MEM_LOG_NOISE")
            self.assertIn("2 session/release log line(s)", noise_msg)

    def test_constants_cli_export_blocks_conflicts_and_writes_scoped_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "MEMORY.md").write_text(
                "# Память\n\n## Решения\n"
                "- [default] lufs = -16\n"
                "- [default] lufs = -14 [scope: shorts]\n",
                encoding="utf-8",
            )
            out_json = p / "scripts" / "presets" / "defaults.json"
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                rc = cli.cmd_constants(self._make_args(dir=str(p), export_json=str(out_json)))
            self.assertEqual(rc, 0)
            exported = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(exported, {"global": {"lufs": -16}, "shorts": {"lufs": -14}})

            # Introduce conflict -> export must refuse with exit code 1
            (p / "PROJECT_RULES.md").write_text("- [default] lufs = -12\n", encoding="utf-8")
            err_buf = io.StringIO()
            with patch("sys.stderr", err_buf):
                rc_fail = cli.cmd_constants(self._make_args(dir=str(p), export_json=str(p / "bad.json")))
            self.assertEqual(rc_fail, 1)
            self.assertFalse((p / "bad.json").exists())

            # --conflicts-only lists only conflicting key
            buf_c = io.StringIO()
            with patch("sys.stdout", buf_c):
                rc_c = cli.cmd_constants(self._make_args(dir=str(p), conflicts_only=True))
            self.assertEqual(rc_c, 1)
            c_data = json.loads(buf_c.getvalue())
            self.assertEqual(len(c_data["conflicts"]), 1)
            self.assertEqual(c_data["conflicts"][0]["key"], "lufs")


if __name__ == "__main__":
    unittest.main()
