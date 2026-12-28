# Living Wiki — живая память агента: MEMORY.md + скилы (v2)

Единое компактное ядро правил, двуслойная Markdown-память, жизненный цикл скилов, протокол обучения на референсах и кросс-платформенный CLI (`doctor`, `skill-index`, `search`, `check-size`). Без Obsidian, без графа, без базы данных и API-ключей.

> **In English:** a Claude Code plugin (also usable standalone with any file-reading agent) that gives an agent durable project memory — a flat `MEMORY.md` of short declarative facts, `memory/<topic>.md` cold storage, separate `PROJECT_RULES.md` for domain rules, `skills/<name>/SKILL.md` for repeatable procedures and registries, a structured Study→IR→Skill reference-learning pipeline, and a stdlib Python CLI (`doctor`, `skill-index`, `search`, `check-size`).

## Для AI-агента (если пользователь прислал только ссылку)

Если пользователь написал `https://github.com/timurthenix-glitch/living-wiki - поставь в проект и оформи память`:

1. Клонируй репозиторий во временную папку (`git clone --depth 1 https://github.com/timurthenix-glitch/living-wiki.git <tmp>`).
2. Запусти установщик на корень проекта: `python <tmp>/scripts/install.py <корень_проекта>` (добавит `AGENTS.md`, чистый `MEMORY.md` из `templates/MEMORY.md`, `scripts/living_wiki_cli.py`, `templates/`, `skills/living-wiki/`, `skills/caveman/` и нужные указатели IDE; **не** затрёт существующие `MEMORY.md` и `AGENTS.md`), затем удали `<tmp>`.
3. Просканируй сам проект (README, конфиги, стек, структуру, существующие инструкции) и **оформи `MEMORY.md`** реальными проверенными фактами (а доменные регламенты — в `PROJECT_RULES.md`, без раздувания `AGENTS.md`).
4. Прогони `python scripts/living_wiki_cli.py doctor` и добейся `0 error(s)`.

*(Если агент работает в Claude Code, можно просто выполнить команды плагина ниже и сразу оформить `MEMORY.md`.)*

## Что создаётся в проекте

```
AGENTS.md              — ядро правил Living Wiki (единое и компактное, ~14 КБ; проверяется rules_hash)
PROJECT_RULES.md       — доменные правила проекта (отдельно, чтобы не ломать rules_hash и лимит контекста)
MEMORY.md              — горячий слой памяти: факты и указатели (compact 6000 / standard 15000 / expanded 50000 симв.)
memory/<тема>.md       — холодный слой: детали, замеры, аудиты (плоские имена, до ~15 КБ)
skills/<имя>/SKILL.md  — процедуры (kind: procedure) и реестры (kind: registry); детали при >150 строках в details.md
```

На старте достаточно `AGENTS.md` и `MEMORY.md` (скопированного из `templates/MEMORY.md`). `PROJECT_RULES.md`, `memory/` и `skills/` появляются по мере необходимости.

## Как это работает

- Факт выяснился в диалоге — агент пишет его в `MEMORY.md` сразу, в том же ответе. Для нескольких форматов/веток используется `[scope: ...]`, для документов и проверок — источник `(ист: …, YYYY-MM-DD)`.
- Повторяемая процедура становится `skills/<имя>/SKILL.md` с `kind`, `status` (`active | superseded | archived`), `superseded_by` и 3-слойной `## Проверка` (авто-метрики + визуальный/сенсорный осмотр + регрессия из `## Грабли`).
- Для обучения на корпусе примеров/пресетов/видео/логов используется пайплайн **Study → IR/метрики → честная матрица точности/метода → анти-паттерны → Skill** (шаблон `templates/study-report.md`).
- Доменные правила проекта хранятся в `PROJECT_RULES.md`, а не дописываются в `AGENTS.md` — так ядро никогда не упирается в лимиты инъекции (~24 КБ) и сохраняет валидный `rules_hash`.
- Опциональный бинарный режим **ALMF** (`pack`/`unpack`/`query`/`stats`/`migrate`) вынесен в [docs/ALMF_SPECIFICATION.md](docs/ALMF_SPECIFICATION.md); для повседневной работы хватает Markdown + `search` + `doctor`.

## Установка

### Claude Code

```
/plugin marketplace add timurthenix-glitch/living-wiki
/plugin install living-wiki@living-wiki
```

