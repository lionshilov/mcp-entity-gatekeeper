"""Детерминированная кодогенерация артефактов PR (SQLAlchemy 2.0, PostgreSQL SQL, YAML-паспорт, Mermaid ER).

Принцип безопасности Zero-Trust:
Локальная LLM НЕ передаёт произвольный Python/SQL код. Все файлы собираются
детерминированными шаблонами из провалидированной декларативной спецификации,
а сгенерированный Python-код проверяется через `ast.parse`.
"""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from typing import Any

import yaml

from mcp_entity_gatekeeper.models import EntityDraftSpec, FieldSpec, ValidationIssue


def _to_pascal_case(snake_name: str) -> str:
    parts = [part for part in snake_name.split("_") if part]
    if not parts:
        return "EntityModel"
    # Простая нормализация множественного числа для имени ORM-класса
    last = parts[-1]
    if last.endswith("ies") and len(last) > 3:
        parts[-1] = last[:-3] + "y"
    elif last.endswith("s") and not last.endswith("ss") and len(last) > 2:
        parts[-1] = last[:-1]
    return "".join(part.capitalize() for part in parts)


def _escape_sql_comment(text: str) -> str:
    cleaned = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    return cleaned.replace("'", "''")


def _sql_type_for_field(field: FieldSpec) -> str:
    ftype = field.field_type.strip().lower()
    if ftype == "uuid":
        return "UUID"
    if ftype == "string":
        length = field.max_length or 255
        return f"VARCHAR({length})"
    if ftype == "text":
        return "TEXT"
    if ftype == "integer":
        return "INTEGER"
    if ftype == "bigint":
        return "BIGINT"
    if ftype == "decimal":
        return "NUMERIC(14, 2)"
    if ftype == "boolean":
        return "BOOLEAN"
    if ftype == "date":
        return "DATE"
    if ftype == "timestamptz":
        return "TIMESTAMPTZ"
    if ftype == "jsonb":
        return "JSONB"
    raise ValueError(f"Неподдерживаемый тип поля для SQL: {field.field_type}")


def _sqlalchemy_types_for_field(field: FieldSpec) -> tuple[str, str, set[str]]:
    """Возвращает (python_type_annotation, sa_column_type_expr, extra_imports)."""
    ftype = field.field_type.strip().lower()
    if ftype == "uuid":
        return ("uuid.UUID", "PGUUID(as_uuid=True)", set())
    if ftype == "string":
        length = field.max_length or 255
        return ("str", f"String({length})", {"String"})
    if ftype == "text":
        return ("str", "Text", {"Text"})
    if ftype == "integer":
        return ("int", "Integer", {"Integer"})
    if ftype == "bigint":
        return ("int", "BigInteger", {"BigInteger"})
    if ftype == "decimal":
        return ("Decimal", "Numeric(14, 2)", {"Numeric", "Decimal"})
    if ftype == "boolean":
        return ("bool", "Boolean", {"Boolean"})
    if ftype == "date":
        return ("datetime.date", "Date", {"Date"})
    if ftype == "timestamptz":
        return ("datetime.datetime", "DateTime(timezone=True)", set())
    if ftype == "jsonb":
        return ("dict[str, Any]", "JSONB", {"JSONB", "Any"})
    raise ValueError(f"Неподдерживаемый тип поля для SQLAlchemy: {field.field_type}")


