"""Провайдеры целевого репозитория (Sandbox, GitHub REST API, Self-Hosted GitLab API)."""

from mcp_entity_gatekeeper.config import GatekeeperConfig
from mcp_entity_gatekeeper.providers.base import ProviderPRResponse, RepoProvider
from mcp_entity_gatekeeper.providers.github import GitHubRepoProvider
from mcp_entity_gatekeeper.providers.gitlab import GitLabRepoProvider
from mcp_entity_gatekeeper.providers.sandbox import SandboxRepoProvider


def create_provider(config: GatekeeperConfig) -> RepoProvider:
    """Фабрика провайдера по режиму GATEKEEPER_MODE."""
    if config.mode == "sandbox":
        return SandboxRepoProvider(config)
    if config.mode == "github":
        return GitHubRepoProvider(config)
    if config.mode == "gitlab":
        return GitLabRepoProvider(config)
    raise ValueError(f"Неизвестный режим провайдера: {config.mode}")


__all__ = [
    "ProviderPRResponse",
    "RepoProvider",
    "SandboxRepoProvider",
    "GitHubRepoProvider",
    "GitLabRepoProvider",
    "create_provider",
]
