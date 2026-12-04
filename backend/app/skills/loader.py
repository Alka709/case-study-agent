"""Load Jaarvis skill and reference files at runtime.

The agent system prompt is assembled from SKILL.md and all reference files
so the LLM always operates with current brand, voice and template guidance.

Missing files are reported rather than silently replaced.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.core.config import get_settings


@dataclass
class SkillBundle:
    """Container for all loaded skill content."""

    skill_md: str
    brand_context: str
    brand_messaging: str
    brand_voice: str
    case_study_template: str
    seo_audit_integration: str
    image_brief_guide: str
    missing_files: list[str]

    def build_system_prompt(self, mode: str = "full") -> str:
        """Assemble the LLM system prompt from skill + references.

        Args:
            mode:
              - "full": all 7 skill & reference sections (default, backward compatible).
              - "interview": core mission/voice + Phase 1 interview rules only.
              - "draft": brand context, messaging, voice, and case study template only
                (excludes interview/checkpoint rules, JSON-LD audit notes, and image briefs
                handled deterministically in Python).
        """
        if mode == "interview":
            interview_skill = self.skill_md.split("### Phase 2:")[0].strip() if self.skill_md else ""
            if "### Phase 1:" in interview_skill:
                interview_skill = "### Phase 1: " + interview_skill.split("### Phase 1:", 1)[1].strip()
            sections = [
                ("# SKILL INSTRUCTIONS", interview_skill),
                ("# BRAND CONTEXT", self.brand_context),
                ("# BRAND VOICE GUIDE", self.brand_voice),
            ]
        elif mode == "draft":
            # Strip other clients' proof-point examples (Level 3/4) from brand_messaging
            # so they cannot contaminate a new client's case study draft.
            messaging = self.brand_messaging or ""
            if "**Level 3: Key messages**" in messaging and "## 05 Audience-specific messaging" in messaging:
                before_proof = messaging.split("**Level 3: Key messages**", 1)[0].rstrip()
                after_proof = "## 05 Audience-specific messaging" + messaging.split("## 05 Audience-specific messaging", 1)[1]
                messaging = f"{before_proof}\n\n{after_proof}"
            sections = [
                ("# BRAND CONTEXT", self.brand_context),
                ("# BRAND MESSAGING", messaging),
                ("# BRAND VOICE GUIDE", self.brand_voice),
                ("# CASE STUDY TEMPLATE", self.case_study_template),
            ]
        else:
            sections = [
                ("# SKILL INSTRUCTIONS", self.skill_md),
                ("# BRAND CONTEXT", self.brand_context),
                ("# BRAND MESSAGING", self.brand_messaging),
                ("# BRAND VOICE GUIDE", self.brand_voice),
                ("# CASE STUDY TEMPLATE", self.case_study_template),
                ("# SEO & AUDIT INTEGRATION GUIDELINES", self.seo_audit_integration),
                ("# VISUAL ASSET & IMAGE BRIEFING GUIDELINES", self.image_brief_guide),
            ]
        parts: list[str] = []
        for heading, content in sections:
            if content:
                parts.append(f"{heading}\n\n{content}")
        if self.missing_files:
            parts.append(
                "## ⚠️ MISSING REFERENCE FILES\n"
                + "\n".join(f"- {f}" for f in self.missing_files)
                + "\n\nReport these missing files to the user rather than substituting content."
            )
        return "\n\n---\n\n".join(parts)


def _read(path: Path) -> tuple[str, Optional[str]]:
    """Return (content, None) on success or ('', path_str) on failure."""
    try:
        return path.read_text(encoding="utf-8"), None
    except FileNotFoundError:
        return "", str(path)


def load_skill() -> SkillBundle:
    """Read all skill and reference files from disk."""
    s = get_settings()
    missing: list[str] = []

    def r(path: Path) -> str:
        content, err = _read(path)
        if err:
            missing.append(err)
        return content

    return SkillBundle(
        skill_md=r(s.skill_md_path),
        brand_context=r(s.brand_context_path),
        brand_messaging=r(s.brand_messaging_path),
        brand_voice=r(s.brand_voice_path),
        case_study_template=r(s.case_study_template_path),
        seo_audit_integration=r(s.seo_audit_integration_path),
        image_brief_guide=r(s.image_brief_guide_path),
        missing_files=missing,
    )