def render_sqlalchemy_model(spec: EntityDraftSpec) -> str:
    """Генерирует валидную модель SQLAlchemy 2.0 и проверяет синтаксис через ast.parse."""
    class_name = _to_pascal_case(spec.entity_name)

    sa_imports: set[str] = {"DateTime", "func"}
    pg_imports: set[str] = {"UUID as PGUUID"}
    need_decimal = False
    need_any = False
    need_fk = False
    need_text_default = False

    field_lines: list[str] = []

    for field in spec.fields:
        py_type, sa_expr, extras = _sqlalchemy_types_for_field(field)
        for item in extras:
            if item == "Decimal":
                need_decimal = True
            elif item == "Any":
                need_any = True
            elif item == "JSONB":
                pg_imports.add("JSONB")
            else:
                sa_imports.add(item)

        ann_type = f"{py_type} | None" if field.nullable else py_type
        col_args: list[str] = [sa_expr]

        if field.foreign_key:
            need_fk = True
            col_args.append(f"ForeignKey({field.foreign_key!r}, ondelete='RESTRICT')")

        col_args.append(f"nullable={field.nullable!r}")
        if field.unique:
            col_args.append("unique=True")
        if field.indexed or field.foreign_key:
            col_args.append("index=True")
        if field.default_sql:
            need_text_default = True
            col_args.append(f"server_default=text({field.default_sql.strip()!r})")

        col_args.append(f"comment={field.description.strip()!r}")
        field_lines.append(
            f"    {field.name}: Mapped[{ann_type}] = mapped_column(\n"
            + "".join(f"        {arg},\n" for arg in col_args)
            + "    )"
        )

    if need_fk:
        sa_imports.add("ForeignKey")
    if need_text_default:
        sa_imports.add("text")

    lines: list[str] = [
        f'"""SQLAlchemy 2.0 модель сущности `{spec.domain}.{spec.entity_name}` ({spec.title_ru}).',
        "",
        "Сгенерировано детерминированным генератором MCP Entity Gatekeeper.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "import datetime",
        "import uuid",
    ]
    if need_decimal:
        lines.append("from decimal import Decimal")
    if need_any:
        lines.append("from typing import Any")

    lines.extend(
        [
            "",
            f"from sqlalchemy import {', '.join(sorted(sa_imports))}",
            f"from sqlalchemy.dialects.postgresql import {', '.join(sorted(pg_imports))}",
            "from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column",
            "",
            "",
            "class Base(DeclarativeBase):",
            '    """Базовый класс ORM (в реальном проекте импортируется из `src.db.base`)."""',
            "",
            "",
            f"class {class_name}(Base):",
            f"    {spec.description_ru.strip()!r}",
            "",
            f"    __tablename__ = {spec.entity_name!r}",
            "    __table_args__ = {",
            f"        'comment': {spec.title_ru.strip()!r},",
            "    }",
            "",
            "    # Системные поля аудита (ADR-004)",
            "    id: Mapped[uuid.UUID] = mapped_column(",
            "        PGUUID(as_uuid=True),",
            "        primary_key=True,",
            "        default=uuid.uuid4,",
            "        comment='Уникальный системный идентификатор записи',",
            "    )",
            "",
            "    # Бизнес-поля сущности",
        ]
    )
    lines.extend(field_lines)
    lines.extend(
        [
            "",
            "    created_at: Mapped[datetime.datetime] = mapped_column(",
            "        DateTime(timezone=True),",
            "        nullable=False,",
            "        server_default=func.now(),",
            "        comment='Время создания записи (UTC)',",
            "    )",
            "    updated_at: Mapped[datetime.datetime] = mapped_column(",
            "        DateTime(timezone=True),",
            "        nullable=False,",
            "        server_default=func.now(),",
            "        onupdate=func.now(),",
            "        comment='Время последнего обновления записи (UTC)',",
            "    )",
            "",
        ]
    )

    code = "\n".join(lines)
    # Внутренняя гарантия безопасности и корректности синтаксиса
    ast.parse(code)
    return code


