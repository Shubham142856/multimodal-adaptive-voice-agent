"""Application configuration loaded from environment variables via Pydantic Settings."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the voice support agent."""

    # Speech-to-Text
    whisper_model: str = "base"

    # LLM (Ollama)
    ollama_model: str = "llama3"
    ollama_url: str = "http://localhost:11434"
    ollama_timeout: int = 120
    llm_temperature: float = 0.7
    llm_max_tokens: int = 512

    # Storage Paths
    chroma_db_path: str = "./data/chroma_db"
    sqlite_db_path: str = "./data/agent_memory.sqlite3"

    # Text-to-Speech
    tts_voice: str = "en-US-AriaNeural"

    # Server Configuration
    server_host: str = "0.0.0.0"
    server_port: int = 8000
    log_level: str = "INFO"
    debug: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


# Global settings singleton
settings = Settings()
