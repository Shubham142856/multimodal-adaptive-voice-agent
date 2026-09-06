"""Inference backend data contracts and protocol definitions."""

from typing import Any, Dict, List, Optional, Protocol, runtime_checkable
from pydantic import BaseModel, Field


class GenerationResult(BaseModel):
    """Normalized output contract from any inference backend."""
    text: str
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model_name: str = ""
    backend_type: str = "local"  # "local" | "hosted" | "mock"
    finish_reason: str = "stop"
    raw_response: Optional[Dict[str, Any]] = None


@runtime_checkable
class InferenceBackend(Protocol):
    """Protocol implemented by all LLM inference backends."""

    async def generate(
        self,
        prompt: str,
        max_tokens: int = 128,
        temperature: float = 0.2,
    ) -> GenerationResult:
        """Execute text generation and return strongly-typed GenerationResult."""
        ...
