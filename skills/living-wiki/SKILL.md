---
name: living-wiki
description: Use when the user asks to set up, audit, or maintain an agent memory — persistent project memory plus reusable skill files in plain markdown (MEMORY.md with short declarative facts, memory/<topic>.md cold layer, PROJECT_RULES.md for domain rules, skills/<name>/SKILL.md for repeatable procedures and reference-study pipelines). Use for a personal wiki, second brain, living memory, self-improving agent memory, learning from a reference corpus, or "remember this across sessions". Does NOT produce documentation for a codebase or a team wiki.
rules_hash: d59c1d82c9f91bb6bb9dce5f6b8902f516a398be027b35deec9e19fa6896af63
updated: 2026-12-27
status: active
kind: procedure
---

# Живая память: MEMORY.md + skills (skill v2)

Единое ядро — `AGENTS.md`, проектные регламенты — `PROJECT_RULES.md`, горячий слой — `MEMORY.md`, холодный — `memory/<тема>.md`, процедуры — `skills/<имя>/SKILL.md`. Без Obsidian, графа, `[[wikilinks]]`, `wiki/`, `raw/`, `notes/`, `brain/`.

## Когда применять

- Нужно развернуть или привести в порядок память проекта (`AGENTS.md`, `MEMORY.md`, `memory/`, `skills/`).
- Нужен аудит/ремонт переполненной или рассинхронизированной памяти (`doctor`, `check-size`, `skill-index`, `search`).
- Агент учится на корпусе референсов (пресеты, видео, `.aep`, документы, логи) и переводит находки в IR/метрики + скил.

## Шаги

### 1. Развёртывание и разделение правил
- Для быстрой установки в новый проект запусти `python <repo>/scripts/install.py <target_dir>` (ставит `AGENTS.md`, чистый `MEMORY.md` из `templates/MEMORY.md`, `scripts/living_wiki_cli.py`, `templates/`, `skills/living-wiki/`, `skills/caveman/` и указатели IDE, не затирая существующую память/правила). Затем просканируй проект (README, конфиги, структура) и заполни `MEMORY.md` реальными фактами.
- Если `MEMORY.md` нет — создай из `templates/MEMORY.md` (5 секций: «О пользователе», «Проект и стек», «Решения», «Грабли», «Открытые вопросы»). НЕ копируй рабочий `MEMORY.md` из корня репозитория living-wiki.
- Если `AGENTS.md` уже есть — сверь `rules_hash` информационно (не перезаписывай автоматически!).
- Доменные правила проекта пиши в `PROJECT_RULES.md`, НЕ в `AGENTS.md`, чтобы не ломать `rules_hash` и не упереться в лимит контекста (~24 КБ).

### 2. Запись фактов, провенанс, scope и профили
- Одна строка — один декларативный факт (`<= 200` символов), дата в скобках только для стареющих фактов `(2026-12)`, догадка — `[вывод]`.
- **Константы вместо лога (`[default]`):** на «запиши в память / запомни» НЕ сохраняй отчёт о том, что делал в этом чате («в ролике X сделали Y», `FINAL.mp4`). Выводи действующие параметры строкой `- [default] <key> = <value> [scope: <область>] (ист: …, YYYY-MM-DD)` (без `[scope]` = `global`). Отчёт конкретного выпуска — только в `memory/<релиз>.md`.
- **Propagate on Save:** меняя параметр, прогони `python scripts/living_wiki_cli.py search "<key или термин>"`, обнови или разведи через `[scope: ...]` все конфликтующие строки в `MEMORY.md`, `PROJECT_RULES.md`, `memory/`, активных `skills/` и `scripts/presets/defaults.json`, указав `(было: …)`.
- **Быстрый снимок дефолтов:** в начале профильной задачи вызывай `python scripts/living_wiki_cli.py constants [--scope ...]`; для скриптов экспортируй `constants --export-json scripts/presets/defaults.json`.
- Провенанс: факты из документов/аудитов помечай `(ист: …, YYYY-MM-DD)`. Пересказ не перебивает `(ист: …)`: расхождение идёт строкой `- ⚠ ... — уточнить` в «Открытые вопросы».
- Профили объёма (Unicode-символы без `\r`): `compact` `6000` (`5400`), `standard` `15000` (`13500`), `expanded` `50000` (`45000`). Проверка: `python scripts/living_wiki_cli.py check-size`.
- Переполнение: (1) кластер `>= 3` фактов → `memory/<тема>.md` (плоские имена, до ~15 КБ, атомарно сначала файл темы, потом указатель); (2) указатели `- Тема — memory/<тема>.md` иммунны к удалению; (3) слияние дублей/чистка устаревшего; (4) инвертированный приоритет («Проект и стек», «Решения» уезжают первыми; «Грабли» и «Открытые вопросы» остаются горячими; «О пользователе» только сливается); (5) сжатие формулировок.

### 3. Обучение на референсах (Study → IR → Skill)
1. Дедуплицируй исходники (например, SHA-256).
2. Выгрузи факты в машиночитаемый IR/метрики (`scripts/presets/*.json` или таблицы чисел), а не словесные описания.
3. Оформи `memory/<тема>.md` по `templates/study-report.md` с честной матрицей:
   - точность переноса: `Tier 1` (exact 1:1), `Tier 2` (algorithmic 1:1), `Tier 3` (replica);
   - метод проверки: `measured`, `visual/audio`, `transcript-only`, `unknown` (не выдумывай то, что не проверялось).
