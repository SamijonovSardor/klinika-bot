import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_chat_id: int | None
    llm_provider: str
    gemini_api_key: str
    gemini_model: str
    gemini_fallback_model: str
    ollama_url: str
    ollama_model: str
    db_path: str
    domain: str
    meta_pixel_id: str
    meta_capi_token: str
    meta_test_event_code: str
    meta_api_version: str
    meta_currency: str

    @property
    def webapp_url(self) -> str:
        return f"https://{self.domain}/app"

    @classmethod
    def from_env(cls) -> "Config":
        admin = _env("ADMIN_CHAT_ID")
        cfg = cls(
            bot_token=_env("BOT_TOKEN"),
            admin_chat_id=int(admin) if admin else None,
            llm_provider=_env("LLM_PROVIDER", "gemini").lower(),
            gemini_api_key=_env("GEMINI_API_KEY"),
            gemini_model=_env("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            gemini_fallback_model=_env("GEMINI_FALLBACK_MODEL", "gemini-3.1-flash-lite"),
            ollama_url=_env("OLLAMA_URL", "http://ollama:11434").rstrip("/"),
            ollama_model=_env("OLLAMA_MODEL", "qwen2.5:3b"),
            db_path=_env("DB_PATH", "/app/data/klinika.db"),
            domain=_env("DOMAIN"),
            meta_pixel_id=_env("META_PIXEL_ID"),
            meta_capi_token=_env("META_CAPI_TOKEN"),
            meta_test_event_code=_env("META_TEST_EVENT_CODE"),
            meta_api_version=_env("META_API_VERSION", "v24.0"),
            meta_currency=_env("META_CURRENCY", "UZS"),
        )
        if not cfg.domain:
            raise SystemExit("DOMAIN .env faylida yo'q (Mini App uchun kerak)")
        if not cfg.bot_token:
            raise SystemExit("BOT_TOKEN .env faylida yo'q")
        if cfg.llm_provider == "gemini" and not cfg.gemini_api_key:
            raise SystemExit("LLM_PROVIDER=gemini, lekin GEMINI_API_KEY bo'sh")
        return cfg
