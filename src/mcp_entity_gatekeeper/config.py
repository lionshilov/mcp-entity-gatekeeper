"""Конфигурация MCP-шлюза из переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

GatekeeperMode = Literal["sandbox", "github", "gitlab"]


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _default_repo_root() -> Path:
    # src/mcp_entity_gatekeeper/config.py -> repo root is 3 levels up
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class GatekeeperConfig:
    """Параметры подключения и политики безопасности MCP-сервера."""

    mode: GatekeeperMode
    project_root_dir: Path
    sandbox_output_dir: Path
    expose_pr_url: bool

    # GitHub (GATEKEEPER_MODE=github)
    github_token: str
    github_repo: str
    github_base_branch: str
    target_base_path: str

    # GitLab (GATEKEEPER_MODE=gitlab)
    gitlab_token: str
    gitlab_url: str
    gitlab_project_id: str
    gitlab_base_branch: str

    @classmethod
    def from_env(cls) -> GatekeeperConfig:
        repo_root = _default_repo_root()
        raw_mode = os.getenv("GATEKEEPER_MODE", "sandbox").strip().lower()
        if raw_mode not in {"sandbox", "github", "gitlab"}:
            raise ValueError(
                f"Неподдерживаемый GATEKEEPER_MODE='{raw_mode}'. Ожидается: sandbox | github | gitlab."
            )

        project_root_env = os.getenv("PROJECT_ROOT_DIR")
        project_root_dir = (
            Path(project_root_env).expanduser().resolve()
            if project_root_env
            else (repo_root / "target_backend_example").resolve()
        )

        sandbox_dir_env = os.getenv("SANDBOX_OUTPUT_DIR")
        sandbox_output_dir = (
            Path(sandbox_dir_env).expanduser().resolve()
            if sandbox_dir_env
            else (repo_root / ".sandbox_prs").resolve()
        )

        return cls(
            mode=raw_mode,  # type: ignore[arg-type]
            project_root_dir=project_root_dir,
            sandbox_output_dir=sandbox_output_dir,
            expose_pr_url=_parse_bool(os.getenv("EXPOSE_PR_URL"), default=False),
            github_token=os.getenv("GITHUB_TOKEN", "").strip(),
            github_repo=os.getenv("GITHUB_REPO", "").strip(),
            github_base_branch=os.getenv("GITHUB_BASE_BRANCH", "main").strip() or "main",
            target_base_path=os.getenv("TARGET_BASE_PATH", "").strip().strip("/"),
            gitlab_token=os.getenv("GITLAB_TOKEN", "").strip(),
            gitlab_url=os.getenv("GITLAB_URL", "https://gitlab.com").strip().rstrip("/"),
            gitlab_project_id=os.getenv("GITLAB_PROJECT_ID", "").strip(),
            gitlab_base_branch=os.getenv("GITLAB_BASE_BRANCH", "main").strip() or "main",
        )
