"""Локальный песочница-провайдер (Sandbox): работает сразу без токенов GitHub/GitLab."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from mcp_entity_gatekeeper.config import GatekeeperConfig
from mcp_entity_gatekeeper.models import EntityDraftSpec, ProjectState
from mcp_entity_gatekeeper.providers.base import ProviderPRResponse, RepoProvider


class SandboxRepoProvider(RepoProvider):
    """Имитирует закрытый репозиторий на локальном диске с сохранением PR-пакетов в `.sandbox_prs/`."""

    def __init__(self, config: GatekeeperConfig) -> None:
        self.config = config
        self.map_dir = config.project_root_dir / "project_map"
        self.output_dir = config.sandbox_output_dir
        self.index_path = self.output_dir / "sandbox_prs_index.json"

    def _load_sandbox_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        data = json.loads(self.index_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []

    def _save_sandbox_index(self, records: list[dict[str, Any]]) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    async def load_project_state(self) -> ProjectState:
        arch_path = self.map_dir / "architecture.yaml"
        movement_path = self.map_dir / "movement.json"
        entities_dir = self.map_dir / "entities"

        architecture = yaml.safe_load(arch_path.read_text(encoding="utf-8"))
        movement = json.loads(movement_path.read_text(encoding="utf-8"))

        entities: dict[str, dict[str, Any]] = {}
        for entity_file in sorted(entities_dir.glob("*.yaml")):
            item = yaml.safe_load(entity_file.read_text(encoding="utf-8"))
            if isinstance(item, dict) and item.get("entity_name"):
                entities[str(item["entity_name"])] = item

        # Сливаем статические открытые PR из movement.json с живыми PR из песочницы
        open_prs: list[dict[str, Any]] = list(movement.get("open_entity_prs", []))
        known_ids = {pr.get("request_id") for pr in open_prs}

        for record in self._load_sandbox_index():
            if record.get("status") in {"open", "in_review"} and record.get("request_id") not in known_ids:
                open_prs.append(
                    {
                        "request_id": record["request_id"],
                        "entity_name": record["entity_name"],
                        "domain": record["domain"],
                        "status": record["status"],
                        "branch": record["branch_name"],
                        "requested_by": record.get("requested_by", "ai-assistant-user"),
                        "summary": record.get("title_ru", record["entity_name"]),
                        "planned_fields": record.get("field_names", []),
                        "ai_note": (
                            f"Открыто в текущей песочнице ({record['request_id']}). "
                            "Не создавайте дубликат!"
                        ),
                    }
                )

        merged_movement = dict(movement)
        merged_movement["open_entity_prs"] = open_prs

        return ProjectState(
            architecture=architecture,
            entities=entities,
            movement=merged_movement,
            open_prs=open_prs,
        )

    async def create_entity_pr(
        self,
        spec: EntityDraftSpec,
        title: str,
        body: str,
        files: dict[str, str],
        branch_name: str,
    ) -> ProviderPRResponse:
        records = self._load_sandbox_index()
        next_num = 101 + len(records)
        request_id = f"ENTITY-PR-{next_num}"

        pr_dir = self.output_dir / f"PR-{next_num}-{spec.entity_name}"
        pr_dir.mkdir(parents=True, exist_ok=True)
        (pr_dir / "PR_DESCRIPTION.md").write_text(
            f"# {title}\n\n{body}",
            encoding="utf-8",
            newline="\n",
        )

        written_paths: list[str] = []
        for rel_path, content in files.items():
            target = pr_dir / "files" / Path(rel_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
            written_paths.append(rel_path)

        pr_url = f"sandbox://{pr_dir.as_posix()}"
        record = {
            "request_id": request_id,
            "pr_number": next_num,
            "entity_name": spec.entity_name,
            "domain": spec.domain,
            "title_ru": spec.title_ru,
            "title": title,
            "branch_name": branch_name,
            "status": "open",
            "requested_by": spec.requested_by,
            "field_names": [f.name for f in spec.fields],
            "created_files": written_paths,
            "pr_url": pr_url,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "review_note": "Ожидает ревью команды архитектуры БД (локальная песочница).",
        }
        records.append(record)
        self._save_sandbox_index(records)

        return ProviderPRResponse(
            request_id=request_id,
            status="open",
            branch_name=branch_name,
            pr_url=pr_url,
        )

    async def get_pr_status(self, request_id: str) -> dict[str, Any]:
        # 1. Ищем среди созданных в песочнице
        for record in self._load_sandbox_index():
            if record["request_id"] == request_id:
                result: dict[str, Any] = {
                    "found": True,
                    "request_id": record["request_id"],
                    "entity_name": record["entity_name"],
                    "domain": record["domain"],
                    "status": record["status"],
                    "branch_name": record["branch_name"],
                    "requested_by": record["requested_by"],
                    "created_at": record["created_at"],
                    "review_note": record["review_note"],
                }
                if self.config.expose_pr_url:
                    result["pr_url"] = record["pr_url"]
                else:
                    result["url_hidden_by_policy"] = True
                return result

        # 2. Ищем среди предзаполненных in-flight PR из movement.json
        state = await self.load_project_state()
        for pr in state.open_prs:
            if pr.get("request_id") == request_id:
                return {
                    "found": True,
                    "request_id": pr["request_id"],
                    "entity_name": pr["entity_name"],
                    "domain": pr["domain"],
                    "status": pr["status"],
                    "branch_name": pr.get("branch", ""),
                    "requested_by": pr.get("requested_by", "unknown"),
                    "review_note": pr.get("summary", ""),
                    "url_hidden_by_policy": not self.config.expose_pr_url,
                }

        return {
            "found": False,
            "request_id": request_id,
            "message": f"Заявка '{request_id}' не найдена. Проверьте открытые заявки через get_project_movement.",
        }
