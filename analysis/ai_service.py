"""Independent AI creation service boundary; provider implementations register actions."""
from __future__ import annotations

from typing import Any, Callable


AIAction = Callable[..., dict[str, Any]]


class AIService:
    ACTIONS = {"extract_features", "suggest_direction", "generate_setting", "generate_outline", "generate_prose", "classify_female_relation"}

    def __init__(self) -> None:
        self._providers: dict[str, AIAction] = {}

    def register(self, action: str, provider: AIAction) -> None:
        if action not in self.ACTIONS:
            raise ValueError(f"unsupported AI action: {action}")
        self._providers[action] = provider

    def run(self, action: str, **payload: Any) -> dict[str, Any]:
        if action not in self.ACTIONS:
            raise ValueError(f"unsupported AI action: {action}")
        provider = self._providers.get(action)
        if provider is None:
            return {"status": "not_configured", "action": action, "result": None,
                    "message": "AI 服务提供方尚未配置。"}
        return {"status": "complete", "action": action, "result": provider(**payload)}


ai_service = AIService()
try:
    from analysis.deepseek_provider import register_provider
    register_provider(ai_service)
except Exception:
    # Configuration status is checked by the endpoint; startup must stay available.
    pass
