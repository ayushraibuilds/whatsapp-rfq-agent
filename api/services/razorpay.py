"""
Razorpay UPI payment link generation.
Embeds payment links in WhatsApp order confirmations.
Free: no monthly charge, only 2% per transaction.
"""

import httpx
import logging
from typing import Optional
from api.config import get_settings

logger = logging.getLogger(__name__)

RAZORPAY_API = "https://api.razorpay.com/v1"


class RazorpayService:
    """Generate UPI payment links for order confirmations."""

    def __init__(self):
        self.settings = get_settings()

    @property
    def _auth(self):
        return (self.settings.razorpay_key_id, self.settings.razorpay_key_secret)

    @property
    def _configured(self):
        return bool(self.settings.razorpay_key_id and self.settings.razorpay_key_secret)

    async def create_payment_link(
        self,
        amount: float,
        buyer_name: str,
        buyer_phone: str,
        description: str,
        reference_id: str,
        expire_minutes: int = 1440,  # 24 hours
    ) -> Optional[dict]:
        """
        Create a Razorpay payment link with UPI support.

        Args:
            amount: Amount in INR (will be converted to paise)
            buyer_name: Buyer's name for the payment page
            buyer_phone: Buyer's phone (for UPI auto-fill)
            description: Order description
            reference_id: Your internal order/invoice ID
            expire_minutes: Link expiry in minutes

        Returns:
            {
                "payment_link_id": str,
                "short_url": str,      # e.g., https://rzp.io/i/abc123
                "amount": float,
                "status": "created"
            }
        """
        if not self._configured:
            logger.warning("Razorpay not configured — skipping payment link")
            return None

        payload = {
            "amount": int(amount * 100),  # Convert to paise
            "currency": "INR",
            "accept_partial": False,
            "description": description[:255],
            "reference_id": reference_id,
            "expire_by": int(__import__("time").time()) + (expire_minutes * 60),
            "customer": {
                "name": buyer_name or "Buyer",
                "contact": f"+91{buyer_phone[-10:]}" if buyer_phone else "",
            },
            "notify": {
                "sms": False,  # We send via WhatsApp ourselves
                "email": False,
            },
            "options": {
                "checkout": {
                    "method": {
                        "upi": True,
                        "card": True,
                        "netbanking": True,
                        "wallet": False,
                    }
                }
            },
            "notes": {
                "source": "whatsapp-rfq-agent",
                "reference_id": reference_id,
            },
        }

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{RAZORPAY_API}/payment_links",
                    json=payload,
                    auth=self._auth,
                    timeout=15.0,
                )
                response.raise_for_status()
                data = response.json()

                return {
                    "payment_link_id": data.get("id"),
                    "short_url": data.get("short_url"),
                    "amount": amount,
                    "status": data.get("status", "created"),
                }

        except httpx.HTTPError as e:
            logger.error(f"Razorpay payment link creation failed: {e}")
            return None

    async def check_payment_status(self, payment_link_id: str) -> Optional[dict]:
        """Check if a payment link has been paid."""
        if not self._configured:
            return None

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{RAZORPAY_API}/payment_links/{payment_link_id}",
                    auth=self._auth,
                    timeout=10.0,
                )
                response.raise_for_status()
                data = response.json()

                return {
                    "status": data.get("status"),  # created, partially_paid, paid, expired, cancelled
                    "amount_paid": data.get("amount_paid", 0) / 100,
                    "payments": data.get("payments", []),
                }

        except httpx.HTTPError as e:
            logger.error(f"Razorpay status check failed: {e}")
            return None
