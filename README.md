<p align="center">
  <img src="./assets/hero-90s.svg" width="100%" alt="LIVING WIKI v2.3.0 — 90s Win98 / CRT Edition" />
</p>

<p align="center">
  <img src="./assets/badges90s.svg" width="100%" alt="88x31 Web 1.0 badges: v2.3.0, rules v2, NO DAEMON, 43/43, caveman 5.1, MIT" />
</p>

<p align="center">
  <a href="#установка-одной-фразой"><b>[ УСТАНОВКА ]</b></a> ·
  <a href="#архитектура"><b>[ АРХИТЕКТУРА ]</b></a> ·
  <a href="#живое-демо"><b>[ MS-DOS ДЕМО ]</b></a> ·
  <a href="#возможности"><b>[ ВОЗМОЖНОСТИ ]</b></a> ·
  <a href="#команды-cli"><b>[ CLI ]</b></a> ·
  <a href="#лицензия"><b>[ FREEWARE / MIT ]</b></a>
</p>

<p align="center">
  <b>★ ДОБРО ПОЖАЛОВАТЬ В LIVING WIKI v2.3.0 ★</b><br/>
  <sub>Одна дискета правды: Markdown-память, константы <code>[default]</code>, обучение <code>Study → Skill</code> и тихий <code>caveman</code>.<br/>Без Obsidian, без графа, без Node/Bun/SQLite-демона · работает в любом AI-агенте (даже на 800×600).</sub>
</p>

> **In English:** a zero-daemon agent memory plugin (`v2.3.0`, rules `v2`) built on plain Markdown and git — `[default]` constants with `Propagate on Save`, a `Study → IR → Skill` reference-learning pipeline, lifecycle-managed skills, progressive 3-step search, a built-in `caveman` skill with silent weekly upstream checks, and a stdlib Python CLI (`install.py`, `doctor`, `constants`, `search`, `slice`, `skill-index`, `check-upstream`).

---

## Установка одной фразой

Просто отправь своему AI-агенту эту строку:

```text
https://github.com/timurthenix-glitch/living-wiki - поставь в проект и оформи память
```

<details>
<summary><b>Что агент сделает автоматически (инструкция для AI-агента)</b></summary>

1. Клонирует репозиторий во временную папку: `git clone --depth 1 https://github.com/timurthenix-glitch/living-wiki.git <tmp>`.
2. Запустит turnkey-установщик: `python <tmp>/scripts/install.py <корень_проекта>` — поставит `AGENTS.md`, чистый `MEMORY.md` из `templates/MEMORY.md`, `scripts/living_wiki_cli.py`, `templates/`, `skills/living-wiki/`, `skills/caveman/` и указатели IDE (**не** затирая существующие `MEMORY.md` и `AGENTS.md`), затем удалит `<tmp>`.
3. Просканирует проект (README, конфиги, стек, структуру) и заполнит `MEMORY.md` проверенными фактами и константами `[default]`, а доменные правила вынесет в отдельный `PROJECT_RULES.md`.
4. Прогонит `python scripts/living_wiki_cli.py doctor` и доведёт до `0 error(s)`.

</details>

<details>
<summary><b>Установка вручную (Claude Code и другие IDE)</b></summary>

**Claude Code:**
```text
/plugin marketplace add timurthenix-glitch/living-wiki
/plugin install living-wiki@living-wiki
```

**Любая другая IDE / агент:**
```bash
git clone --depth 1 https://github.com/timurthenix-glitch/living-wiki.git /tmp/lw
python /tmp/lw/scripts/install.py . --ide auto   # или --ide all|cursor|windsurf|cline|copilot|antigravity|kiro|junie|qoder
rm -rf /tmp/lw
```

- **Не** копируй рабочий `MEMORY.md` из корня этого репозитория — установщик сам берёт чистый `templates/MEMORY.md`.
- В **Antigravity** один раз включи `.agents/rules/living-wiki.md` в `Settings → Rules → Always On`.

</details>

<p align="center">
  <img src="./assets/divider-90s.svg" width="100%" alt="" />
</p>

## Архитектура

<p align="center">
  <img src="./assets/architecture-90s.svg" width="100%" alt="Living Wiki Memory and Learning Pipeline" />
</p>

---

## Живое демо (MS-DOS Prompt)

<p align="center">
  <img src="./assets/demo-90s.webp" width="100%" alt="Windows 98 MS-DOS Prompt demo: install, constants, doctor, check-upstream" />
</p>

---

## Возможности

<table>
  <tr>
    <td width="50%"><img src="./assets/card-constants-90s.svg" width="100%" alt="Константы вместо логов" /></td>
    <td width="50%"><img src="./assets/card-study-90s.svg" width="100%" alt="Study to IR to Skill" /></td>
  </tr>
  <tr>
    <td width="50%"><img src="./assets/card-search-90s.svg" width="100%" alt="3-шаговый поиск без демона" /></td>
    <td width="50%"><img src="./assets/card-caveman-90s.svg" width="100%" alt="Встроенный caveman и авто-чек" /></td>
  </tr>
