"""Форматирование и агрегация Карты проекта и Движения проекта для MCP-ответов и ресурсов."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp_entity_gatekeeper.models import ProjectState


def format_project_map_markdown(state: ProjectState) -> str:
    """Формирует компактное и понятное для локальной Llama представление Карты проекта."""
    arch = state.architecture
    proj = arch["project"]
    stack = proj["stack"]

    lines: list[str] = [
        f"# Карта проекта: {proj['name']} (`{proj['code']}`)",
        "",
        proj["description"].strip(),
        "",
        f"- **СУБД:** {stack['database']}",
        f"- **Бэкенд:** {stack['backend']}",
        f"- **Миграции:** {stack['migrations']}",
        "",
        "## Допустимые домены",
    ]
    for code, info in arch["allowed_domains"].items():
        lines.append(f"- `{code}` — **{info['title']}**: {info['description']}")

    lines.extend(["", "## Системные поля (добавляются АВТОМАТИЧЕСКИ, указывать вручную ЗАПРЕЩЕНО)"])
    for field in arch["system_audit_fields"]:
        lines.append(f"- `{field['name']}` ({field['sql_type']}) — {field['description']}")

    lines.extend(["", "## Допустимые типы полей"])
    for type_name, info in arch["allowed_field_types"].items():
        lines.append(f"- `{type_name}` ({info['postgres']}) — {info['note']}")

    lines.extend(["", "## Обязательные архитектурные правила (ADR)"])
    for adr in arch["architectural_rules"]:
        lines.append(f"- **{adr['id']} ({adr['title']}):** {adr['rule']}")

    return "\n".join(lines)


def format_movement_summary(state: ProjectState) -> dict[str, Any]:
    """Возвращает структурированное «Движение проекта» для локальной LLM."""
    mv = state.movement
    return {
        "updated_at": mv.get("updated_at"),
        "current_sprint": mv.get("current_sprint", {}),
        "open_entity_prs": state.open_prs,
        "recent_merged_changes": mv.get("recent_merged_changes", []),
        "upcoming_roadmap": mv.get("upcoming_roadmap", []),
        "team_announcements": mv.get("team_announcements", []),
    }


def load_llama_instructions_text(repo_root: Path) -> str:
    """Читает файл системного промпта для локальной Llama."""
    prompt_path = repo_root / "prompts" / "llama_system_prompt.md"
    if prompt_path.exists():
        return prompt_path.read_text(encoding="utf-8")
    return (
        "Вы — ИИ-архитектор БД. Перед созданием сущности обязательно вызовите "
        "get_project_map, get_project_movement, list_entities и validate_and_preview_entity."
    )
