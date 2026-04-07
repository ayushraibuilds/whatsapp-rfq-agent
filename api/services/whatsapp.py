"""
Meta WhatsApp Cloud API integration.
Handles sending messages, receiving webhooks, and media.
"""

import httpx
import logging
from typing import Optional
from api.config import get_settings

logger = logging.getLogger(__name__)


class WhatsAppService:
    """Send and receive WhatsApp messages via Meta Cloud API."""

    def __init__(self):
        self.settings = get_settings()

    async def send_text(self, to: str, text: str) -> dict:
        """Send a text message to a WhatsApp number."""
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {"preview_url": False, "body": text},
        }
        return await self._send(payload)

    async def send_document(
        self, to: str, document_url: str, filename: str, caption: str = ""
    ) -> dict:
        """Send a document (PDF invoice) to a WhatsApp number."""
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "document",
            "document": {
                "link": document_url,
                "filename": filename,
                "caption": caption,
            },
        }
        return await self._send(payload)

    async def send_interactive_buttons(
        self, to: str, body: str, buttons: list[dict]
    ) -> dict:
        """Send a message with quick-reply buttons (e.g., HAAN / NAHI)."""
        button_list = [
            {
                "type": "reply",
                "reply": {"id": btn["id"], "title": btn["title"]},
            }
            for btn in buttons[:3]  # WhatsApp allows max 3 buttons
        ]
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body},
                "action": {"buttons": button_list},
            },
        }
        return await self._send(payload)

    async def mark_read(self, message_id: str):
        """Mark a message as read (blue ticks)."""
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
        }
        return await self._send(payload)

    def parse_incoming_message(self, webhook_data: dict) -> Optional[dict]:
        """
        Extract sender phone, message text, and type from webhook payload.
        Returns None if webhook is not a user message (e.g., status update).
        """
        try:
            entry = webhook_data.get("entry", [{}])[0]
            changes = entry.get("changes", [{}])[0]
            value = changes.get("value", {})
            messages = value.get("messages", [])

            if not messages:
                return None

            msg = messages[0]
            sender = msg["from"]
            msg_type = msg["type"]
            msg_id = msg["id"]

            # Extract text based on message type
            text = ""
            if msg_type == "text":
                text = msg["text"]["body"]
            elif msg_type == "interactive":
                # Button reply
                interactive = msg.get("interactive", {})
                if "button_reply" in interactive:
                    text = interactive["button_reply"]["title"]
                elif "list_reply" in interactive:
                    text = interactive["list_reply"]["title"]
            elif msg_type == "audio":
                # Voice note — will need Whisper transcription
                text = "[VOICE_NOTE]"
                # TODO: Download media → transcribe with Whisper

            # Get contact name if available
            contacts = value.get("contacts", [{}])
            sender_name = contacts[0].get("profile", {}).get("name", "") if contacts else ""

            return {
                "sender": sender,
                "sender_name": sender_name,
                "text": text,
                "type": msg_type,
                "message_id": msg_id,
            }
        except (KeyError, IndexError) as e:
            logger.error(f"Failed to parse webhook: {e}")
            return None

    async def _send(self, payload: dict) -> dict:
        """Send request to Meta WhatsApp Cloud API."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                self.settings.whatsapp_api_url,
                headers={
                    "Authorization": f"Bearer {self.settings.whatsapp_access_token}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=15.0,
            )
            response.raise_for_status()
            return response.json()
