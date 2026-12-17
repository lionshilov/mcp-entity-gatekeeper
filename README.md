# MCP Entity Gatekeeper — Безопасное создание сущностей БД для локальных LLM (Llama) без доступа пользователя к репозиторию

[![CI](https://github.com/lionshilov/mcp-entity-gatekeeper/actions/workflows/ci.yml/badge.svg)](https://github.com/lionshilov/mcp-entity-gatekeeper/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![MCP Protocol](https://img.shields.io/badge/MCP-Model%20Context%20Protocol-green.svg)](https://modelcontextprotocol.io/)
[![Local LLM](https://img.shields.io/badge/Local%20LLM-Llama%203.1%20%2F%203.3%20%7C%20Ollama%20%7C%20vLLM-orange.svg)](#подключение-к-локальной-llama-ollama--openwebui)

Готовый русскоязычный пример архитектуры **Zero-Access MCP-шлюза** + **Карты проекта (`Project Map`)** для компаний, внедряющих локальные нейросети (**Llama 3.1 / 3.3**, **Qwen 2.5** через Ollama / vLLM / OpenWebUI).

> [!IMPORTANT]
> **Посмотрите живой пример результата прямо в этом репозитории!**  
> Откройте вкладку [**Pull requests**](https://github.com/lionshilov/mcp-entity-gatekeeper/pulls) — там находится реальный Pull Request на создание таблицы `loyalty.loyalty_accounts`, открытый автоматически нашим MCP-сервером (с ER-диаграммой, SQLAlchemy 2.0 моделью, PostgreSQL-миграцией, паспортом сущности и чеклистом ревьюера).

---

## Какую задачу решает этот проект

В корпоративном внедрении локальных LLM часто возникает задача:
- Бизнес-аналитики, продакты или смежные специалисты работают в чате с **локальной Llama** и хотят **создавать новые сущности (таблицы) в базе данных через Pull Request / Merge Request**.
- **При этом у пользователя НЕТ доступа к закрытому кодовому репозиторию** (ни прав чтения исходников, ни Git-токенов на машине, ни права пушить произвольный код).
- **Но внешняя нейросеть должна отлично понимать архитектуру, правила (ADR), существующие таблицы и актуальное «движение проекта»** (текущий спринт, какие PR сейчас уже на ревью, куда развивается схема БД).

### Решение: паттерн «Декларативный MCP-шлюз (Airlock) + Карта проекта»

```mermaid
flowchart LR
    U["Пользователь\n(0 доступа к репо)"] --> UI["Чат с локальной LLM\n(OpenWebUI / Ollama / vLLM)"]
    UI <-->|"MCP (HTTP/SSE)\n7 плоских tools"| MCP["MCP Entity Gatekeeper\n(Изолированный контейнер)"]

    subgraph MCP_CORE["Внутри изолированного шлюза"]
        direction TB
        V["Валидатор ИБ и ADR\n(regex, FK, запрет float,\nконфликты с открытыми PR)"]
        G["Детерминированный кодоген\n(ORM + SQL + YAML + ER)\nбез произвольного кода LLM"]
        V --> G
    end

    MCP --- MCP_CORE
    MCP -->|"Сервисный токен бота\nGitHub / GitLab REST API\n(БЕЗ git clone на диск!)"| REPO["Закрытый целевой репозиторий"]

    subgraph REPO_PARTS["Закрытый бэкенд"]
        MAP["project_map/*\n(Карта + Движение проекта)"]
        PR["Новый Pull Request\nfeature/entity-..."]
        CI["CI после мержа:\nобновляет Карту проекта"]
        PR -.->|"Merge (ревьюер)"| CI -.-> MAP
    end

    REPO --- REPO_PARTS
```

### Ключевые гарантии безопасности (Zero-Trust)
1. **Никакого произвольного кода от LLM:** Llama передаёт только декларативную JSON-спецификацию (имя таблицы, домен, колонки, типы, внешние ключи). SQLAlchemy-модель, SQL-миграция и паспорт сущности собираются жёсткими шаблонами с проверкой `ast.parse` и белым списком `default_sql`.
2. **Нет `git clone` закрытого кода на диск:** провайдеры `GitHubRepoProvider` и `GitLabRepoProvider` работают напрямую через REST API (GitHub Git Data API / GitLab Commits API) и читают **только** папку `project_map/` и заголовки открытых entity-PR.
3. **Скрытие приватного URL (`EXPOSE_PR_URL=false`):** в строгом режиме ИБ пользователь чата даже не видит внутренний URL закрытого репозитория — только номер заявки (`ENTITY-PR-...` / `GH-PR-...`) и статус ревью через `check_entity_request_status`.
4. **Нулевые конфликты слияния:** каждый AI-PR добавляет только 3 новых изолированных файла (`models/...`, `migrations/...`, `project_map/entities/<name>.yaml`), не трогая общие файлы реестра.

---

## Как внешняя ИИ понимает «движение проекта» без чтения кода

Вместо выдачи нейросети доступа к исходникам в целевом репозитории ведётся **Карта проекта** (пример: [`target_backend_example/`](target_backend_example/)):

| Слой Карты проекта | Файл-пример | Что даёт локальной Llama |
| :--- | :--- | :--- |
| **1. Паспорт и правила (ADR)** | [`project_map/architecture.yaml`](target_backend_example/project_map/architecture.yaml) | Стек, допустимые домены, системные поля (`id`, `created_at`, `updated_at`), запрет `float` для денег (`ADR-007`) |
| **2. Каталог сущностей БД** | [`project_map/entities/*.yaml`](target_backend_example/project_map/entities/) + [`schema_registry.json`](target_backend_example/project_map/schema_registry.json) | Все существующие таблицы, их поля и типы для корректных `foreign_key` (0 строк бизнес-логики!) |
| **3. Движение проекта (Pulse)** | [`project_map/movement.json`](target_backend_example/project_map/movement.json) + **живые открытые PR из API** | Текущий спринт, freeze-зоны, недавно влитые изменения, **открытые прямо сейчас PR** (защита от дубликатов!) и Roadmap |
| **4. Инструкции для Llama** | [`prompts/llama_system_prompt.md`](prompts/llama_system_prompt.md) | Строгий 5-шаговый алгоритм поведения модели с защитой от галлюцинаций |

Сводный автогенерируемый документ для людей и ИИ: [`target_backend_example/PROJECT_MAP.md`](target_backend_example/PROJECT_MAP.md) (пересобирается в CI скриптом [`scripts/sync_project_map.py`](scripts/sync_project_map.py)).

---

## Инструменты (Tools) и ресурсы MCP-сервера

Все инструменты спроектированы с **плоскими JSON-схемами**, чтобы стабильно работать даже на локальных моделях **Llama 3.1 8B**:

| MCP Tool | Назначение |
| :--- | :--- |
| `get_project_map()` | Возвращает Карту проекта: домены, стек, системные поля, разрешённые типы и правила ADR |
| `get_project_movement()` | Возвращает «Движение проекта»: текущий спринт, freeze-зоны, последние релизы, **открытые сейчас PR** и Roadmap |
| `list_entities(domain?)` | Каталог существующих таблиц БД (без доступа к исходному коду сервисов) |
| `get_entity_schema(entity_name)` | Детальная схема полей выбранной таблицы для построения связей (`foreign_key`) |
| `validate_and_preview_entity(...)` | Сухой прогон (Dry-Run): проверка ИБ/ADR/конфликтов + превью SQL, SQLAlchemy и Mermaid ER-диаграммы |
| `create_entity_pull_request(...)` | Создание ветки и открытие Pull Request (GitHub) / Merge Request (GitLab) / пакета (Sandbox) |
| `check_entity_request_status(request_id)` | Проверка статуса ревью заявки (`open`, `merged`, `closed`) без доступа пользователя в Git |

Дополнительно доступны **MCP Resources** (`project://map/overview`, `project://map/movement`, `project://map/entities`, `project://instructions/llama`) и **MCP Prompt** (`design_new_entity`).

---

## Быстрый старт за 60 секунд (режим песочницы, токены не нужны)

Режим `sandbox` работает сразу после клонирования и сохраняет созданные PR-пакеты в папку `.sandbox_prs/`.

```bash
git clone https://github.com/lionshilov/mcp-entity-gatekeeper.git
cd mcp-entity-gatekeeper

# 1. Создаём окружение и ставим зависимости (через uv или стандартный pip)
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux / macOS:      source .venv/bin/activate
pip install -e ".[dev]"

# 2. Запускаем интерактивную E2E-симуляцию диалога с реальным MCP-сервером (stdio)
python examples/demo_dialog_simulation.py

# 3. Запускаем автотесты
pytest -v
```

**Что покажет `examples/demo_dialog_simulation.py`:**
1. ИИ загружает Карту проекта и видит **Спринт 18** + открытый `ENTITY-PR-44` (`return_requests`).
2. ИИ пытается создать дубликат `return_requests` → шлюз блокирует с ошибкой `CONFLICT_OPEN_PR`.
3. ИИ пытается создать `loyalty_accounts` с полем баланса типа `float` → шлюз блокирует с ошибкой `ADR_007_FORBIDDEN_FLOAT`.
4. ИИ исправляет схему (`bigint` + `decimal` + FK `assigned_manager_id -> employees.id`), проходит dry-run и открывает `ENTITY-PR-101`.
5. Повторный вызов `get_project_movement()` **мгновенно** показывает `loyalty_accounts` в списке открытых PR!

---

## Подключение к локальной Llama (Ollama / OpenWebUI)

### 1. Чат в терминале с вашей локальной Ollama
```bash
ollama pull llama3.1:8b   # или llama3.3:70b / qwen2.5:14b
python examples/ollama_agent_demo.py
```

### 2. Централизованный корпоративный деплой (Docker + HTTP/SSE)
В компании **не запускайте боевой MCP через `stdio` на ноутбуке пользователя** — запускайте его централизованно в контейнере, чтобы токен бота был полностью изолирован:

```bash
cp .env.example .env
# Задайте GATEKEEPER_MODE=github (или gitlab) и сервисный токен в .env
docker compose up -d --build
```

MCP-сервер поднимется по адресу `http://localhost:8000/sse` (или `--transport streamable-http` на `/mcp`). Подробности для OpenWebUI, LibreChat и vLLM — в [`docs/LLAMA_INTEGRATION_GUIDE.md`](docs/LLAMA_INTEGRATION_GUIDE.md).

---

## Документация проекта

- [`docs/ARCHITECTURE_AND_SECURITY.md`](docs/ARCHITECTURE_AND_SECURITY.md) — Модель угроз, Zero-Access архитектура и минимальные права сервисного токена (GitHub & Self-Hosted GitLab).
- [`docs/PROJECT_MAP_SPEC.md`](docs/PROJECT_MAP_SPEC.md) — Стандарт «Карты проекта», трёхуровневое «Движение проекта» и автосинхронизация в CI без merge-конфликтов.
- [`docs/LLAMA_INTEGRATION_GUIDE.md`](docs/LLAMA_INTEGRATION_GUIDE.md) — Настройка локальных Llama 3.1 / 3.3 (Ollama, vLLM, OpenWebUI, `num_ctx`, температура).
- [`docs/PRODUCTION_CHECKLIST.md`](docs/PRODUCTION_CHECKLIST.md) — Пошаговый чеклист внедрения в компании.
- [`prompts/llama_system_prompt.md`](prompts/llama_system_prompt.md) — Готовый системный промпт для локальной модели.
- [`target_backend_example/PROJECT_MAP.md`](target_backend_example/PROJECT_MAP.md) — Живой пример собранной Карты проекта («НеоМаркет Логистика»).

---

## Структура репозитория

```text
mcp-entity-gatekeeper/
├── src/mcp_entity_gatekeeper/      # Исходный код MCP-сервера
│   ├── server.py                   # MCPServer (MCP SDK v2): 7 Tools, 4 Resources, 1 Prompt (stdio / sse / streamable-http)
│   ├── validator.py                # Валидация ИБ, ADR, FK, SQL reserved words и конфликтов с PR
│   ├── codegen.py                  # Детерминированная генерация ORM + SQL + YAML + Mermaid ER
│   └── providers/                  # Sandbox / GitHub REST API / Self-Hosted GitLab API
├── target_backend_example/         # Пример Карты проекта закрытого бэкенда
├── prompts/                        # Системный промпт для локальной Llama
├── docs/                           # Подробные инструкции по безопасности, Карте и внедрению
├── scripts/sync_project_map.py     # CI-скрипт автосборки Карты проекта
├── examples/                       # E2E-симуляция MCP и чат-агент для локальной Ollama
└── tests/                          # Автотесты валидатора, кодогенерации и MCP-протокола
```
