"""Строгие Pydantic-схемы спецификации сущностей БД, оптимизированные под локальные Llama."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ALLOWED_FIELD_TYPES: tuple[str, ...] = (
    "uuid",
    "string",
    "text",
    "integer",
    "bigint",
    "decimal",
    "boolean",
    "date",
    "timestamptz",
    "jsonb",
)


class FieldSpec(BaseModel):
    """Описание одного бизнес-поля (колонки) новой сущности БД.

    Схема намеренно плоская, чтобы локальные модели (Llama 3.1/3.3 8B–70B)
    формировали аргументы tool-call без ошибок вложенных $ref.
    """

    name: str = Field(
        ...,
        description="Имя колонки в snake_case на английском (НЕ указывайте системные id, created_at, updated_at).",
    )
    field_type: str = Field(
        ...,
        description=(
            "Тип поля. Допустимы: uuid, string, text, integer, bigint, decimal, "
            "boolean, date, timestamptz, jsonb. Тип float запрещён (ADR-007)."
        ),
    )
    description: str = Field(
        ...,
        description="Бизнес-описание поля на русском языке (попадёт в COMMENT ON COLUMN и Карту проекта).",
    )
    nullable: bool = Field(default=False, description="Разрешено ли значение NULL (по умолчанию false).")
    unique: bool = Field(default=False, description="Добавить ли ограничение UNIQUE (по умолчанию false).")
    indexed: bool = Field(default=False, description="Создать ли B-Tree индекс по колонке (по умолчанию false).")
    max_length: int | None = Field(
        default=None,
        description="Максимальная длина для типа string (1..2000, по умолчанию 255).",
    )
    default_sql: str | None = Field(
        default=None,
        description="Безопасное значение по умолчанию: true, false, 0, 0.00, NOW(), CURRENT_DATE или 'status_slug'.",
    )
    foreign_key: str | None = Field(
        default=None,
        description="Внешний ключ в формате 'table_name.id', например 'employees.id' или 'warehouses.id'.",
    )


class EntityDraftSpec(BaseModel):
    """Декларативная заявка на создание новой сущности (таблицы) БД."""

    entity_name: str = Field(
        ...,
        description="Имя таблицы в английском snake_case во множественном числе (например, loyalty_accounts).",
    )
    domain: str = Field(
        ...,
        description="Код домена из Карты проекта: users, catalog, warehouse, orders, loyalty, logistics.",
    )
    title_ru: str = Field(
        ...,
        description="Понятное название сущности на русском языке (например, 'Бонусные счета клиентов').",
    )
    description_ru: str = Field(
        ...,
        description="Подробное бизнес-назначение сущности и сценарий её использования.",
    )
    fields: list[FieldSpec] = Field(
        ...,
        min_length=1,
        max_length=40,
        description="Список бизнес-полей таблицы (системные id, created_at, updated_at добавляются автоматически).",
    )
    requested_by: str = Field(
        default="ai-assistant-user",
        description="Роль или имя инициатора запроса для аудита в Pull Request.",
    )
    business_justification: str = Field(
        default="",
        description="Бизнес-обоснование в контексте текущего спринта / движения проекта.",
    )


class ValidationIssue(BaseModel):
    """Ошибка или предупреждение архитектурного/ИБ-валидатора."""

    code: str
    severity: Literal["error", "warning"]
    field: str | None = None
    message: str
    suggestion: str


class ValidationResult(BaseModel):
    """Результат сухого прогона (dry-run) черновика сущности."""

    is_valid: bool
    errors_count: int
    warnings_count: int
    issues: list[ValidationIssue]
    mermaid_er: str = ""
    sql_preview: str = ""
    orm_preview: str = ""
    next_step_ru: str = ""


class PullRequestResult(BaseModel):
    """Безопасный ответ пользователю после создания Pull Request / Merge Request."""

    request_id: str
    status: str
    branch_name: str
    entity_name: str
    domain: str
    created_files: list[str]
    pr_url: str | None = None
    url_hidden_by_policy: bool = False
    warnings: list[ValidationIssue] = Field(default_factory=list)
    message_ru: str


class ProjectState(BaseModel):
    """Агрегированное безопасное состояние проекта (Карта + Движение + живые открытые PR)."""

    architecture: dict[str, Any]
    entities: dict[str, dict[str, Any]]
    movement: dict[str, Any]
    open_prs: list[dict[str, Any]]
