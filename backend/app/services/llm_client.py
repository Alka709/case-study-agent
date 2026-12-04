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

from openai import APIError, APITimeoutError, AsyncOpenAI, RateLimitError

from app.core.config import get_settings
from app.skills.loader import SkillBundle, load_skill

logger = logging.getLogger(__name__)

# Gemini's OpenAI-compatible base URL
_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

# Request timeout and retry limits to prevent 5+ minute hanging on rate limits/timeouts
_DEFAULT_TIMEOUT = 60.0
_DEFAULT_MAX_RETRIES = 2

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
                timeout=_DEFAULT_TIMEOUT,
                max_retries=_DEFAULT_MAX_RETRIES,
            )
        else:
            if not settings.openai_api_key:
                raise ValueError(
                    "OPENAI_API_KEY is not set. "
                    "Add it to backend/.env: OPENAI_API_KEY=your-key-here"
                )
            _llm_client = AsyncOpenAI(
                api_key=settings.openai_api_key,
                timeout=_DEFAULT_TIMEOUT,
                max_retries=_DEFAULT_MAX_RETRIES,
            )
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


def _ensure_trailing_user_turn(messages: list[dict]) -> list[dict]:
    """Ensure non-system messages are non-empty and end with a 'user' turn (required by Gemini)."""
    if not messages or messages[-1].get("role") != "user":
        return list(messages) + [{"role": "user", "content": "Please proceed."}]
    return list(messages)


async def chat_completion(
    messages: list[dict],
    system_suffix: str = "",
    temperature: float = 0.3,
    max_tokens: int = 2000,
    prompt_mode: str = "full",
) -> str:
    """Run a chat completion with the Jaarvis system prompt prepended.

    Args:
        messages:      Conversation history in OpenAI message format.
        system_suffix: Extra instructions appended to the base system prompt.
        temperature:   Sampling temperature.
        max_tokens:    Maximum response tokens.
        prompt_mode:   Skill prompt scope ('full', 'interview', or 'draft').

    Returns:
        The assistant reply as a plain string.
    """
    bundle = get_skill_bundle()
    base_system = bundle.build_system_prompt(mode=prompt_mode)
    system_prompt = f"{base_system}\n\n---\n\n{system_suffix}" if system_suffix else base_system

    # Gemini's OpenAI-compatible endpoint maps system messages to system_instruction
    # and requires at least one non-system message ending with a 'user' turn.
    messages = _ensure_trailing_user_turn(messages)

    full_messages = [{"role": "system", "content": system_prompt}] + messages

    client = _get_client()
    try:
        response = await client.chat.completions.create(
            model=_active_model(),
            messages=full_messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return response.choices[0].message.content or ""
    except RateLimitError as exc:
        logger.error("Rate limit reached in chat_completion: %s", exc)
        raise RuntimeError("The AI service rate limit has been exceeded. Please check your API quota or wait before retrying.") from exc
    except APITimeoutError as exc:
        logger.error("Timeout in chat_completion: %s", exc)
        raise RuntimeError("The AI request timed out. Please try again.") from exc
    except APIError as exc:
        logger.error("API error in chat_completion: %s", exc)
        raise RuntimeError(f"AI service error: {exc.message}") from exc


async def structured_extraction(
    prompt: str,
    schema_description: str,
    temperature: float = 0.1,
    max_tokens: int = 1500,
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
    try:
        response = await client.chat.completions.create(
            model=_active_model(),
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    except (RateLimitError, APITimeoutError, APIError) as exc:
        logger.error("Structured extraction LLM call failed: %s", exc)
        return {}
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
