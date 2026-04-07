"""
LLM abstraction layer — free-tier-first strategy.
Priority: Groq (Llama 3.3 70B, free) → Gemini (free) → Claude (paid fallback)
"""

from typing import Optional
from api.config import get_settings


async def get_llm_response(
    system_prompt: str,
    user_message: str,
    json_mode: bool = False,
    temperature: float = 0.3,
) -> str:
    """
    Call the best available free LLM.
    Falls back through: Groq → Gemini → Claude
    """
    settings = get_settings()

    # Priority 1: Groq (free tier — 30 req/min, Llama 3.3 70B)
    if settings.groq_api_key:
        try:
            return await _call_groq(
                system_prompt, user_message, json_mode, temperature
            )
        except Exception:
            pass  # Fall through to next provider

    # Priority 2: Gemini (free tier — 15 req/min, Gemini 2.0 Flash)
    if settings.gemini_api_key:
        try:
            return await _call_gemini(
                system_prompt, user_message, json_mode, temperature
            )
        except Exception:
            pass

    # Priority 3: Claude (paid — only if others fail)
    if settings.anthropic_api_key:
        return await _call_claude(
            system_prompt, user_message, json_mode, temperature
        )

    raise RuntimeError("No LLM API key configured. Set GROQ_API_KEY or GEMINI_API_KEY.")


async def _call_groq(
    system_prompt: str,
    user_message: str,
    json_mode: bool,
    temperature: float,
) -> str:
    """Groq API call — fastest inference, free tier available."""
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


async def _call_gemini(
    system_prompt: str,
    user_message: str,
    json_mode: bool,
    temperature: float,
) -> str:
    """Google Gemini API call — generous free tier."""
    import google.generativeai as genai

    settings = get_settings()
    genai.configure(api_key=settings.gemini_api_key)

    model = genai.GenerativeModel(
        "gemini-2.0-flash",
        system_instruction=system_prompt,
        generation_config=genai.GenerationConfig(
            temperature=temperature,
            max_output_tokens=2048,
            response_mime_type="application/json" if json_mode else "text/plain",
        ),
    )

    response = await model.generate_content_async(user_message)
    return response.text


async def _call_claude(
    system_prompt: str,
    user_message: str,
    json_mode: bool,
    temperature: float,
) -> str:
    """Claude API — paid fallback for when free tiers are exhausted."""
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
