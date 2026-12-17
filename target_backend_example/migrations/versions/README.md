# Миграции базы данных (`migrations/versions/`)

В эту директорию MCP-сервер `mcp-entity-gatekeeper` помещает сгенерированные транзакционные SQL-миграции PostgreSQL (`<timestamp>_create_<entity_name>.sql`) в рамках Pull Request.

Каждая миграция включает:
- `BEGIN; ... COMMIT;`
- Системные поля аудита (`id`, `created_at`, `updated_at`) согласно `ADR-004`
- Внешние ключи (`REFERENCES ...`) и индексы
- Русские бизнес-комментарии `COMMENT ON TABLE` / `COMMENT ON COLUMN` согласно `ADR-011`
- Инструкцию отката (`-- DOWNGRADE: DROP TABLE IF EXISTS ...;`)
