from typing import Dict, Type
from app.services.adapters.base import BasePlatformAdapter
from app.services.adapters.github_adapter import GitHubAdapter
from app.services.adapters.codeforces_adapter import CodeforcesAdapter
from app.services.adapters.leetcode_adapter import LeetCodeAdapter
from app.services.adapters.kaggle_adapter import KaggleAdapter
from app.services.adapters.codechef_adapter import CodeChefAdapter
from app.services.adapters.hackerrank_adapter import HackerRankAdapter
from app.services.adapters.linkedin_adapter import LinkedInAdapter
from app.services.adapters.generic_adapter import GenericWebsiteAdapter


class AdapterRegistry:
    """Dynamic registry mapping platform identifiers to BasePlatformAdapter instances."""

    def __init__(self) -> None:
        self._adapters: Dict[str, BasePlatformAdapter] = {}

    def register(self, adapter_cls: Type[BasePlatformAdapter]) -> None:
        instance = adapter_cls()
        self._adapters[instance.platform_name] = instance

    def get(self, platform: str) -> BasePlatformAdapter:
        if platform in self._adapters:
            return self._adapters[platform]
        return self._adapters["generic"]

    def list_platforms(self) -> list[dict]:
        return [
            {
                "platform": a.platform_name,
                "display_name": a.display_name,
                "supports_official_api": a.supports_official_api,
                "supports_ownership_challenge": a.supports_ownership_challenge,
            }
            for a in self._adapters.values()
        ]


def get_default_registry() -> AdapterRegistry:
    registry = AdapterRegistry()
    for adapter_cls in (
        GitHubAdapter,
        CodeforcesAdapter,
        LeetCodeAdapter,
        KaggleAdapter,
        CodeChefAdapter,
        HackerRankAdapter,
        LinkedInAdapter,
        GenericWebsiteAdapter,
    ):
        registry.register(adapter_cls)
    return registry
