"""Factory for instantiating the active inference backend."""

import logging
from typing import Optional

from src.config import settings
from src.inference.base import InferenceBackend
from src.inference.ollama_backend import OllamaInferenceBackend
from src.inference.hosted_backend import HostedInferenceBackend

logger = logging.getLogger(__name__)


def get_inference_backend(
    backend_type: Optional[str] = None,
    model: Optional[str] = None,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
) -> InferenceBackend:
    """Factory function returning the configured InferenceBackend singleton or instance.

    Fail-Closed Policy:
        - None / unset: Defaults to LOCAL (Ollama) preserving air-gapped privacy.
        - 'local': Returns OllamaInferenceBackend.
        - 'hosted': Requires valid api_key and base_url; raises ValueError if missing.
        - Any unknown backend (e.g. 'banana'): Explicitly raises ValueError.
          Silent fallback to local or hosted is strictly prohibited.

    Args:
        backend_type: 'local' for Ollama, 'hosted' for OpenAI-compatible endpoint.
                      Defaults to settings.inference_backend ('local').
        model: Model name override.
        api_key: API key override for hosted backend.
        base_url: Base URL override.

    Returns:
        Configured InferenceBackend implementation.

    Raises:
        ValueError: If backend_type is unknown or hosted credentials are missing.
    """
    raw_mode = backend_type if backend_type is not None else getattr(settings, "inference_backend", "local")
    if not isinstance(raw_mode, str) or not raw_mode.strip():
        mode = "local"
    else:
        mode = raw_mode.strip().lower()

    if mode == "local":
        logger.info("Initializing LOCAL inference backend (Ollama)")
        return OllamaInferenceBackend(base_url=base_url, model=model)

    if mode == "hosted":
        effective_key = api_key or getattr(settings, "hosted_api_key", None)
        if not effective_key or not str(effective_key).strip():
            raise ValueError(
                "Hosted inference backend requested, but no valid API key was provided. "
                "Set HOSTED_API_KEY in .env or pass api_key explicitly. "
                "Silent fallback to local backend is disabled for compliance and privacy integrity."
            )
        effective_url = base_url or getattr(settings, "hosted_base_url", "https://api.groq.com/openai/v1")
        if not effective_url or not str(effective_url).strip():
            raise ValueError("Hosted inference backend requires a non-empty base_url.")

        logger.info("Initializing HOSTED inference backend (OpenAI-compatible)")
        return HostedInferenceBackend(
            api_key=effective_key,
            base_url=effective_url,
            model=model,
        )

    raise ValueError(
        f"Invalid INFERENCE_BACKEND '{mode}'. Supported backends are 'local' or 'hosted'. "
        "Silent fallback is disabled."
    )