def render_sql_migration(spec: EntityDraftSpec, revision_id: str) -> str:
    """Генерирует транзакционную SQL-миграцию PostgreSQL."""
    table = spec.entity_name
    col_defs: list[str] = [
        "    id UUID PRIMARY KEY DEFAULT gen_random_uuid()",
    ]
    index_stmts: list[str] = []
    comment_stmts: list[str] = [
        f"COMMENT ON TABLE {table} IS '{_escape_sql_comment(spec.title_ru + ' — ' + spec.description_ru)}';",
        f"COMMENT ON COLUMN {table}.id IS 'Уникальный системный идентификатор записи (ADR-004)';",
    ]

    for field in spec.fields:
        sql_type = _sql_type_for_field(field)
        parts = [f"    {field.name} {sql_type}"]
        if not field.nullable:
            parts.append("NOT NULL")
        if field.unique:
            parts.append("UNIQUE")
        if field.default_sql:
            parts.append(f"DEFAULT {field.default_sql.strip()}")
        if field.foreign_key:
            target_table, target_col = field.foreign_key.strip().split(".", 1)
            parts.append(f"REFERENCES {target_table}({target_col}) ON DELETE RESTRICT")
        col_defs.append(" ".join(parts))

        if (field.indexed or field.foreign_key) and not field.unique:
            index_stmts.append(f"CREATE INDEX idx_{table}_{field.name} ON {table} ({field.name});")

        comment_stmts.append(
            f"COMMENT ON COLUMN {table}.{field.name} IS '{_escape_sql_comment(field.description)}';"
        )

    col_defs.append("    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()")
    col_defs.append("    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()")
    comment_stmts.append(f"COMMENT ON COLUMN {table}.created_at IS 'Время создания записи (UTC)';")
    comment_stmts.append(f"COMMENT ON COLUMN {table}.updated_at IS 'Время последнего обновления записи (UTC)';")

    lines: list[str] = [
        f"-- Revision: {revision_id}",
        f"-- Domain: {spec.domain}",
        f"-- Entity: {table} ({spec.title_ru})",
        f"-- Requested-By: {spec.requested_by}",
        "-- Generated-By: MCP Entity Gatekeeper (deterministic SQL template)",
        f"-- DOWNGRADE: DROP TABLE IF EXISTS {table};",
        "",
        "BEGIN;",
        "",
        f"CREATE TABLE {table} (",
        ",\n".join(col_defs),
        ");",
        "",
    ]

    if index_stmts:
        lines.extend(index_stmts)
        lines.append("")

    lines.extend(comment_stmts)
    lines.extend(["", "COMMIT;", ""])
    return "\n".join(lines)


def render_entity_passport_yaml(spec: EntityDraftSpec) -> str:
    """Генерирует изолированный YAML-паспорт сущности для автоматического обновления Карты проекта."""
    payload: dict[str, Any] = {
        "entity_name": spec.entity_name,
        "domain": spec.domain,
        "status": "active",
        "title_ru": spec.title_ru.strip(),
        "description_ru": spec.description_ru.strip(),
        "fields": [],
    }
    for field in spec.fields:
        entry: dict[str, Any] = {
            "name": field.name,
            "field_type": field.field_type.strip().lower(),
        }
        if field.max_length is not None and entry["field_type"] == "string":
            entry["max_length"] = field.max_length
        entry["nullable"] = field.nullable
        if field.unique:
            entry["unique"] = True
        if field.indexed or field.foreign_key:
            entry["indexed"] = True
        if field.default_sql:
            entry["default_sql"] = field.default_sql.strip()
        if field.foreign_key:
            entry["foreign_key"] = field.foreign_key.strip()
        entry["description"] = field.description.strip()
        payload["fields"].append(entry)

    return yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=100)


def render_mermaid_er(spec: EntityDraftSpec, existing_entities: dict[str, dict[str, Any]]) -> str:
    """Строит Mermaid ER-диаграмму для новой сущности и всех связанных с ней таблиц."""
    lines: list[str] = ["erDiagram", f"    {spec.entity_name} {{", "        uuid id PK"]
    for field in spec.fields:
        marker = " FK" if field.foreign_key else (" UK" if field.unique else "")
        lines.append(f"        {field.field_type.strip().lower()} {field.name}{marker}")
    lines.append("        timestamptz created_at")
    lines.append("        timestamptz updated_at")
    lines.append("    }")

    referenced_tables: list[tuple[str, str]] = []
    seen_targets: set[str] = set()
    for field in spec.fields:
        if field.foreign_key and "." in field.foreign_key:
            target = field.foreign_key.split(".", 1)[0]
            referenced_tables.append((target, field.name))
            if target != spec.entity_name and target not in seen_targets:
                seen_targets.add(target)
                target_meta = existing_entities.get(target, {})
                lines.append(f"    {target} {{")
                lines.append("        uuid id PK")
                for tf in target_meta.get("fields", [])[:4]:
                    lines.append(f"        {tf.get('field_type', 'string')} {tf.get('name', 'col')}")
                lines.append("    }")

    for target, field_name in referenced_tables:
        lines.append(f'    {target} ||--o{{ {spec.entity_name} : "{field_name}"')

    return "\n".join(lines)


