from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    redis_url: str = "redis://localhost:6379/0"
    fotmob_web_url: str = "https://www.fotmob.com"
    fotmob_data_url: str = "https://data.fotmob.com"
    http_timeout_s: float = 20.0
    fotmob_poll_interval_seconds: float = 25.0

    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "culer_nation"

    falkordb_host: str = "localhost"
    falkordb_port: int = 6380
    falkordb_graph_name: str = "culer_nation"

    # LLM: "auto" uses Gemini when GEMINI_API_KEY is set, otherwise Ollama.
    llm_provider: Literal["auto", "gemini", "ollama"] = "auto"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_models: list[str] = ["gemini-3.5-flash", "gemini-3.1-flash-lite"]
    gemini_thinking_level: str | None = "low"   # one-line output needs little reasoning; None = model default
    gemini_timeout_s: float = 45.0
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    tts_voice: str = "en-GB-RyanNeural"
    audio_dir: Path = Path("samples/audio")
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
