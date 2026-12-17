"""Скрипт автосинхронизации Карты проекта (для CI/CD целевого репозитория).

Читает `project_map/architecture.yaml`, `project_map/entities/*.yaml` и `project_map/movement.json`,
после чего детерминированно собирает:
  1. `project_map/schema_registry.json` — компактный безопасный реестр таблиц БД для LLM и MCP;
  2. `PROJECT_MAP.md` — наглядную русскую Карту проекта с Mermaid ER-диаграммой и движением проекта.

Запуск:
    python scripts/sync_project_map.py --root target_backend_example
    python scripts/sync_project_map.py --root target_backend_example --check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Ожидался YAML-словарь в файле {path}")
    return data


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def build_schema_registry(
    architecture: dict[str, Any],
    entities: list[dict[str, Any]],
) -> dict[str, Any]:
    """Формирует очищенный от бизнес-логики JSON-реестр сущностей БД."""
    registry_entities: list[dict[str, Any]] = []
    for entity in sorted(entities, key=lambda item: (item["domain"], item["entity_name"])):
        relations = [
            {
                "field": field["name"],
                "references": field["foreign_key"],
            }
            for field in entity.get("fields", [])
            if field.get("foreign_key")
        ]
        registry_entities.append(
            {
                "entity_name": entity["entity_name"],
                "domain": entity["domain"],
                "status": entity.get("status", "active"),
                "title_ru": entity["title_ru"],
                "description_ru": entity["description_ru"],
                "fields": entity.get("fields", []),
                "relations": relations,
            }
        )

    return {
        "schema_version": "1.0",
        "project_code": architecture["project"]["code"],
        "project_name": architecture["project"]["name"],
        "entity_count": len(registry_entities),
        "domains": list(architecture["allowed_domains"].keys()),
        "entities": registry_entities,
    }


def render_mermaid_overview_er(entities: list[dict[str, Any]]) -> str:
    """Строит Mermaid ER-диаграмму для всех активных сущностей Карты проекта."""
    lines: list[str] = ["erDiagram"]
    sorted_entities = sorted(entities, key=lambda item: item["entity_name"])

    for entity in sorted_entities:
        table = entity["entity_name"]
        lines.append(f"    {table} {{")
        lines.append("        uuid id PK")
        for field in entity.get("fields", []):
            key_marker = " FK" if field.get("foreign_key") else (" UK" if field.get("unique") else "")
            lines.append(f"        {field['field_type']} {field['name']}{key_marker}")
        lines.append("    }")

    for entity in sorted_entities:
        table = entity["entity_name"]
        for field in entity.get("fields", []):
            fk = field.get("foreign_key")
            if fk and "." in fk:
                target_table = fk.split(".", 1)[0]
                lines.append(f'    {target_table} ||--o{{ {table} : "{field["name"]}"')

    return "\n".join(lines)


def render_project_map_markdown(
    architecture: dict[str, Any],
    entities: list[dict[str, Any]],
    movement: dict[str, Any],
) -> str:
    """Генерирует сводный Markdown-документ PROJECT_MAP.md."""
    proj = architecture["project"]
    stack = proj["stack"]
    sprint = movement["current_sprint"]

    lines: list[str] = [
        f"# Карта проекта: {proj['name']} (`{proj['code']}`)",
        "",
        "> **Автогенерируемый безопасный слепок проекта** (`scripts/sync_project_map.py`).  ",
        f"> {proj['privacy_boundary'].strip()}",
        "",
        "## 1. Паспорт и стек",
        "",
        proj["description"].strip(),
        "",
        f"- **СУБД:** {stack['database']}",
        f"- **Бэкенд / ORM:** {stack['backend']}",
        f"- **Миграции:** {stack['migrations']}",
        "",
        "## 2. Домены проекта (Bounded Contexts)",
        "",
        "| Код домена | Название | Зона ответственности |",
        "| :--- | :--- | :--- |",
    ]
    for domain_code, domain_info in architecture["allowed_domains"].items():
        lines.append(f"| `{domain_code}` | {domain_info['title']} | {domain_info['description']} |")

    lines.extend(
        [
            "",
            "## 3. Архитектурные правила (ADR) и системные поля",
            "",
            "Каждая таблица автоматически получает системные поля (указывать их вручную **не нужно**):",
            "",
        ]
    )
    for sys_field in architecture["system_audit_fields"]:
        lines.append(f"- `{sys_field['name']}` (`{sys_field['sql_type']}`) — {sys_field['description']}")

    lines.append("")
    for adr in architecture["architectural_rules"]:
        lines.append(f"- **{adr['id']} — {adr['title']}:** {adr['rule']}")

    lines.extend(
        [
            "",
            "## 4. Текущее движение проекта (Project Pulse)",
            "",
            f"- **Текущий спринт:** {sprint['name']}",
            f"- **Фокус команды:** {sprint['focus']}",
            f"- **Ограничения / Freeze:** {sprint['freeze_notes']}",
            "",
            "### Открытые PR на сущности (In-Flight)",
            "",
            "| Заявка | Сущность | Домен | Статус | Описание |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for pr in movement.get("open_entity_prs", []):
        lines.append(
            f"| `{pr['request_id']}` | `{pr['entity_name']}` | `{pr['domain']}` | `{pr['status']}` | {pr['summary']} |"
        )

    lines.extend(
        [
            "",
            "### Ближайший Roadmap сущностей",
            "",
        ]
    )
    for item in movement.get("upcoming_roadmap", []):
        lines.append(f"- `{item['domain']}.{item['suggested_entity']}` — {item['goal']}")

    lines.extend(
        [
            "",
            "## 5. Реестр существующих сущностей БД",
            "",
            "| Таблица | Домен | Название | Связи (FK) |",
            "| :--- | :--- | :--- | :--- |",
        ]
    )
    for entity in sorted(entities, key=lambda item: (item["domain"], item["entity_name"])):
        fks = [
            f"`{f['name']} -> {f['foreign_key']}`"
            for f in entity.get("fields", [])
            if f.get("foreign_key")
        ]
        fk_str = ", ".join(fks) if fks else "—"
        lines.append(
            f"| `{entity['entity_name']}` | `{entity['domain']}` | {entity['title_ru']} | {fk_str} |"
        )

    lines.extend(
        [
            "",
            "## 6. Актуальная ER-диаграмма",
            "",
            "```mermaid",
            render_mermaid_overview_er(entities),
            "```",
            "",
        ]
    )

    return "\n".join(lines)


def sync_project_map(root_dir: Path, check_only: bool = False) -> bool:
    """Синхронизирует schema_registry.json и PROJECT_MAP.md. Возвращает True, если всё актуально/обновлено."""
    map_dir = root_dir / "project_map"
    entities_dir = map_dir / "entities"

    architecture = load_yaml(map_dir / "architecture.yaml")
    movement = load_json(map_dir / "movement.json")

    entity_files = sorted(entities_dir.glob("*.yaml"))
    if not entity_files:
        raise RuntimeError(f"Не найдены паспорта сущностей в {entities_dir}")

    entities = [load_yaml(path) for path in entity_files]

    registry = build_schema_registry(architecture, entities)
    registry_text = json.dumps(registry, ensure_ascii=False, indent=2) + "\n"
    markdown_text = render_project_map_markdown(architecture, entities, movement)

    registry_path = map_dir / "schema_registry.json"
    markdown_path = root_dir / "PROJECT_MAP.md"

    if check_only:
        ok = True
        if not registry_path.exists() or registry_path.read_text(encoding="utf-8") != registry_text:
            print(f"[OUTDATED] {registry_path} отличается от сгенерированного.", file=sys.stderr)
            ok = False
        if not markdown_path.exists() or markdown_path.read_text(encoding="utf-8") != markdown_text:
            print(f"[OUTDATED] {markdown_path} отличается от сгенерированного.", file=sys.stderr)
            ok = False
        return ok

    registry_path.write_text(registry_text, encoding="utf-8", newline="\n")
    markdown_path.write_text(markdown_text, encoding="utf-8", newline="\n")
    print(f"[OK] Обновлено: {registry_path} ({len(entities)} сущностей)")
    print(f"[OK] Обновлено: {markdown_path}")
    return True


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(
        description="Синхронизация Карты проекта (schema_registry.json и PROJECT_MAP.md)."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("target_backend_example"),
        help="Корневая директория целевого проекта (по умолчанию target_backend_example)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Режим проверки для CI: завершается с кодом 1, если файлы устарели",
    )
    args = parser.parse_args()

    ok = sync_project_map(args.root.resolve(), check_only=args.check)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
