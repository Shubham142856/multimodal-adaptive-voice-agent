"""Local Ollama inference backend (default on-prem / air-gapped provider)."""

import logging
import time
from typing import Optional
import httpx

from src.config import settings
from src.inference.base import GenerationResult, InferenceBackend

logger = logging.getLogger(__name__)


class OllamaInferenceBackend(InferenceBackend):
    """Local inference provider communicating with Ollama over HTTP."""

    def __init__(
        self,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self.model = model or settings.ollama_model
        self.base_url = (base_url or settings.ollama_url).rstrip("/")
        self.timeout = timeout or float(settings.ollama_timeout)

    async def generate(
        self,
        prompt: str,
        max_tokens: int = 128,
        temperature: float = 0.2,
    ) -> GenerationResult:
        """Query local Ollama instance with timeout and structured telemetry extraction."""
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.base_url}/api/generate",
                    json={
                        "model": self.model,
                        "prompt": prompt,
                        "stream": False,
                        "options": {
                            "temperature": temperature,
                            "num_predict": max_tokens,
                        },
                    },
                )
                wall_ms = (time.perf_counter() - start) * 1000

                if resp.status_code == 200:
                    data = resp.json()
                    text = data.get("response", "").strip()
                    eval_count = data.get("eval_count", 0)
                    prompt_eval_count = data.get("prompt_eval_count", 0)
                    done_reason = data.get("done_reason", "stop")

                    return GenerationResult(
                        text=text,
                        latency_ms=round(wall_ms, 2),
                        prompt_tokens=prompt_eval_count,
                        completion_tokens=eval_count,
                        model_name=self.model,
                        backend_type="local",
                        finish_reason=done_reason,
                        raw_response=data,
                    )
                else:
                    logger.warning(
                        "Ollama returned HTTP %d: %s", resp.status_code, resp.text
                    )
        except Exception as exc:
            logger.warning("Ollama generation failed: %s", exc)

        wall_ms = (time.perf_counter() - start) * 1000
        return GenerationResult(
            text="I understand your request. How may I assist you further?",
            latency_ms=round(wall_ms, 2),
            prompt_tokens=0,
            completion_tokens=0,
            model_name=self.model,
            backend_type="local",
            finish_reason="fallback",
        )
