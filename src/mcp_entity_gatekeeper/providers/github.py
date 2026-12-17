"""Боевой провайдер GitHub REST API (Zero-Disk-Clone через Git Data API).

Особенности безопасности:
1. Контейнер MCP НЕ выполняет `git clone` закрытого репозитория на диск.
2. Читает только разрешённые метаданные `project_map/*` и список открытых entity-PR.
3. Создаёт ветку, blob/tree/commit и Pull Request через сервисный токен (GITHUB_TOKEN),
   который полностью изолирован от пользователя чата с локальной Llama.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx
import yaml

from mcp_entity_gatekeeper.config import GatekeeperConfig
from mcp_entity_gatekeeper.models import EntityDraftSpec, ProjectState
from mcp_entity_gatekeeper.providers.base import ProviderPRResponse, RepoProvider

ENTITY_BRANCH_RE = re.compile(r"^feature/entity-([a-z0-9_]+)-([a-z0-9_-]+)$")


class GitHubRepoProvider(RepoProvider):
    """Интеграция с закрытым репозиторием GitHub через REST API v3."""

    API_BASE = "https://api.github.com"

    def __init__(self, config: GatekeeperConfig) -> None:
        if not config.github_token:
            raise ValueError("Для режима GATEKEEPER_MODE=github необходимо задать переменную GITHUB_TOKEN.")
        if not config.github_repo or "/" not in config.github_repo:
            raise ValueError(
                "Для режима GATEKEEPER_MODE=github задайте GITHUB_REPO в формате 'owner/repo'."
            )
        self.config = config
        self.repo = config.github_repo
        self.base_branch = config.github_base_branch
        self.base_prefix = f"{config.target_base_path}/" if config.target_base_path else ""

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.config.github_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "mcp-entity-gatekeeper/0.1.0",
        }

    async def _get_file_text(self, client: httpx.AsyncClient, repo_path: str) -> str:
        url = f"{self.API_BASE}/repos/{self.repo}/contents/{repo_path}"
        resp = await client.get(url, params={"ref": self.base_branch}, headers=self._headers())
        resp.raise_for_status()
        payload = resp.json()
        raw = base64.b64decode(payload["content"]).decode("utf-8")
        return raw

    async def _list_directory(self, client: httpx.AsyncClient, repo_dir: str) -> list[dict[str, Any]]:
        url = f"{self.API_BASE}/repos/{self.repo}/contents/{repo_dir}"
        resp = await client.get(url, params={"ref": self.base_branch}, headers=self._headers())
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, list) else []

    async def load_project_state(self) -> ProjectState:
        async with httpx.AsyncClient(timeout=30.0) as client:
            arch_text = await self._get_file_text(client, f"{self.base_prefix}project_map/architecture.yaml")
            movement_text = await self._get_file_text(client, f"{self.base_prefix}project_map/movement.json")
            entity_entries = await self._list_directory(client, f"{self.base_prefix}project_map/entities")

            architecture = yaml.safe_load(arch_text)
            movement = json.loads(movement_text)

            entities: dict[str, dict[str, Any]] = {}
            for entry in entity_entries:
                if entry.get("type") == "file" and str(entry.get("name", "")).endswith(".yaml"):
                    yaml_text = await self._get_file_text(client, entry["path"])
                    parsed = yaml.safe_load(yaml_text)
                    if isinstance(parsed, dict) and parsed.get("entity_name"):
                        entities[str(parsed["entity_name"])] = parsed

            # Живые открытые PR из GitHub API -> обогащаем «Движение проекта» в реальном времени
            pulls_resp = await client.get(
                f"{self.API_BASE}/repos/{self.repo}/pulls",
                params={"state": "open", "per_page": 50},
                headers=self._headers(),
            )
            pulls_resp.raise_for_status()
            open_prs: list[dict[str, Any]] = list(movement.get("open_entity_prs", []))
            known_entities = {pr.get("entity_name") for pr in open_prs}

            for pr in pulls_resp.json():
                head_ref = str(pr.get("head", {}).get("ref", ""))
                if not head_ref.startswith("feature/entity-"):
                    continue
                # Парсим домен и имя сущности из имени ветки feature/entity-<domain>-<entity_slug>
                match = ENTITY_BRANCH_RE.match(head_ref)
                domain = match.group(1) if match else "unknown"
                raw_slug = match.group(2) if match else head_ref
                # Убираем возможный 6-символьный суффикс уникальности, если добавлялся
                entity_name = raw_slug.replace("-", "_")
                if entity_name in known_entities:
                    continue
                open_prs.append(
                    {
                        "request_id": f"GH-PR-{pr['number']}",
                        "entity_name": entity_name,
                        "domain": domain,
                        "status": "draft" if pr.get("draft") else "open",
                        "branch": head_ref,
                        "requested_by": str(pr.get("user", {}).get("login", "bot")),
                        "summary": str(pr.get("title", "")),
                        "ai_note": f"Актуальный открытый Pull Request #{pr['number']} в целевом репозитории.",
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
        async with httpx.AsyncClient(timeout=30.0) as client:
            # 1. Получаем SHA последнего коммита базовой ветки
            ref_resp = await client.get(
                f"{self.API_BASE}/repos/{self.repo}/git/ref/heads/{self.base_branch}",
                headers=headers,
            )
            ref_resp.raise_for_status()
            base_commit_sha = ref_resp.json()["object"]["sha"]

            commit_resp = await client.get(
                f"{self.API_BASE}/repos/{self.repo}/git/commits/{base_commit_sha}",
                headers=headers,
            )
            commit_resp.raise_for_status()
            base_tree_sha = commit_resp.json()["tree"]["sha"]

            # 2. Создаём Git Blobs для каждого сгенерированного файла
            tree_items: list[dict[str, str]] = []
            for path, content in files.items():
                blob_resp = await client.post(
                    f"{self.API_BASE}/repos/{self.repo}/git/blobs",
                    headers=headers,
                    json={"content": content, "encoding": "utf-8"},
                )
                blob_resp.raise_for_status()
                tree_items.append(
                    {
                        "path": path,
                        "mode": "100644",
                        "type": "blob",
                        "sha": blob_resp.json()["sha"],
                    }
                )

            # 3. Создаём новое дерево на базе base_tree_sha
            tree_resp = await client.post(
                f"{self.API_BASE}/repos/{self.repo}/git/trees",
                headers=headers,
                json={"base_tree": base_tree_sha, "tree": tree_items},
            )
            tree_resp.raise_for_status()
            new_tree_sha = tree_resp.json()["sha"]

            # 4. Создаём коммит
            new_commit_resp = await client.post(
                f"{self.API_BASE}/repos/{self.repo}/git/commits",
                headers=headers,
                json={
                    "message": f"feat(db): добавить сущность {spec.domain}.{spec.entity_name} ({spec.title_ru})",
                    "tree": new_tree_sha,
                    "parents": [base_commit_sha],
                },
            )
            new_commit_resp.raise_for_status()
            new_commit_sha = new_commit_resp.json()["sha"]

            # 5. Создаём ветку
            create_ref_resp = await client.post(
                f"{self.API_BASE}/repos/{self.repo}/git/refs",
                headers=headers,
                json={"ref": f"refs/heads/{branch_name}", "sha": new_commit_sha},
            )
            create_ref_resp.raise_for_status()

            # 6. Открываем Pull Request
            pr_resp = await client.post(
                f"{self.API_BASE}/repos/{self.repo}/pulls",
                headers=headers,
                json={
                    "title": title,
                    "body": body,
                    "head": branch_name,
                    "base": self.base_branch,
                },
            )
            pr_resp.raise_for_status()
            pr_data = pr_resp.json()
            pr_number = pr_data["number"]
            return ProviderPRResponse(
                request_id=f"GH-PR-{pr_number}",
                status="open",
                branch_name=branch_name,
                pr_url=pr_data.get("html_url"),
            )

    async def get_pr_status(self, request_id: str) -> dict[str, Any]:
        match = re.search(r"(\d+)$", request_id)
        if not match:
            return {
                "found": False,
                "request_id": request_id,
                "message": "Ожидался идентификатор вида 'GH-PR-<номер>'.",
            }
        pr_number = int(match.group(1))
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{self.API_BASE}/repos/{self.repo}/pulls/{pr_number}",
                headers=self._headers(),
            )
            if resp.status_code == 404:
                return {"found": False, "request_id": request_id, "message": "Pull Request не найден."}
            resp.raise_for_status()
            pr = resp.json()
            status = "merged" if pr.get("merged") else pr.get("state", "unknown")
            result: dict[str, Any] = {
                "found": True,
                "request_id": f"GH-PR-{pr_number}",
                "status": status,
                "title": pr.get("title", ""),
                "branch_name": pr.get("head", {}).get("ref", ""),
                "comments_count": pr.get("comments", 0) + pr.get("review_comments", 0),
                "updated_at": pr.get("updated_at"),
            }
            if self.config.expose_pr_url:
                result["pr_url"] = pr.get("html_url")
            else:
                result["url_hidden_by_policy"] = True
            return result
