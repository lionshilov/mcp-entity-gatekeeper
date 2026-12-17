"""Автономная E2E-демонстрация работы MCP Entity Gatekeeper поверх реального MCP-протокола (stdio).

Запускает настоящий MCP-сервер в изолированной временной песочнице (токены GitHub/GitLab не нужны)
и прогоняет реалистичный диалог бизнес-аналитика с локальной Llama из 5 шагов:
  1. Чтение Карты проекта и «Движения проекта» (Спринт 18 + открытый PR #44 return_requests)
  2. Попытка создать дубликат return_requests -> блокировка CONFLICT_OPEN_PR
  3. Попытка создать loyalty_accounts с типом float -> блокировка ADR_007_FORBIDDEN_FLOAT
  4. Исправление схемы (bigint + decimal + FK на employees.id), dry-run превью и открытие PR
  5. Повторная проверка движения проекта и статуса заявки (ENTITY-PR-101 уже видна в реальном времени!)

Запуск:
    python examples/demo_dialog_simulation.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")


def _print_header(title: str) -> None:
    print("\n" + "=" * 78)
    print(f"  {title}")
    print("=" * 78)


def _extract_json(call_result: Any) -> Any:
    text_chunks = [item.text for item in call_result.content if hasattr(item, "text")]
    combined = "\n".join(text_chunks).strip()
    try:
        return json.loads(combined)
    except json.JSONDecodeError:
        return combined


async def run_demo() -> None:
    repo_root = Path(__file__).resolve().parents[1]

    with tempfile.TemporaryDirectory(prefix="mcp_gatekeeper_demo_") as tmp_dir:
        env = dict(os.environ)
        env.update(
            {
                "GATEKEEPER_MODE": "sandbox",
                "PROJECT_ROOT_DIR": str(repo_root / "target_backend_example"),
                "SANDBOX_OUTPUT_DIR": tmp_dir,
                "EXPOSE_PR_URL": "false",
                "PYTHONIOENCODING": "utf-8",
            }
        )

        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mcp_entity_gatekeeper.server", "--transport", "stdio"],
            env=env,
        )

        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                tools = await session.list_tools()
                _print_header("ШАГ 0. Подключение к MCP Entity Gatekeeper (режим Zero-Access)")
                print(f"Доступно безопасных инструментов (Tools): {len(tools.tools)}")
                for tool in tools.tools:
                    print(f"  • {tool.name}")

                # Шаг 1: Карта и Движение проекта
                _print_header("ШАГ 1. Локальная Llama изучает Карту и Движение проекта (без чтения кода!)")
                movement_res = _extract_json(await session.call_tool("get_project_movement", {}))
                sprint = movement_res["current_sprint"]
                print(f"Текущий спринт: {sprint['name']}")
                print(f"Фокус команды:  {sprint['focus']}")
                print("Открытые сейчас PR на сущности:")
                for pr in movement_res["open_entity_prs"]:
                    print(f"  - [{pr['request_id']}] {pr['domain']}.{pr['entity_name']} ({pr['status']}): {pr['summary']}")

                entities_res = _extract_json(await session.call_tool("list_entities", {}))
                existing_names = {ent["entity_name"] for ent in entities_res["entities"]}
                demo_entity = (
                    "loyalty_accounts"
                    if "loyalty_accounts" not in existing_names
                    else "loyalty_promo_accounts"
                )
                print(f"\nСуществующих таблиц в безопасном реестре: {entities_res['count']}")
                for ent in entities_res["entities"]:
                    print(f"  - {ent['domain']}.{ent['entity_name']} — {ent['title_ru']}")

                # Шаг 2: Конфликт с открытым PR #44
                _print_header("ШАГ 2. Проверка защиты от дублирования (попытка создать return_requests)")
                conflict_check = _extract_json(
                    await session.call_tool(
                        "validate_and_preview_entity",
                        {
                            "entity_name": "return_requests",
                            "domain": "orders",
                            "title_ru": "Заявки на возврат",
                            "description_ru": "Таблица для хранения заявок клиентов на возврат купленных товаров.",
                            "fields": [
                                {
                                    "name": "order_id",
                                    "field_type": "uuid",
                                    "foreign_key": "customer_orders.id",
                                    "description": "Ссылка на заказ клиента",
                                }
                            ],
                        },
                    )
                )
                print(f"is_valid = {conflict_check['is_valid']} (ошибок: {conflict_check['errors_count']})")
                for issue in conflict_check["issues"]:
                    print(f"  [{issue['severity'].upper()}] {issue['code']}: {issue['message']}")
                    print(f"          Подсказка: {issue['suggestion']}")

                # Шаг 3: Проверка ADR-007 (запрет float для денег/балансов)
                _print_header("ШАГ 3. Проверка архитектурных правил ADR-007 (попытка передать float)")
                adr_check = _extract_json(
                    await session.call_tool(
                        "validate_and_preview_entity",
                        {
                            "entity_name": demo_entity,
                            "domain": "loyalty",
                            "title_ru": "Бонусные счета клиентов",
                            "description_ru": "Счета участников программы лояльности с балансом баллов и уровнем.",
                            "fields": [
                                {
                                    "name": "customer_external_id",
                                    "field_type": "string",
                                    "max_length": 64,
                                    "unique": True,
                                    "description": "Внешний идентификатор клиента в CRM",
                                },
                                {
                                    "name": "total_spent_amount",
                                    "field_type": "float",
                                    "description": "Накопленная сумма покупок в рублях",
                                },
                            ],
                        },
                    )
                )
                print(f"is_valid = {adr_check['is_valid']} (ошибок: {adr_check['errors_count']})")
                for issue in adr_check["issues"]:
                    print(f"  [{issue['severity'].upper()}] {issue['code']}: {issue['message']}")
                    print(f"          Подсказка: {issue['suggestion']}")

                # Шаг 4: Исправленная спецификация -> dry-run -> открытие PR
                _print_header(f"ШАГ 4. Исправленная схема {demo_entity} -> Dry-Run -> Открытие PR")
                valid_payload = {
                    "entity_name": demo_entity,
                    "domain": "loyalty",
                    "title_ru": "Бонусные счета клиентов",
                    "description_ru": "Счета участников программы лояльности с текущим уровнем, балансом баллов и куратором.",
                    "requested_by": "Аналитик программы лояльности (демо-сценарий)",
                    "business_justification": "Реализация задачи из Roadmap Спринта 18 (запуск модуля loyalty).",
                    "fields": [
                        {
                            "name": "customer_external_id",
                            "field_type": "string",
                            "max_length": 64,
                            "unique": True,
                            "indexed": True,
                            "description": "Внешний идентификатор клиента из изолированного контура CRM",
                        },
                        {
                            "name": "card_number",
                            "field_type": "string",
                            "max_length": 32,
                            "unique": True,
                            "indexed": True,
                            "description": "Публичный номер виртуальной карты лояльности",
                        },
                        {
                            "name": "tier_code",
                            "field_type": "string",
                            "max_length": 32,
                            "default_sql": "'bronze'",
                            "indexed": True,
                            "description": "Текущий уровень участия (bronze, silver, gold, platinum)",
                        },
                        {
                            "name": "points_balance",
                            "field_type": "bigint",
                            "default_sql": "0",
                            "description": "Текущий баланс бонусных баллов клиента",
                        },
                        {
                            "name": "total_spent_amount",
                            "field_type": "decimal",
                            "default_sql": "0.00",
                            "description": "Общая сумма подтверждённых покупок в рублях (NUMERIC(14,2))",
                        },
                        {
                            "name": "assigned_manager_id",
                            "field_type": "uuid",
                            "nullable": True,
                            "foreign_key": "employees.id",
                            "description": "Персональный менеджер VIP-клиента (ссылка на employees.id)",
                        },
                        {
                            "name": "is_active",
                            "field_type": "boolean",
                            "default_sql": "true",
                            "description": "Флаг активности бонусного счёта",
                        },
                    ],
                }

                preview = _extract_json(await session.call_tool("validate_and_preview_entity", valid_payload))
                assert preview["is_valid"] is True, f"Неожиданная ошибка валидации: {preview}"
                print(f"Dry-Run пройден успешно! Предупреждений: {preview['warnings_count']}")
                print("\nСгенерированная Mermaid ER-диаграмма:")
                print(preview["mermaid_er"])

                pr_res = _extract_json(await session.call_tool("create_entity_pull_request", valid_payload))
                print("\nPull Request успешно открыт сервисным ботом!")
                print(f"  • Заявка (request_id):    {pr_res['request_id']}")
                print(f"  • Ветка:                  {pr_res['branch_name']}")
                print(f"  • Статус:                 {pr_res['status']}")
                print(f"  • URL скрыт политикой ИБ: {pr_res['url_hidden_by_policy']} (pr_url={pr_res['pr_url']})")
                print(f"  • Созданные файлы ({len(pr_res['created_files'])}):")
                for fpath in pr_res["created_files"]:
                    print(f"      - {fpath}")

                # Шаг 5: Проверяем, что «Движение проекта» обновилось в реальном времени!
                _print_header("ШАГ 5. Проверка «Движения проекта» и статуса заявки после создания PR")
                updated_movement = _extract_json(await session.call_tool("get_project_movement", {}))
                open_names = [pr["entity_name"] for pr in updated_movement["open_entity_prs"]]
                assert demo_entity in open_names, "Новая сущность не появилась в открытых PR!"
                print("Актуальные открытые PR в движении проекта:")
                for pr in updated_movement["open_entity_prs"]:
                    print(f"  - [{pr['request_id']}] {pr['domain']}.{pr['entity_name']} ({pr['status']})")

                status_res = _extract_json(
                    await session.call_tool("check_entity_request_status", {"request_id": pr_res["request_id"]})
                )
                print(f"\nПроверка статуса заявки {pr_res['request_id']}:")
                print(f"  • Статус: {status_res['status']}")
                print(f"  • Комментарий: {status_res['review_note']}")
                print("\n[OK] Демонстрация успешно завершена!")


if __name__ == "__main__":
    _configure_stdio()
    asyncio.run(run_demo())
