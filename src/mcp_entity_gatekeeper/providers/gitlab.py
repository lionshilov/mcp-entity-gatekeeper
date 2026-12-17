"""Боевой провайдер Self-Hosted GitLab CE/EE REST API v4 (Merge Requests без git clone)."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

import httpx
import yaml

from mcp_entity_gatekeeper.config import GatekeeperConfig
from mcp_entity_gatekeeper.models import EntityDraftSpec, ProjectState
from mcp_entity_gatekeeper.providers.base import ProviderPRResponse, RepoProvider


class GitLabRepoProvider(RepoProvider):
    """Интеграция с корпоративным Self-Hosted GitLab через REST API v4."""

    def __init__(self, config: GatekeeperConfig) -> None:
        if not config.gitlab_token:
            raise ValueError("Для режима GATEKEEPER_MODE=gitlab необходимо задать GITLAB_TOKEN.")
        if not config.gitlab_project_id:
            raise ValueError("Для режима GATEKEEPER_MODE=gitlab необходимо задать GITLAB_PROJECT_ID.")
        self.config = config
        self.base_api = f"{config.gitlab_url}/api/v4/projects/{quote(config.gitlab_project_id, safe='')}"
        self.base_branch = config.gitlab_base_branch
        self.base_prefix = f"{config.target_base_path}/" if config.target_base_path else ""

    def _headers(self) -> dict[str, str]:
        return {
            "PRIVATE-TOKEN": self.config.gitlab_token,
            "User-Agent": "mcp-entity-gatekeeper/0.1.0",
        }

    async def _get_raw_file(self, client: httpx.AsyncClient, repo_path: str) -> str:
        encoded = quote(repo_path, safe="")
        resp = await client.get(
            f"{self.base_api}/repository/files/{encoded}/raw",
            params={"ref": self.base_branch},
            headers=self._headers(),
        )
        resp.raise_for_status()
        return resp.text

    async def load_project_state(self) -> ProjectState:
        async with httpx.AsyncClient(timeout=30.0) as client:
            arch_text = await self._get_raw_file(client, f"{self.base_prefix}project_map/architecture.yaml")
            movement_text = await self._get_raw_file(client, f"{self.base_prefix}project_map/movement.json")

            tree_resp = await client.get(
                f"{self.base_api}/repository/tree",
                params={"path": f"{self.base_prefix}project_map/entities", "ref": self.base_branch, "per_page": 100},
                headers=self._headers(),
            )
            tree_resp.raise_for_status()

            architecture = yaml.safe_load(arch_text)
            movement = json.loads(movement_text)
            entities: dict[str, dict[str, Any]] = {}
            for item in tree_resp.json():
                if item.get("type") == "blob" and str(item.get("name", "")).endswith(".yaml"):
                    parsed = yaml.safe_load(await self._get_raw_file(client, item["path"]))
                    if isinstance(parsed, dict) and parsed.get("entity_name"):
                        entities[str(parsed["entity_name"])] = parsed

            mrs_resp = await client.get(
                f"{self.base_api}/merge_requests",
                params={"state": "opened", "per_page": 50},
                headers=self._headers(),
            )
            mrs_resp.raise_for_status()
            open_prs: list[dict[str, Any]] = list(movement.get("open_entity_prs", []))
            for mr in mrs_resp.json():
                src_branch = str(mr.get("source_branch", ""))
                if not src_branch.startswith("feature/entity-"):
                    continue
                parts = src_branch.removeprefix("feature/entity-").split("-", 1)
                domain = parts[0] if len(parts) == 2 else "unknown"
                entity_name = parts[1].replace("-", "_") if len(parts) == 2 else src_branch
                open_prs.append(
                    {
                        "request_id": f"GL-MR-{mr['iid']}",
                        "entity_name": entity_name,
                        "domain": domain,
                        "status": "open",
                        "branch": src_branch,
                        "requested_by": str(mr.get("author", {}).get("username", "bot")),
                        "summary": str(mr.get("title", "")),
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
        headers = self._headers()
        actions = [
            {"action": "create", "file_path": path, "content": content}
            for path, content in files.items()
        ]
        async with httpx.AsyncClient(timeout=30.0) as client:
            commit_resp = await client.post(
                f"{self.base_api}/repository/commits",
                headers=headers,
                json={
                    "branch": branch_name,
                    "start_branch": self.base_branch,
                    "commit_message": f"feat(db): добавить сущность {spec.domain}.{spec.entity_name} ({spec.title_ru})",
                    "actions": actions,
                },
            )
            commit_resp.raise_for_status()

            mr_resp = await client.post(
                f"{self.base_api}/merge_requests",
                headers=headers,
                json={
                    "source_branch": branch_name,
                    "target_branch": self.base_branch,
                    "title": title,
                    "description": body,
                    "remove_source_branch": True,
                },
            )
            mr_resp.raise_for_status()
            mr = mr_resp.json()
            return ProviderPRResponse(
                request_id=f"GL-MR-{mr['iid']}",
                status="open",
                branch_name=branch_name,
                pr_url=mr.get("web_url"),
            )

    async def get_pr_status(self, request_id: str) -> dict[str, Any]:
        match = re.search(r"(\d+)$", request_id)
        if not match:
            return {
                "found": False,
                "request_id": request_id,
                "message": "Ожидался идентификатор вида 'GL-MR-<номер>'.",
            }
        mr_iid = int(match.group(1))
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(f"{self.base_api}/merge_requests/{mr_iid}", headers=self._headers())
            if resp.status_code == 404:
                return {"found": False, "request_id": request_id, "message": "Merge Request не найден."}
            resp.raise_for_status()
            mr = resp.json()
            result: dict[str, Any] = {
                "found": True,
                "request_id": f"GL-MR-{mr_iid}",
                "status": mr.get("state", "unknown"),
                "title": mr.get("title", ""),
                "branch_name": mr.get("source_branch", ""),
                "updated_at": mr.get("updated_at"),
            }
            if self.config.expose_pr_url:
                result["pr_url"] = mr.get("web_url")
            else:
                result["url_hidden_by_policy"] = True
            return result
