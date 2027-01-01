"""Hosted OpenAI-compatible inference backend (opt-in acceleration provider)."""

import logging
import time
from typing import Optional
import httpx

from src.config import settings
from src.inference.base import GenerationResult, InferenceBackend

logger = logging.getLogger(__name__)


class HostedInferenceBackend(InferenceBackend):
    """External OpenAI-compatible inference provider (e.g. Groq, Cerebras, vLLM)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self.api_key = api_key or getattr(settings, "hosted_api_key", None) or ""
        self.base_url = (base_url or getattr(settings, "hosted_base_url", "https://api.groq.com/openai/v1")).rstrip("/")
        self.model = model or settings.hosted_model
        self.timeout = timeout or float(getattr(settings, "hosted_timeout", 30))

    async def generate(
        self,
        prompt: str,
        max_tokens: int = 128,
        temperature: float = 0.2,
    ) -> GenerationResult:
        """Query external OpenAI-compatible chat completions endpoint."""
        start = time.perf_counter()
        headers = {
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        # Standard OpenAI-compatible chat payload
        payload = {
            "model": self.model,
            "messages": [
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        # Qwen3 models on Groq default to "thinking" mode which may produce
        # empty content fields. Disable thinking for reliable text output.
        if "qwen" in self.model.lower() or "qwen3" in self.model.lower():
            payload["thinking"] = {"type": "disabled"}

        # These think before they answer, and the thinking counts towards max_tokens.
        if "gpt-oss" in self.model.lower():
            payload["reasoning_effort"] = "low"

        # Resolve endpoint: if base_url ends with /chat/completions, use it; otherwise append /chat/completions
        endpoint = self.base_url
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/chat/completions"

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(endpoint, json=payload, headers=headers)
                wall_ms = (time.perf_counter() - start) * 1000

                if resp.status_code == 200:
                    data = resp.json()
                    choices = data.get("choices", [])
                    text = ""
                    finish_reason = "stop"
                    if choices:
                        msg = choices[0].get("message", {})
                        text = (msg.get("content") or "").strip()
                        finish_reason = choices[0].get("finish_reason", "stop")
                        # Qwen3 thinking mode fallback: use reasoning_content if content is empty
                        if not text:
                            text = (msg.get("reasoning_content") or "").strip()
                        # Last resort: avoid empty text causing downstream errors
                        if not text:
                            text = "I'm here to help. Could you please provide more details about your request?"

                    usage = data.get("usage", {})
                    prompt_tokens = usage.get("prompt_tokens", 0)
                    completion_tokens = usage.get("completion_tokens", 0)

                    return GenerationResult(
                        text=text,
                        latency_ms=round(wall_ms, 2),
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        model_name=self.model,
                        backend_type="hosted",
                        finish_reason=finish_reason,
                        raw_response=data,
                    )
                else:
                    logger.warning(
                        "Hosted inference returned HTTP %d: %s", resp.status_code, resp.text
                    )
        except Exception as exc:
            logger.warning("Hosted inference generation failed: %s", exc)

        wall_ms = (time.perf_counter() - start) * 1000
        return GenerationResult(
            text="I understand your request. How may I assist you further?",
            latency_ms=round(wall_ms, 2),
            prompt_tokens=0,
            completion_tokens=0,
            model_name=self.model,
            backend_type="hosted",
            finish_reason="fallback",
        )
