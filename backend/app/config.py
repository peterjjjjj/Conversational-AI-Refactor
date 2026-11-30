"""Load and validate application configuration."""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# config.py lives in <project>/backend/app/, so parents[2] is the project root.
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Read CHATBOT_* environment variables and the project's optional .env file."""

    model_config = SettingsConfigDict(
        env_prefix="CHATBOT_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="Personal Voice Chatbot", min_length=1)
    database_path: Path = PROJECT_ROOT / "data" / "chatbot.db"

    @field_validator("database_path")
    @classmethod
    def resolve_database_path(cls, value: Path) -> Path:
        """Keep the database in the same place regardless of the working directory."""
        if not value.is_absolute():
            value = PROJECT_ROOT / value
        return value.resolve()
