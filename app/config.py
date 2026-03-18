from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql://tracker_user:tracker_password@tracker_postgres:5432/tracker_db"
    beam_api_url: str = "https://100.68.192.61/api/price-tracker"
    beam_api_key: str = "change-me"
    app_env: str = "production"
    secret_key: str = "change-me"
    app_name: str = "PriceTracker"
    gemini_api_key: str = ""

    class Config:
        env_file = ".env"


settings = Settings()
