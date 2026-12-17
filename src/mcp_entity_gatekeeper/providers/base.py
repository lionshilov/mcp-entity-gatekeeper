"""Абстрактный интерфейс провайдера целевого репозитория."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from mcp_entity_gatekeeper.models import EntityDraftSpec, ProjectState


@dataclass(frozen=True)
class ProviderPRResponse:
    """Сырой ответ провайдера после создания Pull Request / Merge Request."""

    request_id: str
    status: str
    branch_name: str
    pr_url: str | None


class RepoProvider(ABC):
    """Изолированный адаптер к закрытому целевому репозиторию.

    Ограничения безопасности:
    - Читает ТОЛЬКО белый список метаданных (`project_map/*` и метаданные открытых entity-PR).
    - Пишет ТОЛЬКО сгенерированные артефакты новой сущности в отдельную ветку и открывает PR/MR.
    """

    @abstractmethod
    async def load_project_state(self) -> ProjectState:
        """Загружает Карту проекта, каталог сущностей и актуальное движение (включая живые PR)."""

    @abstractmethod
    async def create_entity_pr(
        self,
        spec: EntityDraftSpec,
        title: str,
        body: str,
        files: dict[str, str],
        branch_name: str,
    ) -> ProviderPRResponse:
        """Создаёт ветку, коммитит изолированные файлы сущности и открывает PR/MR."""

    @abstractmethod
    async def get_pr_status(self, request_id: str) -> dict[str, Any]:
        """Возвращает безопасный статус ревью заявки без раскрытия исходного кода."""
