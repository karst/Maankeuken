from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_DOCKER_SECRETS = Path("/run/secrets")


class Settings(BaseSettings):
    """Read from the environment, .env, or Docker secrets."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        secrets_dir=_DOCKER_SECRETS if _DOCKER_SECRETS.is_dir() else None,
    )

    data_dir: Path = Path("data")
    frontend_dir: Path = Path(__file__).parents[1] / "frontend" / "dist"
    public_base_url: str = "http://localhost:8747"
    session_days: int = 60
    timezone: str = "Europe/Amsterdam"
    ocr_languages: str = "nld+eng"

    # Reading photos and videos. Without a key the app falls back to recipe data in web
    # pages, captions with clear headings, and text recognition on this machine.
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-5-6"
    # Or anything that speaks the OpenAI chat API, such as Ollama on your own network.
    ai_base_url: str | None = None
    ai_api_key: SecretStr | None = None
    ai_model: str | None = None

    # The other app. Both sides need the same token.
    maanbegroting_url: str | None = None
    maanbegroting_token: SecretStr | None = None

    @property
    def images_dir(self) -> Path:
        return self.data_dir / "images"

    @property
    def cookies_file(self) -> Path:
        """Optional browser cookies, for sites that only show videos after a login."""
        return self.data_dir / "cookies.txt"