def build_pr_artifacts(
    spec: EntityDraftSpec,
    base_path: str = "",
    timestamp_slug: str | None = None,
) -> dict[str, str]:
    """Собирает словарь `{relative_repo_path: content}` из 3 изолированных файлов PR."""
    ts = timestamp_slug or datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    prefix = f"{base_path.strip('/')}/" if base_path.strip("/") else ""

    model_path = f"{prefix}src/db/models/{spec.domain}/{spec.entity_name}.py"
    migration_path = f"{prefix}migrations/versions/{ts}_create_{spec.entity_name}.sql"
    passport_path = f"{prefix}project_map/entities/{spec.entity_name}.yaml"

    return {
        model_path: render_sqlalchemy_model(spec),
        migration_path: render_sql_migration(spec, revision_id=ts),
        passport_path: render_entity_passport_yaml(spec),
    }


def render_pr_body(
    spec: EntityDraftSpec,
    files: dict[str, str],
    mermaid_er: str,
    warnings: list[ValidationIssue],
) -> str:
    """Формирует красивое и понятное русское описание Pull Request для команды бэкенда."""
    lines: list[str] = [
        f"## Новая сущность БД: `{spec.domain}.{spec.entity_name}` ({spec.title_ru})",
        "",
        "> Этот Pull Request сформирован автоматически через **MCP Entity Gatekeeper** по декларативной спецификации.",
        "> Инициатор запроса не имеет прямого доступа к репозиторию; весь код сгенерирован детерминированными шаблонами и прошёл проверки безопасности и ADR.",
        "",
        "### Бизнес-контекст",
        "",
        f"- **Домен:** `{spec.domain}`",
        f"- **Таблица:** `{spec.entity_name}`",
        f"- **Инициатор (аудит):** {spec.requested_by}",
        f"- **Назначение:** {spec.description_ru.strip()}",
    ]
    if spec.business_justification.strip():
        lines.append(f"- **Связь с движением проекта:** {spec.business_justification.strip()}")

    lines.extend(
        [
            "",
            "### ER-диаграмма и связи",
            "",
            "```mermaid",
            mermaid_er,
            "```",
            "",
            "### Спецификация полей",
            "",
            "| Колонка | Тип | Nullable | Unique / Index | Внешний ключ (FK) | Описание |",
            "| :--- | :--- | :---: | :---: | :--- | :--- |",
            "| `id` | `uuid` | нет | `PK` | — | Системный идентификатор (ADR-004) |",
        ]
    )
    for field in spec.fields:
        flags: list[str] = []
        if field.unique:
            flags.append("UNIQUE")
        if field.indexed or field.foreign_key:
            flags.append("INDEX")
        flags_str = ", ".join(flags) if flags else "—"
        fk_str = f"`{field.foreign_key}`" if field.foreign_key else "—"
        type_str = f"`string({field.max_length or 255})`" if field.field_type == "string" else f"`{field.field_type}`"
        lines.append(
            f"| `{field.name}` | {type_str} | {'да' if field.nullable else 'нет'} | "
            f"{flags_str} | {fk_str} | {field.description.strip()} |"
        )
    lines.extend(
        [
            "| `created_at` | `timestamptz` | нет | `DEFAULT NOW()` | — | Время создания записи (UTC) |",
            "| `updated_at` | `timestamptz` | нет | `DEFAULT NOW()` | — | Время последнего обновления (UTC) |",
            "",
            "### Созданные файлы (0 конфликтов с параллельными PR)",
            "",
        ]
    )
    for path in files:
        lines.append(f"- `{path}`")

    if warnings:
        lines.extend(["", "### Предупреждения валидатора (на внимание ревьюера)", ""])
        for warn in warnings:
            lines.append(f"- **`{warn.code}`** (`{warn.field}`): {warn.message} — _{warn.suggestion}_")

    lines.extend(
        [
            "",
            "### Чеклист ревьюера (Backend / DBA)",
            "",
            "- [ ] Имя таблицы и колонок соответствуют доменной модели (`ADR-001`)",
            "- [ ] Типы денежных/числовых полей и индексы проверены (`ADR-007`)",
            "- [ ] Внешние ключи и политика `ON DELETE RESTRICT` согласованы",
            "- [ ] После мержа в `main` CI автоматически пересоберёт `schema_registry.json` и `PROJECT_MAP.md`",
            "",
        ]
    )
    return "\n".join(lines)
