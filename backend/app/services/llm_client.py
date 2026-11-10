"""LLM client — supports Google Gemini and OpenAI.

Gemini is accessed via its OpenAI-compatible REST endpoint so the same
`openai` SDK works for both providers.  Set `LLM_PROVIDER=gemini` (default)
or `LLM_PROVIDER=openai` in your .env.

All prompts pass through here so LLM concerns are isolated from
business logic.  The skill system prompt is loaded once and cached.
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from openai import AsyncOpenAI

from app.core.config import get_settings
from app.skills.loader import SkillBundle, load_skill

logger = logging.getLogger(__name__)

# Gemini's OpenAI-compatible base URL
_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

_skill_bundle: Optional[SkillBundle] = None
_llm_client: Optional[AsyncOpenAI] = None


def _get_client() -> AsyncOpenAI:
    """Return a cached AsyncOpenAI client configured for the active provider."""
    global _llm_client
    if _llm_client is None:
        settings = get_settings()
        if settings.llm_provider == "gemini":
            if not settings.gemini_api_key:
                raise ValueError(
                    "GEMINI_API_KEY is not set. "
                    "Add it to backend/.env: GEMINI_API_KEY=your-key-here"
                )
            _llm_client = AsyncOpenAI(
                api_key=settings.gemini_api_key,
                base_url=_GEMINI_BASE_URL,
            )
        else:
            if not settings.openai_api_key:
                raise ValueError(
                    "OPENAI_API_KEY is not set. "
                    "Add it to backend/.env: OPENAI_API_KEY=your-key-here"
                )
            _llm_client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _llm_client


def _active_model() -> str:
    settings = get_settings()
    if settings.llm_provider == "gemini":
        return settings.gemini_model
    return settings.openai_model


def get_skill_bundle() -> SkillBundle:
    global _skill_bundle
    if _skill_bundle is None:
        _skill_bundle = load_skill()
    return _skill_bundle


async def chat_completion(
    messages: list[dict],
    system_suffix: str = "",
    temperature: float = 0.3,
    max_tokens: int = 2000,
) -> str:
    """Run a chat completion with the Jaarvis system prompt prepended.

    Args:
        messages:      Conversation history in OpenAI message format.
        system_suffix: Extra instructions appended to the base system prompt.
        temperature:   Sampling temperature.
        max_tokens:    Maximum response tokens.

    Returns:
        The assistant reply as a plain string.
    """
    bundle = get_skill_bundle()
    base_system = bundle.build_system_prompt()
    system_prompt = f"{base_system}\n\n---\n\n{system_suffix}" if system_suffix else base_system

    full_messages = [{"role": "system", "content": system_prompt}] + messages

    client = _get_client()
    response = await client.chat.completions.create(
        model=_active_model(),
        messages=full_messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content or ""


async def structured_extraction(
    prompt: str,
    schema_description: str,
    temperature: float = 0.1,
) -> dict:
    """Extract structured data from a prompt and return it as a dict.

    The LLM is instructed to return only valid JSON.
    Falls back to an empty dict on any parse failure.
    """
    messages = [
        {
            "role": "system",
            "content": (
                "You are a structured data extraction assistant. "
                "Extract information from the user message and return ONLY valid JSON. "
                "Do not include any explanation, markdown code fences, or preamble. "
                "Return an empty JSON object {} if nothing can be extracted.\n\n"
                f"Schema to populate:\n{schema_description}"
            ),
        },
        {"role": "user", "content": prompt},
    ]

    client = _get_client()
    response = await client.chat.completions.create(
        model=_active_model(),
        messages=messages,
        temperature=temperature,
        max_tokens=1000,
    )
    raw = (response.choices[0].message.content or "{}").strip()

    # Strip markdown fences if the model wrapped its JSON in them
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Structured extraction returned non-JSON: %s", raw[:200])
        return {}
