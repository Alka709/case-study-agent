"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


# Resolve the .agents skill directory relative to this file so the
# application can load skill and reference files at runtime without
# hard-coding absolute paths.
_REPO_ROOT = Path(__file__).resolve().parents[3]  # …/case study agent
_SKILL_ROOT = _REPO_ROOT / ".agents" / "skills" / "jaarvis-case-study-agent"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[2] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM
    # For Gemini: set llm_provider=gemini and gemini_api_key.
    # For OpenAI: set llm_provider=openai and openai_api_key.
    llm_provider: str = "gemini"  # "openai" | "gemini"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"  # or gemini-1.5-pro, gemini-2.5-flash, etc.

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/case_studies.db"

    # External integrations
    keyword_planner_url: str = "http://localhost:8001"

    # CORS
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Skill paths (resolved at import time — no env override needed)
    skill_root: Path = _SKILL_ROOT
    skill_md_path: Path = _SKILL_ROOT / "SKILL.md"
    brand_context_path: Path = _SKILL_ROOT / "references" / "brand-context.md"
    brand_messaging_path: Path = _SKILL_ROOT / "references" / "brand-messaging.md"
    brand_voice_path: Path = _SKILL_ROOT / "references" / "brand-voice.md"
    case_study_template_path: Path = _SKILL_ROOT / "references" / "case-study-template.md"
    seo_audit_integration_path: Path = _SKILL_ROOT / "references" / "seo-audit-integration.md"
    image_brief_guide_path: Path = _SKILL_ROOT / "references" / "image-brief-guide.md"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
