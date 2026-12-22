from __future__ import annotations

from ..config import Settings
from .base import FallbackRequest, ModelAdapter, ModelError


def get_adapter(settings: Settings) -> ModelAdapter:
    if settings.model_backend == "mock":
        from .mock import MockAdapter
        return MockAdapter()
    if settings.model_backend == "claude":
        from .claude_api import ClaudeAPIAdapter
        return ClaudeAPIAdapter(settings.model, settings.effort)
    raise ValueError(f"Unknown FRIME_MODEL_BACKEND: {settings.model_backend}")


__all__ = ["FallbackRequest", "ModelAdapter", "ModelError", "get_adapter"]
