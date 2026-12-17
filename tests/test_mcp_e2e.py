"""Интеграционные E2E-тесты MCP-сервера поверх настоящего MCP stdio-транспорта."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _parse_tool_json(result: Any) -> dict[str, Any]:
    text = "\n".join(item.text for item in result.content if hasattr(item, "text"))
    return json.loads(text)


def _server_params(tmp_path: Path, expose_pr_url: bool = False) -> StdioServerParameters:
    repo_root = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    env.update(
        {
            "GATEKEEPER_MODE": "sandbox",
            "PROJECT_ROOT_DIR": str(repo_root / "target_backend_example"),
            "SANDBOX_OUTPUT_DIR": str(tmp_path / "sandbox_prs"),
            "EXPOSE_PR_URL": "true" if expose_pr_url else "false",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_entity_gatekeeper.server", "--transport", "stdio"],
        env=env,
    )


async def test_mcp_full_lifecycle_privacy_and_live_movement(tmp_path: Path):
    params = _server_params(tmp_path, expose_pr_url=False)

    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # 1. Проверяем все 7 tools и 4 resources
            tools_resp = await session.list_tools()
            tool_names = {t.name for t in tools_resp.tools}
            assert tool_names == {
                "get_project_map",
                "get_project_movement",
                "list_entities",
                "get_entity_schema",
                "validate_and_preview_entity",
                "create_entity_pull_request",
                "check_entity_request_status",
            }

            resources_resp = await session.list_resources()
            resource_uris = {str(r.uri) for r in resources_resp.resources}
            assert {
                "project://map/overview",
                "project://map/movement",
                "project://map/entities",
                "project://instructions/llama",
            }.issubset(resource_uris)

            overview_res = await session.read_resource("project://map/overview")
            assert "НеоМаркет Логистика" in overview_res.contents[0].text

            # 2. Проверяем чтение карты, движения и сущностей
            project_map = _parse_tool_json(await session.call_tool("get_project_map", {}))
            assert project_map["project"]["code"] == "neomarket-core"
            assert "loyalty" in project_map["allowed_domains"]

            warehouse_entities = _parse_tool_json(
                await session.call_tool("list_entities", {"domain": "warehouse"})
            )
            assert {e["entity_name"] for e in warehouse_entities["entities"]} == {
                "warehouses",
                "inventory_stocks",
            }

            wh_schema = _parse_tool_json(
                await session.call_tool("get_entity_schema", {"entity_name": "warehouses"})
            )
            assert wh_schema["found"] is True

            # 3. Отказ при попытке создать PR с запрещённым типом float (ADR-007)
            bad_pr = _parse_tool_json(
                await session.call_tool(
                    "create_entity_pull_request",
                    {
                        "entity_name": "storage_zones",
                        "domain": "warehouse",
                        "title_ru": "Зоны хранения",
                        "description_ru": "Зоны адресного хранения внутри склада для учёта.",
                        "fields": [
                            {
                                "name": "max_cost",
                                "field_type": "float",
                                "description": "Лимит стоимости хранения",
                            }
                        ],
                    },
                )
            )
            assert bad_pr["created"] is False
            assert any(i["code"] == "ADR_007_FORBIDDEN_FLOAT" for i in bad_pr["issues"])

            # 4. Успешное создание PR в строгом режиме приватности (EXPOSE_PR_URL=false)
            valid_payload = {
                "entity_name": "storage_zones",
                "domain": "warehouse",
                "title_ru": "Зоны адресного хранения",
                "description_ru": "Зоны внутри склада с привязкой к складу и температурным режимом.",
                "requested_by": "Аналитик WMS",
                "fields": [
                    {
                        "name": "warehouse_id",
                        "field_type": "uuid",
                        "foreign_key": "warehouses.id",
                        "description": "Склад, которому принадлежит зона",
                    },
                    {
                        "name": "zone_code",
                        "field_type": "string",
                        "max_length": 32,
                        "unique": True,
                        "description": "Код зоны хранения",
                    },
                    {
                        "name": "is_cold_chain",
                        "field_type": "boolean",
                        "default_sql": "false",
                        "description": "Признак холодильной камеры",
                    },
                ],
            }
            created = _parse_tool_json(await session.call_tool("create_entity_pull_request", valid_payload))
            assert created["request_id"] == "ENTITY-PR-101"
            assert created["status"] == "open"
            assert created["pr_url"] is None
            assert created["url_hidden_by_policy"] is True
            assert len(created["created_files"]) == 3

            # Проверяем физически записанные артефакты в песочнице
            sandbox_pr_dir = tmp_path / "sandbox_prs" / "PR-101-storage_zones"
            assert (sandbox_pr_dir / "PR_DESCRIPTION.md").exists()
            assert (sandbox_pr_dir / "files" / "project_map" / "entities" / "storage_zones.yaml").exists()

            # 5. Новая сущность сразу видна в Движении проекта -> повторный PR блокируется!
            movement = _parse_tool_json(await session.call_tool("get_project_movement", {}))
            assert any(pr["entity_name"] == "storage_zones" for pr in movement["open_entity_prs"])

            dup_check = _parse_tool_json(await session.call_tool("validate_and_preview_entity", valid_payload))
            assert dup_check["is_valid"] is False
            assert any(i["code"] == "CONFLICT_OPEN_PR" for i in dup_check["issues"])

            # 6. Проверка статуса заявки
            status = _parse_tool_json(
                await session.call_tool("check_entity_request_status", {"request_id": "ENTITY-PR-101"})
            )
            assert status["found"] is True
            assert status["status"] == "open"
            assert status.get("url_hidden_by_policy") is True
            assert "pr_url" not in status


async def test_mcp_expose_pr_url_when_enabled(tmp_path: Path):
    params = _server_params(tmp_path, expose_pr_url=True)

    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            created = _parse_tool_json(
                await session.call_tool(
                    "create_entity_pull_request",
                    {
                        "entity_name": "delivery_routes",
                        "domain": "logistics",
                        "title_ru": "Маршрутные листы доставки",
                        "description_ru": "Плановые маршруты доставки заказов со складов клиентам.",
                        "fields": [
                            {
                                "name": "warehouse_id",
                                "field_type": "uuid",
                                "foreign_key": "warehouses.id",
                                "description": "Склад отправления",
                            },
                            {
                                "name": "route_code",
                                "field_type": "string",
                                "max_length": 40,
                                "unique": True,
                                "description": "Код маршрута",
                            },
                        ],
                    },
                )
            )
            assert created["url_hidden_by_policy"] is False
            assert created["pr_url"] is not None
            assert created["pr_url"].startswith("sandbox://")