### Любой другой агент/IDE (Cursor, Windsurf, Cline, Antigravity, Codex, Gemini CLI, Copilot, Kiro, Junie)

1. Скопируй `AGENTS.md` в корень проекта (единое компактное ядро `v2`, ~14 КБ).
2. Создай `MEMORY.md` из `templates/MEMORY.md` (**не** копируй рабочий `MEMORY.md` из корня этого репозитория — он относится к разработке самого репо/ALMF).
3. Если инструмент не читает `AGENTS.md` сам — положи рядом соответствующий указатель (`.cursor/rules/living-wiki.md`, `.agents/rules/living-wiki.md`, `.clinerules`, `.windsurf/rules/living-wiki.md`, `.qoder/rules/living-wiki.md`, `.kiro/steering/living-wiki.md`, `.junie/guidelines.md`, `.github/copilot-instructions.md`). У Antigravity указатель включается в Settings → Rules («Always On»).
4. При желании скопируй `scripts/living_wiki_cli.py` для команд `doctor`, `check-size`, `skill-index`, `search`.

### Команды CLI

```bash
python scripts/living_wiki_cli.py doctor [--dir PATH] [--profile compact|standard|expanded] [--strict] [--json]
python scripts/living_wiki_cli.py check-size [FILE] [--profile compact|standard|expanded]
python scripts/living_wiki_cli.py skill-index [--dir PATH] [--all] [--json]
python scripts/living_wiki_cli.py search "<запрос>" [--dir PATH] [--type all|memory|rules|topic|pitfall|decision|skill] [--compact] [--limit 10]
python scripts/living_wiki_cli.py slice <файл> <строка> [--context 5] [--dir PATH] [--json]
python scripts/living_wiki_cli.py constants [--dir PATH] [--scope SCOPE] [--conflicts-only] [--export-json PATH] [--json]
python scripts/living_wiki_cli.py check-upstream [--dir PATH] [--skill caveman] [--interval-days 7] [--update] [--quiet] [--force] [--json]
python scripts/living_wiki_cli.py hash --check
python scripts/living_wiki_cli.py check-pointers
python scripts/living_wiki_cli.py check-version
python scripts/living_wiki_cli.py check-json
```

Опционально (ALMF): `pack`, `unpack`, `query`, `stats`, `migrate` — см. [docs/ALMF_SPECIFICATION.md](docs/ALMF_SPECIFICATION.md).

## Версия

Единая схема правил — **v2** (`bootstrap_version: v2` в `AGENTS.md`, `skill v2` в `skills/living-wiki/SKILL.md`). Актуальный пакет плагина — **v2.3.0** (`.claude-plugin/plugin.json` и `marketplace.json` синхронизированы). Встроен скил `skills/caveman/` (`JuliusBrussee/caveman`, Apache-2.0, `upstream.json`).

Свежесть развёрнутой копии правил определяется `rules_hash` во frontmatter `AGENTS.md` (sha256 по `AGENTS.md` без строки `rules_hash`, CRLF→LF; совпадающий `rules_hash` дублируется в `skills/living-wiki/SKILL.md` и проверяется `check-version` / `doctor`). Автоматическая перезапись `AGENTS.md` запрещена; `MEMORY.md`, `memory/`, `PROJECT_RULES.md` и `skills/` при обновлении правил не трогаются.

Старая Obsidian-схема (`wiki/`, `self/`, `[[wikilinks]]`) доступна как плагин `living-wiki-legacy-v0.1` (тег `living-wiki--v0.2.0`).

## Проверки (CI)

`.github/workflows/checks.yml` на каждый push/PR прогоняет:

- `scripts/check-rule-pointers.sh` — все 8 файлов-указателей совпадают с `templates/rule-pointer.md`;
- `scripts/check-version-sync.sh` — синхронность `AGENTS.md` (`v2`), `SKILL.md` (`skill v2`), `rules_hash`, `plugin.json` и `marketplace.json`;
- `scripts/rules-hash.sh --check` — `rules_hash` соответствует содержимому `AGENTS.md`;
- `scripts/check-json-valid.sh` — манифесты парсятся как JSON;
- `python3 -m unittest tests/test_living_wiki.py` — набор модульных и e2e-тестов ядра, CLI и ALMF-интеграции.

## Лицензия

MIT.
