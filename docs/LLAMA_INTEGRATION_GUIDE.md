# Практический гайд по интеграции с локальными Llama (Ollama, vLLM, OpenWebUI)

Локальные open-source модели (**Llama 3.1 8B / 70B**, **Llama 3.3 70B**, **Qwen 2.5 14B / 32B / 72B**) ведут себя иначе, чем облачные гиганты: они более чувствительны к сложности JSON-схем инструментов, температуре и размеру контекста. Этот MCP-сервер спроектирован специально с учётом особенностей локальных Llama.

---

## 1. Почему этот MCP хорошо работает даже на локальной Llama 3.1 8B

1. **Плоские схемы аргументов (`Flat Tool Schemas`):** вместо глубоких вложенных объектов (`foreign_key: { table: ..., column: ..., on_delete: ... }`) используется простая строка `"foreign_key": "employees.id"`. Это резко снижает число ошибок tool-calling на 8B–14B моделях.
2. **Дублирование Resources через Tools:** многие локальные клиенты (Ollama API, простые OpenAI-compatible агенты) умеют вызывать **MCP Tools**, но ещё не поддерживают чтение **MCP Resources**. Поэтому вся Карта проекта и Движение доступны как через `resources` (`project://map/...`), так и через обычные `tools` (`get_project_map`, `get_project_movement`, `list_entities`).
3. **Дружелюбные ошибки валидации с подсказками:** если Llama попыталась передать `field_type: "float"` или забыла убрать системный `id`, сервер не падает с непонятным traceback, а возвращает чёткий JSON с `code`, `message` и `suggestion` на русском — локальная модель почти всегда исправляет схему со второй попытки сама!

---

## 2. Рекомендуемые параметры локальной модели

| Параметр | Рекомендация для Llama 3.1 8B | Рекомендация для Llama 3.3 70B / Qwen 2.5 32B+ |
| :--- | :--- | :--- |
| `temperature` | `0.1` (минимум галлюцинаций в JSON tool calls) | `0.1 — 0.2` |
| `num_ctx` (окно контекста) | `16384` (по умолчанию в Ollama часто `2048`/`4096` — этого мало!) | `16384 — 32768` |
| Квантизация | Не ниже `Q4_K_M` (лучше `Q8_0`) | `Q4_K_M` или `FP8` |
| Системный промпт | Обязательно загрузить [`prompts/llama_system_prompt.md`](../prompts/llama_system_prompt.md) | Обязательно загрузить [`prompts/llama_system_prompt.md`](../prompts/llama_system_prompt.md) |

> [!TIP]
> **Важно про Ollama:** стандартный контекст `num_ctx = 4096` в Ollama часто обрезает длинный список инструментов + Карту проекта. В нашем примере [`examples/ollama_agent_demo.py`](../examples/ollama_agent_demo.py) уже передаётся `num_ctx: 16384` и `temperature: 0.1`.

---

## 3. Вариант А: Быстрый тест в терминале с локальной Ollama

1. Убедитесь, что Ollama запущена и скачана модель с поддержкой tools:
   ```bash
   ollama pull llama3.1:8b
   # или для более высокого качества русского и проектирования:
   # ollama pull llama3.3:70b
   # ollama pull qwen2.5:14b
   ```
2. Запустите готовый CLI-чат из этого репозитория:
   ```bash
   python examples/ollama_agent_demo.py
   ```
   (По умолчанию используется `OLLAMA_MODEL=llama3.1:8b` и `OLLAMA_URL=http://localhost:11434`).
3. Попробуйте написать модели на русском:
   - *«Что сейчас происходит в проекте и какие таблицы уже есть?»*
   - *«Создай таблицу для заявок на возврат `return_requests`»* *(проверите, как Llama поймает конфликт с открытым PR #44!)*
   - *«Создай сущность бонусных счетов в домене лояльности с балансом, уровнем и ссылкой на ответственного менеджера»*

---

## 4. Вариант Б: Подключение в корпоративном OpenWebUI / LibreChat (через HTTP/SSE)

В компании MCP-сервер должен работать **централизованно** в отдельном контейнере:

```bash
# Запуск централизованного MCP-сервера по SSE (или через docker-compose up -d)
mcp-entity-gatekeeper --transport sse --host 0.0.0.0 --port 8000
```

Далее в настройках MCP-серверов вашего корпоративного UI (OpenWebUI / LibreChat / vLLM Agent Gateway):
- **Transport:** `SSE` (или `Streamable HTTP`, если запустить с `--transport streamable-http`)
- **URL:** `http://mcp-gatekeeper.internal:8000/sse` (или `/mcp` для `streamable-http`)
- **System Prompt модели:** вставьте текст из [`prompts/llama_system_prompt.md`](../prompts/llama_system_prompt.md)

---

## 5. Вариант В: Подключение к Continue.dev / Cursor / Claude Desktop (для локальной разработки)

Пример конфигурации `stdio` для локальной песочницы разработчика:

```json
{
  "mcpServers": {
    "entity-gatekeeper": {
      "command": "mcp-entity-gatekeeper",
      "args": ["--transport", "stdio"],
      "env": {
        "GATEKEEPER_MODE": "sandbox",
        "EXPOSE_PR_URL": "false"
      }
    }
  }
}
```
