"""MCP-сервер `mcp-entity-gatekeeper` (MCP Python SDK v2 — MCPServer).

Предоставляет локальным LLM (Llama 3.1/3.3, Qwen 2.5) безопасный Zero-Access интерфейс
к Карте проекта, Движению проекта и созданию сущностей БД через Pull Request / Merge Request.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from mcp_entity_gatekeeper.codegen import (
    build_pr_artifacts,
    render_mermaid_er,
    render_pr_body,
    render_sql_migration,
    render_sqlalchemy_model,
)
from mcp_entity_gatekeeper.config import GatekeeperConfig
from mcp_entity_gatekeeper.models import (
    EntityDraftSpec,
    FieldSpec,
    PullRequestResult,
    ValidationResult,
)
from mcp_entity_gatekeeper.project_map_loader import (
    format_movement_summary,
    format_project_map_markdown,
    load_llama_instructions_text,
)
from mcp_entity_gatekeeper.providers import RepoProvider, create_provider
from mcp_entity_gatekeeper.validator import validate_entity_spec

REPO_ROOT = Path(__file__).resolve().parents[2]

mcp = MCPServer(
    name="mcp-entity-gatekeeper",
    instructions=(
        "Изолированный шлюз создания сущностей БД через Pull Request без доступа пользователя к репозиторию. "
        "Сначала вызывайте get_project_map, get_project_movement и list_entities, затем проверяйте черновик "
        "через validate_and_preview_entity и только после подтверждения пользователя вызывайте "
        "create_entity_pull_request."
    ),
)


def _get_config_and_provider() -> tuple[GatekeeperConfig, RepoProvider]:
    config = GatekeeperConfig.from_env()
    return config, create_provider(config)


def _to_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


@mcp.tool()
async def get_project_map() -> str:
    """Получить Карту проекта: стек, допустимые домены, системные поля (ADR-004), типы и правила ADR.

    Вызывайте этот инструмент в начале диалога, чтобы точно знать правила проектирования БД.
    Исходный код и секреты целевого репозитория НЕ раскрываются.
    """
    _, provider = _get_config_and_provider()
    state = await provider.load_project_state()
    arch = state.architecture
    payload = {
        "project": arch["project"],
        "allowed_domains": arch["allowed_domains"],
        "system_audit_fields": arch["system_audit_fields"],
        "allowed_field_types": arch["allowed_field_types"],
        "architectural_rules": arch["architectural_rules"],
        "markdown_overview": format_project_map_markdown(state),
    }
    return _to_json(payload)


@mcp.tool()
async def get_project_movement() -> str:
    """Получить «Движение проекта» (Project Pulse): текущий спринт, freeze-зоны, недавние релизы,
    ОТКРЫТЫЕ ПРЯМО СЕЙЧАС PR на сущности и ближайший Roadmap.

    Обязательно вызывайте перед проектированием новой таблицы, чтобы не создать дубликат открытого PR.
    """
    _, provider = _get_config_and_provider()
    state = await provider.load_project_state()
    return _to_json(format_movement_summary(state))


@mcp.tool()
async def list_entities(domain: str | None = None) -> str:
    """Получить безопасный каталог всех существующих таблиц БД (опционально с фильтром по домену).

    Args:
        domain: Необязательный код домена (users, catalog, warehouse, orders, loyalty, logistics).
    """
    _, provider = _get_config_and_provider()
    state = await provider.load_project_state()

    items: list[dict[str, Any]] = []
    for name in sorted(state.entities.keys()):
        ent = state.entities[name]
        if domain and ent.get("domain") != domain.strip():
            continue
        fields = ent.get("fields", [])
        items.append(
            {
                "entity_name": name,
                "domain": ent.get("domain"),
                "status": ent.get("status", "active"),
                "title_ru": ent.get("title_ru"),
                "description_ru": ent.get("description_ru"),
                "field_names": ["id", *[f["name"] for f in fields], "created_at", "updated_at"],
                "foreign_keys": [
                    f"{f['name']} -> {f['foreign_key']}" for f in fields if f.get("foreign_key")
                ],
            }
        )

    return _to_json(
        {
            "filter_domain": domain,
            "count": len(items),
            "entities": items,
        }
    )


@mcp.tool()
async def get_entity_schema(entity_name: str) -> str:
    """Получить подробную схему колонок и внешних ключей конкретной существующей таблицы.

    Полезно вызывать перед созданием foreign_key на эту таблицу.

    Args:
        entity_name: Имя существующей таблицы (например, 'warehouses' или 'employees').
    """
    _, provider = _get_config_and_provider()
    state = await provider.load_project_state()
    key = entity_name.strip()
    if key not in state.entities:
        return _to_json(
            {
                "found": False,
                "entity_name": key,
                "message": f"Таблица '{key}' не найдена в Карте проекта.",
                "available_entities": sorted(state.entities.keys()),
            }
        )

    ent = state.entities[key]
    return _to_json(
        {
            "found": True,
            "entity_name": key,
            "domain": ent.get("domain"),
            "status": ent.get("status", "active"),
            "title_ru": ent.get("title_ru"),
            "description_ru": ent.get("description_ru"),
            "system_audit_fields": ["id (uuid PK)", "created_at (timestamptz)", "updated_at (timestamptz)"],
            "fields": ent.get("fields", []),
        }
    )


@mcp.tool()
async def validate_and_preview_entity(
    entity_name: str,
    domain: str,
    title_ru: str,
    description_ru: str,
    fields: list[FieldSpec],
    requested_by: str = "ai-assistant-user",
    business_justification: str = "",
) -> str:
    """Сухой прогон (Dry-Run): валидирует черновик сущности по правилам ИБ/ADR и строит превью SQL, ORM и Mermaid ER.

    ВСЕГДА вызывайте этот инструмент перед create_entity_pull_request и показывайте результат пользователю.
    Системные поля id, created_at и updated_at указывать в fields НЕ нужно.
    """
    _, provider = _get_config_and_provider()
    state = await provider.load_project_state()

    spec = EntityDraftSpec(
        entity_name=entity_name,
        domain=domain,
        title_ru=title_ru,
        description_ru=description_ru,
        fields=fields,
        requested_by=requested_by,
        business_justification=business_justification,
    )

    issues = validate_entity_spec(spec, state.architecture, state.entities, state.open_prs)
    errors = [issue for issue in issues if issue.severity == "error"]
    warnings = [issue for issue in issues if issue.severity == "warning"]

    if errors:
        result = ValidationResult(
            is_valid=False,
            errors_count=len(errors),
            warnings_count=len(warnings),
            issues=issues,
            next_step_ru=(
                "Исправьте ошибки валидации согласно подсказкам (suggestion) "
                "и повторно вызовите validate_and_preview_entity."
            ),
        )
        return _to_json(result.model_dump())

    ts_preview = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    result = ValidationResult(
        is_valid=True,
        errors_count=0,
        warnings_count=len(warnings),
        issues=issues,
        mermaid_er=render_mermaid_er(spec, state.entities),
        sql_preview=render_sql_migration(spec, revision_id=ts_preview),
        orm_preview=render_sqlalchemy_model(spec),
        next_step_ru=(
            "Проверка пройдена! Покажите пользователю список полей и ER-диаграмму и спросите "
            "подтверждение перед вызовом create_entity_pull_request."
        ),
    )
    return _to_json(result.model_dump())


@mcp.tool()
async def create_entity_pull_request(
    entity_name: str,
    domain: str,
    title_ru: str,
    description_ru: str,
    fields: list[FieldSpec],
    requested_by: str = "ai-assistant-user",
    business_justification: str = "",
) -> str:
    """Создать новую сущность БД: сгенерировать ORM-модель, SQL-миграцию, YAML-паспорт и открыть Pull Request.

    Вызывайте ТОЛЬКО после успешного validate_and_preview_entity и подтверждения пользователя.
    Работает через изолированный сервисный токен (у пользователя нет доступа к целевому репозиторию).
    """
    config, provider = _get_config_and_provider()
    state = await provider.load_project_state()

    spec = EntityDraftSpec(
        entity_name=entity_name,
        domain=domain,
        title_ru=title_ru,
        description_ru=description_ru,
        fields=fields,
        requested_by=requested_by,
        business_justification=business_justification,
    )

    # Повторная обязательная валидация на случай пропуска dry-run локальной моделью
    issues = validate_entity_spec(spec, state.architecture, state.entities, state.open_prs)
    errors = [issue for issue in issues if issue.severity == "error"]
    warnings = [issue for issue in issues if issue.severity == "warning"]

    if errors:
        return _to_json(
            {
                "created": False,
                "is_valid": False,
                "errors_count": len(errors),
                "issues": [issue.model_dump() for issue in issues],
                "message_ru": (
                    "Создание Pull Request отклонено валидатором безопасности и архитектуры. "
                    "Исправьте перечисленные ошибки и повторите попытку."
                ),
            }
        )

    branch_name = f"feature/entity-{spec.domain}-{spec.entity_name.replace('_', '-')}"
    files = build_pr_artifacts(spec, base_path=config.target_base_path)
    mermaid_er = render_mermaid_er(spec, state.entities)
    pr_title = f"[MCP Gatekeeper] Новая сущность БД: {spec.domain}.{spec.entity_name} ({spec.title_ru})"
    pr_body = render_pr_body(spec, files, mermaid_er, warnings)

    provider_resp = await provider.create_entity_pr(
        spec=spec,
        title=pr_title,
        body=pr_body,
        files=files,
        branch_name=branch_name,
    )

    visible_url = provider_resp.pr_url if config.expose_pr_url else None
    url_hidden = not config.expose_pr_url

    message_parts = [
        f"Заявка {provider_resp.request_id} на создание таблицы '{spec.domain}.{spec.entity_name}' успешно открыта!",
        "Pull Request отправлен команде архитектуры БД на ревью.",
    ]
    if url_hidden:
        message_parts.append(
            "Прямая ссылка на закрытый репозиторий скрыта политикой безопасности (EXPOSE_PR_URL=false). "
            f"Статус ревью можно проверять в чате по идентификатору {provider_resp.request_id}."
        )
    else:
        message_parts.append(f"Ссылка на Pull Request: {visible_url}")

    result = PullRequestResult(
        request_id=provider_resp.request_id,
        status=provider_resp.status,
        branch_name=provider_resp.branch_name,
        entity_name=spec.entity_name,
        domain=spec.domain,
        created_files=list(files.keys()),
        pr_url=visible_url,
        url_hidden_by_policy=url_hidden,
        warnings=warnings,
        message_ru=" ".join(message_parts),
    )
    return _to_json(result.model_dump())


@mcp.tool()
async def check_entity_request_status(request_id: str) -> str:
    """Проверить статус ранее открытой заявки / Pull Request (open, merged, closed) без доступа в Git.

    Args:
        request_id: Идентификатор заявки (например, 'ENTITY-PR-101', 'ENTITY-PR-44', 'GH-PR-1', 'GL-MR-12').
    """
    _, provider = _get_config_and_provider()
    status = await provider.get_pr_status(request_id.strip())
    return _to_json(status)


# ==============================================================================
# MCP Resources (для клиентов с нативной поддержкой Resources)
# ==============================================================================


@mcp.resource("project://map/overview")
async def resource_project_map_overview() -> str:
    """Полная Карта проекта в Markdown (без исходного кода и секретов)."""
    _, provider = _get_config_and_provider()
    state = await provider.load_project_state()
    return format_project_map_markdown(state)


@mcp.resource("project://map/movement")
async def resource_project_movement() -> str:
    """Актуальное Движение проекта (спринт, открытые PR, roadmap) в JSON."""
    _, provider = _get_config_and_provider()
    state = await provider.load_project_state()
    return _to_json(format_movement_summary(state))


@mcp.resource("project://map/entities")
async def resource_project_entities() -> str:
    """Каталог существующих сущностей БД в JSON."""
    return await list_entities(domain=None)


@mcp.resource("project://instructions/llama")
async def resource_llama_instructions() -> str:
    """Системные инструкции и 5-шаговый алгоритм работы для локальной Llama."""
    return load_llama_instructions_text(REPO_ROOT)


# ==============================================================================
# MCP Prompts
# ==============================================================================


@mcp.prompt()
def design_new_entity(requirement: str) -> str:
    """Пошаговый промпт для проектирования новой сущности БД по правилам Карты проекта."""
    return (
        "Пользователь просит спроектировать новую сущность БД со следующим бизнес-требованием:\n"
        f"«{requirement}»\n\n"
        "Действуй строго по 5 шагам:\n"
        "1. Вызови get_project_map() и get_project_movement(), чтобы проверить правила ADR, спринт и открытые PR.\n"
        "2. Вызови list_entities() (и get_entity_schema при необходимости), чтобы подобрать верные foreign_key.\n"
        "3. Сформируй спецификацию (БЕЗ id, created_at, updated_at и БЕЗ float) и вызови validate_and_preview_entity.\n"
        "4. Покажи пользователю превью таблицы и ER-диаграмму на русском и попроси подтверждение.\n"
        "5. Только после подтверждения вызови create_entity_pull_request и верни безопасный статус заявки."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MCP Entity Gatekeeper — безопасный шлюз создания сущностей БД для локальных LLM."
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="Транспорт MCP: stdio (локально), sse или streamable-http (для централизованного контейнера).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Хост для sse / streamable-http (по умолчанию 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Порт для sse / streamable-http (по умолчанию 8000).")
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
