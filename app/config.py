from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, StringConstraints, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DocumentId = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z0-9][a-z0-9_-]{0,79}$")]


class Settings(BaseSettings):
    """Local configuration loaded when the application needs it."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    google_api_key: SecretStr | None = None
    data_dir: Path = Path("data")
    default_document_id: DocumentId = "textbook"
    default_document_pdf: Path | None = None
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, gt=0)

    @field_validator("google_api_key", mode="before")
    @classmethod
    def blank_api_key_is_absent(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value
