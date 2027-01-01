"""Application configuration loaded from environment variables via Pydantic Settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the voice support agent."""

    # Speech-to-Text & VAD
    whisper_model: str = "base"
    vad_silence_threshold_ms: int = 450
    vad_energy_threshold: float = 0.5
    asr_max_prompt_tokens: int = 200

    # LLM & Inference Backend Configuration
    inference_backend: str = "local"  # "local" (Ollama on-prem, default) | "hosted" (OpenAI-compatible)
    ollama_model: str = "llama3.2:1b"
    ollama_url: str = "http://localhost:11434"
    ollama_timeout: int = 120
    llm_temperature: float = 0.7
    llm_max_tokens: int = 512

    # Hosted Backend (Opt-in acceleration, e.g. Groq, Cerebras, vLLM)
    hosted_api_key: str | None = None
    hosted_base_url: str = "https://api.groq.com/openai/v1"
    hosted_model: str = "openai/gpt-oss-20b"
    hosted_timeout: int = 30

    # Storage Paths
    chroma_db_path: str = "./data/chroma_db"
    sqlite_db_path: str = "./data/agent_memory.sqlite3"

    # Text-to-Speech
    tts_voice: str = "en-US-AriaNeural"

    # Server Configuration
    server_host: str = "127.0.0.1"   # this computer only; set STAFF_KEY before opening it to a network
    server_port: int = 8000
    allowed_origins: str = "http://localhost:8000,http://127.0.0.1:8000"   # websites that may call the API, comma separated
    staff_key: str | None = None     # needed to approve refunds from another computer
    mcp_key: str | None = None       # shared with a tool server that runs as another process
    log_level: str = "INFO"
    debug: bool = True

    # Real-time streaming settings
    enable_realtime_streaming: bool = False
    streaming_buffer_ms: int = 30   # ms per audio chunk
    max_latency_ms: int = 200       # target p95 latency budget

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


# Global settings singleton
settings = Settings()

