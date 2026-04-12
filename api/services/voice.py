"""
Voice note transcription via Groq's Whisper API (free tier).
Downloads WhatsApp voice notes and transcribes to text for RFQ parsing.
"""

import httpx
import logging
import tempfile
import os
from typing import Optional
from api.config import get_settings

logger = logging.getLogger(__name__)


class WhisperService:
    """Transcribe WhatsApp voice notes using Groq's Whisper endpoint."""

    def __init__(self):
        self.settings = get_settings()

    async def download_whatsapp_media(self, media_id: str) -> Optional[bytes]:
        """Download media from Meta WhatsApp Cloud API."""
        try:
            async with httpx.AsyncClient() as client:
                # Step 1: Get media URL
                url_resp = await client.get(
                    f"https://graph.facebook.com/{self.settings.whatsapp_api_version}/{media_id}",
                    headers={"Authorization": f"Bearer {self.settings.whatsapp_access_token}"},
                    timeout=10.0,
                )
                url_resp.raise_for_status()
                media_url = url_resp.json().get("url")

                if not media_url:
                    return None

                # Step 2: Download the actual file
                media_resp = await client.get(
                    media_url,
                    headers={"Authorization": f"Bearer {self.settings.whatsapp_access_token}"},
                    timeout=30.0,
                )
                media_resp.raise_for_status()
                return media_resp.content

        except Exception as e:
            logger.error(f"WhatsApp media download failed: {e}")
            return None

    async def transcribe(self, audio_bytes: bytes, language: str = "hi") -> Optional[str]:
        """
        Transcribe audio using Groq's Whisper API.
        Groq's Whisper is free and very fast.

        Args:
            audio_bytes: Raw audio file bytes (ogg/mp3/wav)
            language: ISO-639-1 code ('hi' for Hindi, 'en' for English)

        Returns:
            Transcribed text string or None
        """
        if not self.settings.groq_api_key:
            logger.warning("Groq API key not set — cannot transcribe voice notes")
            return None

        try:
            # Write bytes to temp file (Groq API needs file upload)
            with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name

            try:
                async with httpx.AsyncClient() as client:
                    with open(tmp_path, "rb") as f:
                        response = await client.post(
                            "https://api.groq.com/openai/v1/audio/transcriptions",
                            headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                            files={"file": ("voice_note.ogg", f, "audio/ogg")},
                            data={
                                "model": "whisper-large-v3",
                                "language": language,
                                "response_format": "text",
                            },
                            timeout=30.0,
                        )
                        response.raise_for_status()
                        text = response.text.strip()

                        logger.info(f"Transcribed voice note: '{text[:80]}...'")
                        return text

            finally:
                os.unlink(tmp_path)

        except Exception as e:
            logger.error(f"Voice transcription failed: {e}")
            return None

    async def transcribe_whatsapp_voice(self, media_id: str) -> Optional[str]:
        """
        Full pipeline: download WhatsApp voice note → transcribe → return text.
        This is what gets called from the webhook handler.
        """
        audio = await self.download_whatsapp_media(media_id)
        if not audio:
            return None
        return await self.transcribe(audio)
