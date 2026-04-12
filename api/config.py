"""
WhatsApp RFQ/Invoice Agent — Configuration
Uses free-tier services wherever possible.
"""

from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # ─── App ──────────────────────────────────────
    app_env: str = "development"
    log_level: str = "INFO"
    conversation_ttl_hours: int = 48

    # ─── Meta WhatsApp Cloud API ──────────────────
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: str = ""
    whatsapp_verify_token: str = "rfq-agent-verify"
    whatsapp_api_version: str = "v21.0"

    # ─── Supabase ─────────────────────────────────
    supabase_url: str = ""
    supabase_key: str = ""
    supabase_service_key: str = ""

    # ─── Redis (Upstash free tier or local) ───────
    redis_url: str = "redis://localhost:6379/0"

    # ─── Mera Munshi API ──────────────────────────
    mera_munshi_base_url: str = "http://localhost:8000"
    mera_munshi_api_key: str = ""

    # ─── Invosmith API ────────────────────────────
    invosmith_base_url: str = "https://invosmith.vercel.app"
    invosmith_api_key: str = ""

    # ─── Shiprocket ───────────────────────────────
    shiprocket_email: str = ""
    shiprocket_password: str = ""

    # ─── Razorpay (UPI payment links) ─────────────
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""

    # ─── LLM (priority: Groq free → Claude paid)
    groq_api_key: str = ""
    gemini_api_key: str = ""
    anthropic_api_key: str = ""

    @property
    def whatsapp_api_url(self) -> str:
        return f"https://graph.facebook.com/{self.whatsapp_api_version}/{self.whatsapp_phone_number_id}/messages"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