</table>

<p align="center">
  <img src="./assets/divider-90s.svg" width="100%" alt="" />
</p>

## Структура проекта после установки

```text
AGENTS.md              — компактное ядро правил Living Wiki (~15 КБ, проверяется rules_hash)
PROJECT_RULES.md       — доменные регламенты проекта (отдельно — не режется лимитом ~24 КБ)
MEMORY.md              — горячий слой: факты и [default] константы (compact 6k / standard 15k / expanded 50k)
memory/<тема>.md       — холодный слой: аудиты, замеры, детали (плоские имена, до ~15 КБ)
skills/<имя>/SKILL.md  — процедуры (kind: procedure) и реестры (kind: registry) + встроенный caveman
scripts/presets/       — (по задаче) IR, метрики и экспорт defaults.json
```

---

## Команды CLI

<details open>
<summary><b>Повседневная работа (stdlib Python, без зависимостей)</b></summary>

```bash
python scripts/living_wiki_cli.py doctor [--dir PATH] [--profile compact|standard|expanded] [--strict] [--json]
python scripts/living_wiki_cli.py constants [--dir PATH] [--scope SCOPE] [--conflicts-only] [--export-json PATH] [--json]
python scripts/living_wiki_cli.py search "<запрос>" [--dir PATH] [--type all|memory|rules|topic|pitfall|decision|skill] [--compact] [--limit 10]
python scripts/living_wiki_cli.py slice <файл> <строка> [--context 5] [--dir PATH] [--json]
python scripts/living_wiki_cli.py skill-index [--dir PATH] [--all] [--json]
python scripts/living_wiki_cli.py check-size [FILE] [--profile compact|standard|expanded]
python scripts/living_wiki_cli.py check-upstream [--dir PATH] [--skill caveman] [--interval-days 7] [--update] [--quiet] [--force]
```

</details>

<details>
<summary><b>Жизненный цикл скилов и обучение на референсах (Study → IR → Skill)</b></summary>

- **Обучение на корпусе:** дедупликация (`SHA-256`) → машиночитаемый IR/метрики → честная матрица точности (`Tier 1/2/3`) и метода (`measured` / `visual/audio` / `transcript-only` / `unknown`, шаблон `templates/study-report.md`) → анти-паттерны → **отдельный `skills/<имя>/SKILL.md`** на каждый новый стиль, автора или формат.
- **Контроль скилов:** frontmatter `kind: procedure | registry`, `status: active | superseded | archived`, `superseded_by`, 3-слойная `## Проверка` (авто-гейт / визуал или аудио / регрессия из `## Грабли`); при `> 150` строках детали выносятся в `details.md`.
- **Грабли с `blast radius`:** `Симптом → Корень → Фикс → Где ещё проверить`.

</details>

<details>
<summary><b>Опциональный бинарный движок ALMF</b></summary>

Для сверхплотной архивации больших трасс/ADR/AST и поиска под строгий бюджет токенов в репозитории есть опциональный модуль **ALMF** (`pack`, `unpack`, `query`, `stats`, `migrate`) — подробности в [docs/ALMF_SPECIFICATION.md](docs/ALMF_SPECIFICATION.md). Для повседневной работы достаточно Markdown + `constants` + `search` + `doctor`.

</details>

<details>
<summary><b>Версионирование и CI-проверки</b></summary>

- Единая схема правил — **`v2`** (`bootstrap_version: v2` в `AGENTS.md`, `skill v2` в `skills/living-wiki/SKILL.md`).
- Пакет плагина — **`v2.3.0`** (`.claude-plugin/plugin.json` и `marketplace.json` синхронизированы).
- Встроенный скил **`caveman`**: `JuliusBrussee/caveman` **`v5.1.0`** (`Apache-2.0`, `skills/caveman/upstream.json`).
- Свежесть правил отслеживается информационным `rules_hash` (авто-перезапись `AGENTS.md` запрещена; `MEMORY.md`, `memory/`, `PROJECT_RULES.md` и `skills/` не сбрасываются).
- Старая Obsidian-схема (`wiki/`, `self/`, `[[wikilinks]]`) сохранена как `living-wiki-legacy-v0.1` (тег `living-wiki--v0.2.0`).

`.github/workflows/checks.yml` на каждый push/PR прогоняет:
1. `scripts/check-rule-pointers.sh` — синхронность 8 указателей с `templates/rule-pointer.md`;
2. `scripts/check-version-sync.sh` — совпадение `v2`, `rules_hash`, `plugin.json` и `marketplace.json`;
3. `scripts/rules-hash.sh --check` — валидность `rules_hash`;
4. `scripts/check-json-valid.sh` — валидность JSON-манифестов;
5. `python3 scripts/living_wiki_cli.py doctor --dir . --strict` — строгий самоаудит;
6. `python3 -m unittest tests/test_living_wiki.py` — 43/43 модульных и интеграционных теста.

</details>

---

## Лицензия

MIT (основной репозиторий) · `skills/caveman/` — Apache-2.0 (`JuliusBrussee/caveman`).
