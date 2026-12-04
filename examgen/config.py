"""Service configuration, read from environment variables and the project's .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# examgen-agents/ (the folder that contains the examgen package)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """All runtime settings. Every field maps to an upper-case variable in .env.example."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM
    llm_provider: str = "google_genai"
    llm_model: str = ""
    google_api_key: SecretStr | None = None
    llm_max_rpm: int = Field(default=8, ge=1, le=1000)

    # Embeddings
    embeddings_provider: Literal["fastembed", "google"] = "fastembed"
    embeddings_model: str = "BAAI/bge-small-en-v1.5"

    # Storage
    data_dir: Path = Path("./data")

    # HTTP service
    agent_service_key: SecretStr = SecretStr("change-me")
    allow_no_auth: bool = False
    host: str = "127.0.0.1"
    port: int = Field(default=8100, ge=1, le=65535)
    max_concurrent_generations: int = Field(default=2, ge=1, le=32)

    # Generation
    max_revision_rounds: int = Field(default=2, ge=0, le=5)
    novelty_similar: float = Field(default=0.80, gt=0, le=1)
    novelty_too_similar: float = Field(default=0.90, gt=0, le=1)

    # Limits and logging
    max_upload_mb: int = Field(default=25, ge=1, le=500)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        if self.novelty_similar >= self.novelty_too_similar:
            raise ValueError("NOVELTY_SIMILAR must be lower than NOVELTY_TOO_SIMILAR")
        # Relative paths are resolved against the project folder, not the shell's
        # current directory, so commands behave the same wherever they are run from.
        if not self.data_dir.is_absolute():
            self.data_dir = (PROJECT_ROOT / self.data_dir).resolve()
        return self

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def registry_dir(self) -> Path:
        return self.data_dir / "registry"

    @property
    def models_dir(self) -> Path:
        """Where local embedding models are downloaded (kept inside the project)."""
        return self.data_dir / "models"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings, loaded once."""
    return Settings()
