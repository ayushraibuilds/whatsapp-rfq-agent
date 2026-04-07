"""
Invosmith API integration.
Generates GST-compliant invoices and returns PDF URLs.
"""

import httpx
import logging
from api.config import get_settings

logger = logging.getLogger(__name__)


class InvosmithService:
    """Interface to Invosmith invoice generation API."""

    def __init__(self):
        self.settings = get_settings()
        self.base_url = self.settings.invosmith_base_url

    async def generate_invoice(
        self,
        seller_id: str,
        buyer_name: str,
        buyer_gstin: str,
        buyer_address: str,
        line_items: list[dict],
        payment_terms: str = "Net 7 days",
        notes: str = "Order placed via WhatsApp RFQ Agent",
    ) -> dict:
        """
        Generate a GST invoice via Invosmith API.

        Args:
            seller_id: Seller's Invosmith account ID
            buyer_name: Buyer's business name
            buyer_gstin: Buyer's GSTIN (optional for non-GST)
            buyer_address: Buyer's address
            line_items: List of {description, qty, unit, rate, hsn, gst_rate}
            payment_terms: Payment terms string
            notes: Additional notes

        Returns:
            {invoice_id, pdf_url, invoice_number}
        """
        payload = {
            "type": "invoice",
            "seller_id": seller_id,
            "buyer": {
                "name": buyer_name,
                "gstin": buyer_gstin or "",
                "address": buyer_address or "",
            },
            "line_items": line_items,
            "payment_terms": payment_terms,
            "notes": notes,
        }

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.base_url}/api/generate",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self.settings.invosmith_api_key}",
                        "Content-Type": "application/json",
                    },
                    timeout=30.0,
                )
                response.raise_for_status()
                data = response.json()

                return {
                    "invoice_id": data.get("invoice_id"),
                    "pdf_url": data.get("pdf_url"),
                    "invoice_number": data.get("invoice_number"),
                }

        except httpx.HTTPError as e:
            logger.error(f"Invosmith invoice generation failed: {e}")
            return {"invoice_id": None, "pdf_url": None, "invoice_number": None}