4. Запиши анти-паттерны и причины провалов прошлых итераций наравне с победами.
5. **Создавай отдельный скил сам (не жди просьбы «создай скил»)**, когда пользователь обучает новому самостоятельному стилю, автору, формату или движку:
   - новый стиль/автор/формат → **новый `skills/<имя-формата>/SKILL.md`** (в `description: Use when ...` впиши название стиля/автора и ключевые триггеры, чтобы он сам подхватывался в новых чатах) + `memory/<тема>.md` (аудит/метрики) + 1 строка-указатель в `MEMORY.md` + эталонный скрипт/IR в `scripts/`;
   - правка/уточнение существующего формата → обновляй существующий скил (не плоди дубль);
   - разовый факт без процедуры → только `MEMORY.md` / `memory/`.

### 4. Скилы, их эволюция и жизненный цикл
- Шаблон: `templates/skill.md`. Frontmatter: `name`, `description` (`Use when …`), `updated`, опционально `kind: procedure | registry`, `status: active | superseded | archived`, `superseded_by: <имя>`.
- Для `kind: procedure` секции: `## Когда применять`, `## Шаги`, `## Грабли`, `## Проверка`.
- Для `kind: registry` ( append-only таблицы ротации фонов/палитр/экспериментов) допустимы `## Когда применять`, `## Правила` и таблица истории (при росте выноси таблицу в `memory/<тема>-registry.md`).
- Скил `> 150` строк → выноси детали в `<имя>/details.md` со ссылкой из `SKILL.md`.
- Дописывай одной строкой после удачного прогона; подвёл дважды → перепиши `## Шаги` целиком. Устаревшие/конфликтующие скилы помечай `status: superseded` (`superseded_by:`) или `archived`.
- Индекс при `> 7` скилах: `python scripts/living_wiki_cli.py skill-index`.

### 5. Аудит ответа (с гейтом) и многоагентность
- На содержательной задаче (код, фикс, рефакторинг, обучение на корпусе, правила) проверь: новый факт? решение/грабли (+ blast radius)? повторяемая процедура? устаревшая запись/скил? На тривиальные вопросы аудит не запускается.
- Конкурентная работа: `lock acquire/release` (`MEMORY.md.lock`, TTL 15с) или `journal append/consolidate` (`memory/journal.log`).
- Прямой поиск (3 шага, без `.almf`): `python scripts/living_wiki_cli.py search "<запрос>" --compact [--type memory|rules|topic|pitfall|decision|skill]` → `slice <файл> <строка> --context 5`.
- Встроенный скил `skills/caveman/` (`JuliusBrussee/caveman`, Apache-2.0, `upstream.json`): при старте содержательной сессии тихо запускай `python scripts/living_wiki_cli.py check-upstream --quiet --update` (раз в 7 дней, оффлайн-безопасно, кэш в `.cache/`). Нет обновлений — молчи; обновился — сообщи `old→new` одной строкой.
- Опциональный бинарный режим ALMF (`pack`/`unpack`/`query`/`stats`/`migrate`): детали в `docs/ALMF_SPECIFICATION.md`.

## Грабли

- **Дописывание проектных правил в `AGENTS.md`** → ломает `rules_hash` и обрезает файл на лимитах ~24 КБ; фикс: переносить в `PROJECT_RULES.md`. *Blast radius:* проверить указатели IDE и `doctor`.
- **Замена факта с `(ист: …)` пересказом или смешение разных форматов** → тихая потеря проверенного знания; фикс: `[scope: ...]` и строка `⚠` в «Открытые вопросы».
- **Опоры только на текст/транскрипт при медиа- или UI-задачах** → пропускаются дефекты, невидимые в тексте; фикс: сенсорный шаг в `## Проверка`.
- **Запись отчёта вместо констант** → в новом чате теряются параметры (`lowpass`, `LUFS`, флаги); фикс: `[default] key = value [scope: ...]`, Propagate on Save и `constants --export-json`.
- **Windows и кириллица в путях** → относительный `check-size` или `cv2.imread` ломаются/меряют не тот файл; фикс: UTF-8, LF, `resolve_memory_path` от `cwd`, `PIL`/`pathlib`.
- **Незамеченное разрастание `MEMORY.md` / `memory/` / `skills/`** → файлы-сироты, `>15 КБ`, конфликтующие скилы; фикс: запускать `doctor` и `skill-index`.

## Проверка

1. **Авто-гейт:** `python scripts/living_wiki_cli.py doctor` (для проекта) и `hash --check` / `check-pointers` / `check-version` / `check-json` (в репо living-wiki) возвращают `0` без ошибок.
2. **Визуальный/содержательный осмотр:** открыть итоговый `MEMORY.md`, проверенный `memory/<тема>.md` или `SKILL.md` глазами и убедиться, что факты декларативны, нет `[[wikilinks]]`, а у `study`-отчёта заполнена честная матрица точности/метода.
3. **Регрессия из «Грабли»:** `AGENTS.md` не содержит проектных правил и укладывается в `< 16 КБ`, `rules_hash` в `AGENTS.md` и `skills/living-wiki/SKILL.md` совпадает, конфликтующие скилы не имеют `status: active`.
