"""Валидатор архитектуры, безопасности (Zero-Trust) и правил ADR для черновиков сущностей БД."""

from __future__ import annotations

import re
from typing import Any

from mcp_entity_gatekeeper.models import ALLOWED_FIELD_TYPES, EntityDraftSpec, ValidationIssue

IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
FK_RE = re.compile(r"^([a-z][a-z0-9_]{1,62})\.id$")
SAFE_NUMERIC_DEFAULT_RE = re.compile(r"^-?\d+(\.\d+)?$")
SAFE_STRING_DEFAULT_RE = re.compile(r"^'[a-zA-Z0-9_-]{1,32}'$")

SQL_RESERVED_WORDS: frozenset[str] = frozenset(
    {
        "select",
        "table",
        "user",
        "order",
        "group",
        "index",
        "primary",
        "foreign",
        "where",
        "from",
        "grant",
        "drop",
        "alter",
        "create",
        "references",
        "default",
        "check",
        "constraint",
        "column",
        "insert",
        "update",
        "delete",
        "values",
        "schema",
        "database",
        "trigger",
        "view",
    }
)

SYSTEM_AUDIT_FIELDS: frozenset[str] = frozenset({"id", "created_at", "updated_at"})

FORBIDDEN_FLOAT_TYPES: frozenset[str] = frozenset(
    {"float", "float4", "float8", "double", "double precision", "real"}
)

MONEY_TOKENS: tuple[str, ...] = (
    "price",
    "amount",
    "balance",
    "cost",
    "sum",
    "total",
    "fee",
    "payout",
    "refund",
    "discount",
)

SAFE_KEYWORD_DEFAULTS: frozenset[str] = frozenset({"true", "false", "NOW()", "CURRENT_DATE"})


def _is_safe_default_sql(default_sql: str) -> bool:
    candidate = default_sql.strip()
    if candidate in SAFE_KEYWORD_DEFAULTS:
        return True
    if SAFE_NUMERIC_DEFAULT_RE.fullmatch(candidate):
        return True
    if SAFE_STRING_DEFAULT_RE.fullmatch(candidate):
        return True
    return False


def _looks_like_money_field(field_name: str) -> bool:
    parts = set(field_name.split("_"))
    return any(token in parts or field_name.endswith(f"_{token}") for token in MONEY_TOKENS)


