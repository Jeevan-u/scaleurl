from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ScaleURL"
    database_url: str = "postgresql+psycopg://scaleurl:scaleurl@localhost:5432/scaleurl"
    base_url: str = "http://localhost:8000"
    # 302 keeps every click passing through our server so analytics stay accurate.
    # Switch to 301 to let browsers cache the redirect (fewer server hits, less accurate analytics).
    redirect_status_code: int = 302


settings = Settings()
