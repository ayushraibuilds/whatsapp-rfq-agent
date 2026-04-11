"""
LLM abstraction layer — free-tier-first strategy.
Priority: Groq (Llama 3.3 70B, free) → Claude (paid fallback)
Note: Gemini SDK requires Python 3.10+, skipped for now.
"""

import logging
from api.config import get_settings

logger = logging.getLogger(__name__)


async def get_llm_response(
    system_prompt: str,
    user_message: str,
    json_mode: bool = False,
    temperature: float = 0.3,
) -> str:
    """
    Call the best available free LLM.
    Falls back: Groq → Claude
    """
    settings = get_settings()

    # Priority 1: Groq (free tier — 30 req/min, Llama 3.3 70B)
    if settings.groq_api_key:
        try:
            return await _call_groq(
                system_prompt, user_message, json_mode, temperature
            )
        except Exception as e:
            logger.warning(f"Groq call failed: {e}")

    # Priority 2: Claude (paid — only if Groq fails)
    if settings.anthropic_api_key:
        return await _call_claude(
            system_prompt, user_message, json_mode, temperature
        )

    raise RuntimeError("No LLM API key configured. Set GROQ_API_KEY in .env")


async def _call_groq(
    system_prompt: str,
    user_message: str,
    json_mode: bool,
    temperature: float,
) -> str:
    """Groq API — fastest inference, free tier."""
    from groq import AsyncGroq

    settings = get_settings()
    client = AsyncGroq(api_key=settings.groq_api_key)

    kwargs = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        "temperature": temperature,
        "max_tokens": 2048,
    }

    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    response = await client.chat.completions.create(**kwargs)
    return response.choices[0].message.content


async def _call_claude(
    system_prompt: str,
    user_message: str,
    json_mode: bool,
    temperature: float,
) -> str:
    """Claude API — paid fallback."""
    import httpx

    settings = get_settings()

    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": settings.anthropic_api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": "claude-sonnet-4-20250514",
                "max_tokens": 2048,
                "temperature": temperature,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_message}],
            },
            timeout=30.0,
        )
        data = response.json()
        return data["content"][0]["text"]