def validate_entity_spec(
    spec: EntityDraftSpec,
    architecture: dict[str, Any],
    existing_entities: dict[str, dict[str, Any]],
    open_prs: list[dict[str, Any]],
) -> list[ValidationIssue]:
    """Проверяет декларативную спецификацию сущности на безопасность, ADR и конфликты с движением проекта."""
    issues: list[ValidationIssue] = []

    # 1. Имя таблицы: строгий snake_case, защита от path traversal и SQL reserved words
    entity_name = spec.entity_name.strip()
    if not IDENTIFIER_RE.fullmatch(entity_name):
        issues.append(
            ValidationIssue(
                code="INVALID_ENTITY_NAME",
                severity="error",
                field="entity_name",
                message=f"Недопустимое имя таблицы '{spec.entity_name}'.",
                suggestion=(
                    "Используйте только строчные латинские буквы, цифры и '_' (2–63 символа, "
                    "начинается с буквы), например: loyalty_accounts."
                ),
            )
        )
    elif entity_name in SQL_RESERVED_WORDS:
        issues.append(
            ValidationIssue(
                code="SQL_RESERVED_ENTITY_NAME",
                severity="error",
                field="entity_name",
                message=f"Имя таблицы '{entity_name}' является зарезервированным словом SQL.",
                suggestion=f"Добавьте доменный префикс, например: '{spec.domain}_{entity_name}s'.",
            )
        )
    elif not entity_name.endswith("s"):
        issues.append(
            ValidationIssue(
                code="ADR_001_PLURAL_RECOMMENDED",
                severity="warning",
                field="entity_name",
                message=f"Имя таблицы '{entity_name}' выглядит как единственное число (ADR-001).",
                suggestion=f"По конвенции проекта таблицы называют во множественном числе (например, '{entity_name}s').",
            )
        )

    # 2. Проверка допустимости домена по белому списку Карты проекта
    allowed_domains = architecture.get("allowed_domains", {})
    if spec.domain not in allowed_domains:
        issues.append(
            ValidationIssue(
                code="INVALID_DOMAIN",
                severity="error",
                field="domain",
                message=f"Домен '{spec.domain}' отсутствует в Карте проекта.",
                suggestion=f"Выберите один из разрешённых доменов: {', '.join(allowed_domains.keys())}.",
            )
        )

    # 3. Обязательные бизнес-описания (ADR-011)
    if len(spec.title_ru.strip()) < 3:
        issues.append(
            ValidationIssue(
                code="ADR_011_EMPTY_TITLE",
                severity="error",
                field="title_ru",
                message="Слишком короткое русское название сущности (ADR-011).",
                suggestion="Укажите понятное название на русском (например, 'Бонусные счета клиентов').",
            )
        )
    if len(spec.description_ru.strip()) < 10:
        issues.append(
            ValidationIssue(
                code="ADR_011_EMPTY_DESCRIPTION",
                severity="error",
                field="description_ru",
                message="Слишком короткое бизнес-описание сущности (ADR-011).",
                suggestion="Опишите назначение таблицы минимум в одном полном предложении на русском языке.",
            )
        )

    # 4. Проверка дубликата в существующей схеме БД
    if entity_name in existing_entities:
        existing = existing_entities[entity_name]
        issues.append(
            ValidationIssue(
                code="DUPLICATE_EXISTING_ENTITY",
                severity="error",
                field="entity_name",
                message=(
                    f"Сущность '{entity_name}' уже существует в БД "
                    f"(домен '{existing.get('domain')}', {existing.get('title_ru')})."
                ),
                suggestion="Используйте существующую таблицу через foreign_key или выберите другое имя сущности.",
            )
        )

    # 5. Проверка конфликта с открытыми PR («Движение проекта»)
    open_pr_by_entity = {
        str(pr.get("entity_name", "")).strip(): pr
        for pr in open_prs
        if pr.get("entity_name")
    }
    if entity_name in open_pr_by_entity:
        pr = open_pr_by_entity[entity_name]
        issues.append(
            ValidationIssue(
                code="CONFLICT_OPEN_PR",
                severity="error",
                field="entity_name",
                message=(
                    f"Конфликт с текущим движением проекта: сущность '{entity_name}' уже создаётся "
                    f"в открытой заявке {pr.get('request_id')} (статус: {pr.get('status')}, "
                    f"описание: {pr.get('summary')})."
                ),
                suggestion=(
                    "Не создавайте дублирующий PR. Сообщите пользователю о существующей заявке "
                    "или согласуйте другое имя таблицы."
                ),
            )
        )

    # 6. Проверка полей
    seen_fields: set[str] = set()
    for field in spec.fields:
        fname = field.name.strip()
        ftype = field.field_type.strip().lower()

        if fname in SYSTEM_AUDIT_FIELDS:
            issues.append(
                ValidationIssue(
                    code="SYSTEM_FIELD_RESERVED",
                    severity="error",
                    field=fname,
                    message=f"Системное поле '{fname}' нельзя объявлять вручную (ADR-004).",
                    suggestion="Удалите это поле из списка — id, created_at и updated_at добавляются генератором автоматически.",
                )
            )
            continue

        if not IDENTIFIER_RE.fullmatch(fname):
            issues.append(
                ValidationIssue(
                    code="INVALID_FIELD_NAME",
                    severity="error",
                    field=fname,
                    message=f"Недопустимое имя колонки '{field.name}'.",
                    suggestion="Используйте строгий английский snake_case (буквы a-z, цифры 0-9, '_').",
                )
            )
        elif fname in SQL_RESERVED_WORDS:
            issues.append(
                ValidationIssue(
                    code="SQL_RESERVED_FIELD_NAME",
                    severity="error",
                    field=fname,
                    message=f"Имя колонки '{fname}' является зарезервированным словом SQL.",
                    suggestion=f"Переименуйте колонку, например в '{fname}_value' или '{fname}_code'.",
                )
            )

        if fname in seen_fields:
            issues.append(
                ValidationIssue(
                    code="DUPLICATE_FIELD_NAME",
                    severity="error",
                    field=fname,
                    message=f"Колонка '{fname}' указана более одного раза.",
                    suggestion="Удалите дублирующееся описание поля.",
                )
            )
        seen_fields.add(fname)

        if len(field.description.strip()) < 3:
            issues.append(
                ValidationIssue(
                    code="ADR_011_EMPTY_FIELD_DESCRIPTION",
                    severity="error",
                    field=fname,
                    message=f"У колонки '{fname}' отсутствует бизнес-описание на русском (ADR-011).",
                    suggestion="Добавьте краткое понятное описание поля на русском языке.",
                )
            )

        # Проверка типа и явный перехват float/double (ADR-007)
        if ftype in FORBIDDEN_FLOAT_TYPES:
            issues.append(
                ValidationIssue(
                    code="ADR_007_FORBIDDEN_FLOAT",
                    severity="error",
                    field=fname,
                    message=(
                        f"Тип '{field.field_type}' запрещён архитектурным правилом ADR-007 "
                        "(потеря точности при вычислениях)."
                    ),
                    suggestion=(
                        "Замените тип на 'decimal' (NUMERIC(14,2) для денежных сумм) "
                        "или 'bigint' (для целых баллов / копеек)."
                    ),
                )
            )
        elif ftype not in ALLOWED_FIELD_TYPES:
            issues.append(
                ValidationIssue(
                    code="UNSUPPORTED_FIELD_TYPE",
                    severity="error",
                    field=fname,
                    message=f"Неподдерживаемый тип поля '{field.field_type}' для колонки '{fname}'.",
                    suggestion=f"Используйте один из допустимых типов: {', '.join(ALLOWED_FIELD_TYPES)}.",
                )
            )
        else:
            # Дополнительный контроль ADR-007 для денежных полей
            if _looks_like_money_field(fname) and ftype == "integer":
                issues.append(
                    ValidationIssue(
                        code="ADR_007_MONEY_PRECISION_WARNING",
                        severity="warning",
                        field=fname,
                        message=(
                            f"Поле '{fname}' похоже на денежную сумму или баланс, но выбран тип 'integer'."
                        ),
                        suggestion=(
                            "По ADR-007 рекомендуется 'decimal' (NUMERIC(14,2)) для рублей "
                            "или 'bigint' для копеек/баллов во избежание переполнения."
                        ),
                    )
                )

        # Проверка max_length
        if field.max_length is not None:
            if ftype != "string":
                issues.append(
                    ValidationIssue(
                        code="MAX_LENGTH_ONLY_FOR_STRING",
                        severity="warning",
                        field=fname,
                        message=f"Параметр max_length указан для поля '{fname}' типа '{ftype}'.",
                        suggestion="Параметр max_length применяется только к типу 'string'.",
                    )
                )
            elif not (1 <= field.max_length <= 2000):
                issues.append(
                    ValidationIssue(
                        code="INVALID_MAX_LENGTH",
                        severity="error",
                        field=fname,
                        message=f"Некорректная длина max_length={field.max_length} для поля '{fname}'.",
                        suggestion="Укажите длину от 1 до 2000 или используйте тип 'text' для длинных строк.",
                    )
                )

        # Защита от SQL-инъекций в default_sql
        if field.default_sql is not None and field.default_sql.strip() != "":
            if not _is_safe_default_sql(field.default_sql):
                issues.append(
                    ValidationIssue(
                        code="UNSAFE_DEFAULT_SQL",
                        severity="error",
                        field=fname,
                        message=(
                            f"Небезопасное значение default_sql='{field.default_sql}' для колонки '{fname}'."
                        ),
                        suggestion=(
                            "Разрешены только безопасные литералы: true, false, 0, 0.00, NOW(), "
                            "CURRENT_DATE или короткий строковый код в одинарных кавычках, например 'active'."
                        ),
                    )
                )

        # Проверка внешнего ключа (FK)
        if field.foreign_key is not None and field.foreign_key.strip() != "":
            fk_raw = field.foreign_key.strip()
            match = FK_RE.fullmatch(fk_raw)
            if not match:
                issues.append(
                    ValidationIssue(
                        code="INVALID_FOREIGN_KEY_FORMAT",
                        severity="error",
                        field=fname,
                        message=f"Неверный формат foreign_key='{fk_raw}' у колонки '{fname}'.",
                        suggestion="Укажите внешний ключ строго в формате '<table_name>.id', например 'employees.id'.",
                    )
                )
            else:
                target_table = match.group(1)
                if ftype != "uuid":
                    issues.append(
                        ValidationIssue(
                            code="ADR_004_FK_MUST_BE_UUID",
                            severity="error",
                            field=fname,
                            message=(
                                f"Колонка внешнего ключа '{fname}' -> '{fk_raw}' имеет тип '{ftype}', "
                                "но по ADR-004 все PK/FK имеют тип 'uuid'."
                            ),
                            suggestion="Измените field_type на 'uuid'.",
                        )
                    )
                if target_table not in existing_entities and target_table != entity_name:
                    if target_table in open_pr_by_entity:
                        pr = open_pr_by_entity[target_table]
                        issues.append(
                            ValidationIssue(
                                code="FK_TARGET_IN_OPEN_PR",
                                severity="error",
                                field=fname,
                                message=(
                                    f"Целевая таблица '{target_table}' ещё не влита в main "
                                    f"(находится на ревью в {pr.get('request_id')})."
                                ),
                                suggestion=(
                                    f"Дождитесь мержа {pr.get('request_id')} или временно уберите FK "
                                    "и свяжитесь с уже существующей таблицей из list_entities."
                                ),
                            )
                        )
                    else:
                        issues.append(
                            ValidationIssue(
                                code="FK_TARGET_NOT_FOUND",
                                severity="error",
                                field=fname,
                                message=f"Целевая таблица '{target_table}' из foreign_key='{fk_raw}' не найдена в Карте проекта.",
                                suggestion=(
                                    f"Проверьте список доступных таблиц через list_entities. "
                                    f"Доступные таблицы: {', '.join(sorted(existing_entities.keys()))}."
                                ),
                            )
                        )

    return issues
