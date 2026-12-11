"""Application configuration loaded from environment variables.

The application intentionally starts without optional third-party credentials so
the dashboard can show a useful "setup required" screen. Production mode,
however, refuses to start when a required integration is missing.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App
    APP_ENV: str = "development"
    SECRET_KEY: str
    FRONTEND_URL: str = "http://localhost:3000"
    BACKEND_URL: str = "http://localhost:8000"
    # Accepts either a JSON array or a comma-separated list.
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Database
    DATABASE_URL: str
    SYNC_DATABASE_URL: str
    # Celery tasks call asyncio.run() per task; pooled connections would be tied
    # to a closed event loop, so workers set this to true (NullPool).
    DB_DISABLE_POOL: bool = False

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # GitHub OAuth
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    # Scopes requested at OAuth time. ``repo`` is needed to read private repos,
    # post comments, and register webhooks on the contributor's behalf.
    GITHUB_OAUTH_SCOPES: str = "read:user user:email repo"

    # GitHub Webhooks
    GITHUB_WEBHOOK_SECRET: str = ""
    WEBHOOK_DEDUP_TTL: int = 86400  # 24 hours

    # GitHub sync limits
    GITHUB_SYNC_MAX_PR_PAGES: int = 10
    SYNC_INTERVAL_MINUTES: int = 30
    WEBSITE_SYNC_INTERVAL_HOURS: int = 12
    WEBSITE_SYNC_REQUEST_DELAY_SECONDS: float = 0.25
    AUTO_SYNC_ON_STARTUP: bool = True
    IN_PROCESS_SCHEDULER_ENABLED: bool = True

    # Official program project directories
    NSOC_PROJECTS_URL: str = "https://www.nsoc.in/projects"
    NSOC_PROJECTS_API_URL: str = "https://nexus-be-7xkn.onrender.com/api/v1/projects"
    WOCS_PROJECTS_URL: str = "https://woc.codesocial.tech/projects"

    # Google Gemini (primary)
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.8-flash"
    GEMINI_FALLBACK_MODELS: str = "gemini-3.7-flash,gemini-2.5-flash,gemini-2.5-flash-lite,gemini-3.5-flash"
    GEMINI_TIMEOUT_SECONDS: float = 60.0

    # NVIDIA NIM (optional fallback when Gemini quota is exhausted)
    NVIDIA_API_KEY: str = ""
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_MODEL: str = "nvidia/nemotron-3.5-bolt-e4b"

    # Encryption key for GitHub tokens and repository webhook secrets at rest.
    ENCRYPTION_KEY: str = ""

    # Session cookie (browser auth). Access tokens/keys never reach the browser.
    SESSION_COOKIE_NAME: str = "opengit_session"
    SESSION_COOKIE_MAX_AGE: int = 60 * 60 * 24  # 24 hours
    SESSION_COOKIE_SECURE: bool = False
    SESSION_COOKIE_SAMESITE: str = "lax"

    # Celery
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # Supported programs — initial built-in slugs; additional programs can be added
    # dynamically by admins or students in the database.
    SUPPORTED_PROGRAM_SLUGS: str = "nsoc,wocs"
    MAX_STUDENT_PROGRAMS_PER_DAY: int = 5

    # Comma-separated GitHub usernames that receive the admin role on login.
    # This is the bootstrap path for the first administrator.
    ADMIN_GITHUB_USERNAMES: str = ""

    # Limits
    MAX_WEBHOOK_BYTES: int = 25 * 1024 * 1024
    MAX_ASSIGNMENT_COMMENT_LENGTH: int = 1500

    # ----- collection helpers -----

    @property
    def cors_origins(self) -> list[str]:
        value = self.ALLOWED_ORIGINS.strip()
        if not value:
            return []
        if value.startswith("["):
            import json

            try:
                parsed = json.loads(value)
                return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
        return [item.strip() for item in value.split(",") if item.strip()]

    @property
    def gemini_fallback_models(self) -> list[str]:
        return [
            item.strip()
            for item in self.GEMINI_FALLBACK_MODELS.split(",")
            if item.strip()
        ]

    @property
    def supported_program_slugs(self) -> set[str]:
        return {
            item.strip().lower()
            for item in self.SUPPORTED_PROGRAM_SLUGS.split(",")
            if item.strip()
        }

    @property
    def admin_github_usernames(self) -> set[str]:
        return {
            item.strip().lower()
            for item in self.ADMIN_GITHUB_USERNAMES.split(",")
            if item.strip()
        }

    # ----- environment / modes -----

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() == "production"

    # ----- integration availability (canonical names) -----

    @property
    def github_oauth_configured(self) -> bool:
        return bool(self.GITHUB_CLIENT_ID and self.GITHUB_CLIENT_SECRET)

    @property
    def webhook_configured(self) -> bool:
        return bool(self.GITHUB_WEBHOOK_SECRET)

    @property
    def ai_configured(self) -> bool:
        key = (self.GEMINI_API_KEY or "").strip()
        gemini_ok = bool(key and key != "your_gemini_api_key")
        nvidia_ok = bool((self.NVIDIA_API_KEY or "").strip())
        return gemini_ok or nvidia_ok

    @property
    def encryption_configured(self) -> bool:
        return bool(self.ENCRYPTION_KEY)

    # ----- backwards-compatible aliases -----

    @property
    def is_github_configured(self) -> bool:
        return self.github_oauth_configured

    @property
    def is_gemini_configured(self) -> bool:
        return self.ai_configured

    @property
    def is_encryption_configured(self) -> bool:
        return self.encryption_configured

    @property
    def is_webhook_configured(self) -> bool:
        return self.webhook_configured

    # ----- cookie security -----

    @property
    def session_cookie_secure(self) -> bool:
        return self.SESSION_COOKIE_SECURE or self.is_production

    @property
    def session_cookie_samesite(self) -> str:
        return self.SESSION_COOKIE_SAMESITE.lower()

    # ----- GitHub OAuth endpoints -----

    @property
    def GITHUB_OAUTH_AUTHORIZE_URL(self) -> str:
        return "https://github.com/login/oauth/authorize"

    @property
    def GITHUB_OAUTH_TOKEN_URL(self) -> str:
        return "https://github.com/login/oauth/access_token"

    @property
    def GITHUB_OAUTH_CALLBACK_URL(self) -> str:
        return f"{self.BACKEND_URL}/api/v1/auth/github/callback"

    def missing_production_configuration(self) -> list[str]:
        required = {
            "SECRET_KEY": self.SECRET_KEY,
            "GITHUB_CLIENT_ID": self.GITHUB_CLIENT_ID,
            "GITHUB_CLIENT_SECRET": self.GITHUB_CLIENT_SECRET,
            "GITHUB_WEBHOOK_SECRET": self.GITHUB_WEBHOOK_SECRET,
            "GEMINI_API_KEY": self.GEMINI_API_KEY,
            "ENCRYPTION_KEY": self.ENCRYPTION_KEY,
        }
        missing = [name for name, value in required.items() if not value]
        if self.is_production and not self.ADMIN_GITHUB_USERNAMES:
            missing.append("ADMIN_GITHUB_USERNAMES")
        return missing


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
