"""Inference backend abstraction layer supporting local and hosted providers."""

from src.inference.base import GenerationResult, InferenceBackend
from src.inference.ollama_backend import OllamaInferenceBackend
from src.inference.hosted_backend import HostedInferenceBackend
from src.inference.factory import get_inference_backend

__all__ = [
    "GenerationResult",
    "InferenceBackend",
    "OllamaInferenceBackend",
    "HostedInferenceBackend",
    "get_inference_backend",
]
