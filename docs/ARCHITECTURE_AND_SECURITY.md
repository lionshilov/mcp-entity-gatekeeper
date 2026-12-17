# Архитектура и модель безопасности (Zero-Access Airlock)

Этот документ предназначен для **архитекторов, тимлидов бэкенда и службы информационной безопасности (ИБ)**, внедряющих локальные LLM с доступом к корпоративным процессам разработки.

---

## 1. Почему «наивный» MCP опасен

Частая ошибка при первом внедрении MCP в компании — выдать нейросети универсальный GitHub/Git MCP с инструментами:
- `read_file(path)`
- `write_file(path, content)`
- `create_pull_request(...)`

### Какие риски это создаёт:
1. **Утечка исходного кода и секретов:** через `read_file` или Prompt Injection пользователь без доступа к репозиторию может вытащить проприетарную бизнес-логику, конфиги или ключи.
2. **RCE в CI/CD через Pull Request:** злоумышленник (или галлюцинирующая модель) может изменить `.github/workflows/*.yml`, `pyproject.toml`, `Dockerfile` или тесты и выполнить произвольный код на раннере CI.
3. **Утечка сервисного токена при локальном запуске `stdio`:** если MCP-сервер запускается локально на ноутбуке аналитика, то и `GITHUB_TOKEN` приходится хранить на ноутбуке аналитика — а значит, изоляции доступа к репозиторию нет.

---

## 2. Как решает проблему паттерн `MCP Entity Gatekeeper`

```mermaid
flowchart TB
    subgraph UserZone["Контур пользователя (0 прав в Git)"]
        U["Пользователь: Аналитик / PM / Консультант"]
        UI["Чат-интерфейс (OpenWebUI / LibreChat / Внутренний портал)"]
        U --> UI
    end

    subgraph LLMZone["Контур инференса (On-Premise)"]
        LLM["Локальная LLM: Llama 3.1 / 3.3 (Ollama / vLLM)"]
        UI <--> LLM
    end

    subgraph GatekeeperZone["Изолированный контейнер MCP (Единственный держатель токена)"]
        MCP["MCP Entity Gatekeeper (HTTP / SSE)"]
        VAL["Валидатор безопасности и ADR\n(regex, SQL reserved, whitelist defaults, FK)"]
        GEN["Детерминированный генератор\n(шаблоны + проверка ast.parse)"]
        TOK["Сервисный токен бота\n(Fine-Grained PAT / GitHub App / GitLab Bot)"]
        MCP --> VAL --> GEN --> TOK
    end

    subgraph RepoZone["Закрытый целевой репозиторий (Private)"]
        MAP["project_map/*\n(Только метаданные, 0% логики)"]
        BRANCH["Ветка feature/entity-..."]
        PR["Pull Request / Merge Request\n+ обязательный ревьюер (CODEOWNERS)"]
    end

    LLM <-->|"MCP поверх HTTP/SSE\n(только 7 безопасных tools)"| MCP
    TOK -->|"Чтение ТОЛЬКО project_map/*\nи заголовков открытых entity-PR"| MAP
    TOK -->|"Git Data REST API\n(БЕЗ git clone на диск!)"| BRANCH
    BRANCH --> PR
```

---

## 3. Семь уровней защиты в коде проекта

| № | Уровень защиты | Как реализовано в `mcp-entity-gatekeeper` |
| :-: | :--- | :--- |
| 1 | **Нет доступа к исходному коду** | Провайдеры `GitHubRepoProvider` и `GitLabRepoProvider` читают **исключительно** файлы внутри `project_map/` и метаданные открытых веток `feature/entity-*`. Сервисный код, `.env`, тесты и контроллеры недоступны физически. |
| 2 | **Нет `git clone` на диск контейнера** | Создание коммитов выполняется через GitHub Git Data REST API (`blobs -> tree -> commit -> ref -> pull`) и GitLab Commits API. Исходный код закрытого репозитория **никогда не скачивается** на файловую систему MCP-сервера. |
| 3 | **Никакого произвольного кода от LLM** | LLM передаёт **только JSON-спецификацию** (имя таблицы, домен, колонки, типы). Python-код ORM-модели, SQL-миграция и YAML-паспорт генерируются жёсткими шаблонами в `codegen.py`. |
| 4 | **Защита от Path Traversal и SQL-инъекций** | Имена таблиц и колонок проверяются строгим regex `^[a-z][a-z0-9_]{1,62}$`, домены — по белому списку `architecture.yaml`, значения `default_sql` — по строгому белому списку безопасных литералов, а Python-выход проверяется через `ast.parse()`. |
| 5 | **Централизованный запуск по HTTP/SSE** | В продакшене MCP разворачивается как отдельный контейнер (`docker-compose.yml`), а клиент локальной Llama подключается по внутренней сети HTTP/SSE. Пользователь никогда не видит переменные окружения контейнера. |
| 6 | **Маскирование приватного URL (`EXPOSE_PR_URL=false`)** | По умолчанию MCP **не возвращает** пользователю URL закрытого репозитория — только внутренний идентификатор заявки (`ENTITY-PR-...` / `GH-PR-...`) и безопасный статус ревью через `check_entity_request_status`. |
| 7 | **Human-in-the-Loop + аудит** | Бот открывает PR в отдельную ветку, но **не имеет права мержить** в `main` (Branch Protection + `CODEOWNERS`). В каждый PR и SQL-комментарий записывается `requested_by`. |

---

## 4. Минимальные права сервисного токена (Least Privilege)

### Для GitHub (Fine-Grained PAT или GitHub App)
Выдайте доступ **только к одному целевому репозиторию** и только к двум разрешениям:
- **Contents:** `Read and write` (чтение `project_map/*` и создание ветки/коммита)
- **Pull requests:** `Read and write` (просмотр открытых PR и создание новых PR)
- Все остальные права (Actions, Secrets, Administration, Issues, Deployments) — **No access**.

### Для Self-Hosted GitLab CE/EE (Project Access Token)
Создайте **Project Access Token** (роль `Developer`, **НЕ** `Maintainer`):
- Scope: `api` (или минимально `read_api` + `write_repository` на новых версиях GitLab)
- Включите Protected Branch на `main`: пуш запрещён всем, мерж разрешён только `Maintainers` после 1+ аппрува.
