"""Unit tests for the InferenceBackend abstraction layer (Local vs. Hosted)."""

import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import httpx

from src.inference.base import GenerationResult, InferenceBackend
from src.inference.ollama_backend import OllamaInferenceBackend
from src.inference.hosted_backend import HostedInferenceBackend
from src.inference.factory import get_inference_backend
from src.uncertainty.router import ComputeBudgetRouter
from src.models.contracts import CognitiveState, UncertaintyVector, ComputeBudgetRoute


class TestInferenceContracts(unittest.TestCase):
    """Test GenerationResult and InferenceBackend protocol."""

    def test_generation_result_defaults(self):
        res = GenerationResult(text="Hello world")
        self.assertEqual(res.text, "Hello world")
        self.assertEqual(res.backend_type, "local")
        self.assertEqual(res.finish_reason, "stop")
        self.assertEqual(res.latency_ms, 0.0)

    def test_protocol_conformance(self):
        self.assertTrue(isinstance(OllamaInferenceBackend(), InferenceBackend))
        self.assertTrue(isinstance(HostedInferenceBackend(), InferenceBackend))


class TestOllamaBackend(unittest.IsolatedAsyncioTestCase):
    """Test local Ollama inference backend."""

    async def test_ollama_backend_success(self):
        backend = OllamaInferenceBackend(base_url="http://mock-ollama:11434", model="test-model")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "response": "Support hours are 9am-5pm.",
            "prompt_eval_count": 15,
            "eval_count": 10,
            "done_reason": "stop",
        }

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_resp
            res = await backend.generate("What are your hours?", max_tokens=32)

        self.assertEqual(res.text, "Support hours are 9am-5pm.")
        self.assertEqual(res.backend_type, "local")
        self.assertEqual(res.completion_tokens, 10)
        self.assertEqual(res.prompt_tokens, 15)
        self.assertEqual(res.finish_reason, "stop")
        self.assertGreaterEqual(res.latency_ms, 0.0)

    async def test_ollama_backend_error_fallback(self):
        backend = OllamaInferenceBackend(base_url="http://unreachable:11434", model="test-model")

        with patch("httpx.AsyncClient.post", side_effect=httpx.ConnectError("Connection refused")):
            res = await backend.generate("Hello?")

        self.assertIn("assist you further", res.text)
        self.assertEqual(res.backend_type, "local")
        self.assertEqual(res.finish_reason, "fallback")


class TestHostedBackend(unittest.IsolatedAsyncioTestCase):
    """Test external OpenAI-compatible inference backend."""

    async def test_hosted_backend_success(self):
        backend = HostedInferenceBackend(
            api_key="gsk_test123",
            base_url="https://api.groq.com/openai/v1",
            model="llama-3.1-8b-instant",
        )
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [
                {
                    "message": {"content": "We can process your cancellation promptly."},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 20,
                "completion_tokens": 8,
            },
        }

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_resp
            res = await backend.generate("Cancel my order")

        self.assertEqual(res.text, "We can process your cancellation promptly.")
        self.assertEqual(res.backend_type, "hosted")
        self.assertEqual(res.prompt_tokens, 20)
        self.assertEqual(res.completion_tokens, 8)
        self.assertEqual(res.model_name, "llama-3.1-8b-instant")

        # Verify endpoint and Authorization header
        call_args = mock_post.call_args
        self.assertTrue(call_args[0][0].endswith("/chat/completions"))
        self.assertEqual(call_args[1]["headers"]["Authorization"], "Bearer gsk_test123")

    async def test_hosted_backend_error_fallback(self):
        backend = HostedInferenceBackend(api_key="invalid_key")
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_resp.text = "Unauthorized"

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
            mock_post.return_value = mock_resp
            res = await backend.generate("Hello?")

        self.assertIn("assist you further", res.text)
        self.assertEqual(res.backend_type, "hosted")
        self.assertEqual(res.finish_reason, "fallback")


class TestInferenceFactory(unittest.TestCase):
    """Test get_inference_backend factory function and strict fail-closed policies."""

    def test_factory_defaults_to_local(self):
        with patch("src.inference.factory.settings.inference_backend", "local"):
            backend = get_inference_backend(backend_type=None)
            self.assertIsInstance(backend, OllamaInferenceBackend)

    def test_factory_explicit_local(self):
        backend = get_inference_backend(backend_type="local")
        self.assertIsInstance(backend, OllamaInferenceBackend)

    def test_factory_creates_hosted_with_valid_key(self):
        backend = get_inference_backend(backend_type="hosted", api_key="test-api-key")
        self.assertIsInstance(backend, HostedInferenceBackend)
        self.assertEqual(backend.api_key, "test-api-key")

    def test_factory_hosted_missing_key_fails_closed(self):
        with patch("src.inference.factory.settings.hosted_api_key", None):
            with self.assertRaises(ValueError) as ctx:
                get_inference_backend(backend_type="hosted", api_key=None)
            self.assertIn("no valid API key was provided", str(ctx.exception))
            self.assertIn("Silent fallback", str(ctx.exception))

    def test_factory_invalid_backend_fails_closed(self):
        with self.assertRaises(ValueError) as ctx:
            get_inference_backend(backend_type="banana")
        self.assertIn("Invalid INFERENCE_BACKEND 'banana'", str(ctx.exception))
        self.assertIn("Silent fallback is disabled", str(ctx.exception))


class TestRouterWithInferenceBackend(unittest.IsolatedAsyncioTestCase):
    """Test that ComputeBudgetRouter cleanly routes with an injected InferenceBackend."""

    async def test_router_with_custom_backend(self):
        mock_backend = MagicMock(spec=InferenceBackend)
        mock_backend.generate = AsyncMock(return_value=GenerationResult(
            text="Mocked backend response for fast path.",
            latency_ms=12.5,
            prompt_tokens=10,
            completion_tokens=6,
            backend_type="hosted",
        ))

        router = ComputeBudgetRouter(backend=mock_backend)
        state = CognitiveState(
            uncertainty=UncertaintyVector(
                u_asr=0.01, u_semantic=0.01, u_acoustic=0.0, u_retrieval=0.0, u_memory=0.0,
                composite_risk=0.02, recommended_route=ComputeBudgetRoute.FAST_PATH,
            ),
            r_policy=0.0,
            caller_id="c_test",
            call_id="call_test",
        )

        res = await router.route("Hello, can you help me?", state)
        self.assertEqual(res.route_taken, ComputeBudgetRoute.FAST_PATH)
        self.assertEqual(res.response_text, "Mocked backend response for fast path.")
        mock_backend.generate.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
