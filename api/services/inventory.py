"""
Mera Munshi inventory integration.
Calls existing Mera Munshi API for stock checks and inventory updates.
"""

import httpx
import logging
from typing import Optional
from api.config import get_settings
from api.models.schemas import InventoryCheckResult

logger = logging.getLogger(__name__)


class InventoryService:
    """Interface to Mera Munshi inventory management API."""

    def __init__(self):
        self.settings = get_settings()
        self.base_url = self.settings.mera_munshi_base_url

    async def check_stock(
        self, seller_id: str, product_name: str, requested_qty: float
    ) -> InventoryCheckResult:
        """
        Check product availability in Mera Munshi.
        Returns availability status with partial fill detection.
        """
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.base_url}/api/inventory/check",
                    params={
                        "seller_id": seller_id,
                        "product": product_name,
                        "qty": requested_qty,
                    },
                    headers={"Authorization": f"Bearer {self.settings.mera_munshi_api_key}"},
                    timeout=10.0,
                )
                response.raise_for_status()
                data = response.json()

                qty_available = data.get("qty_available", 0)
                shortfall_pct = max(0, (requested_qty - qty_available) / requested_qty * 100) if requested_qty > 0 else 0

                return InventoryCheckResult(
                    available=qty_available >= requested_qty,
                    qty_available=qty_available,
                    cost_price=data.get("cost_price", 0),
                    unit=data.get("unit", "kg"),
                    product_id=data.get("product_id", ""),
                    product_name=data.get("product_name", product_name),
                    partial_fill=0 < qty_available < requested_qty,
                    shortfall_pct=round(shortfall_pct, 1),
                )

        except httpx.HTTPError as e:
            logger.error(f"Mera Munshi inventory check failed: {e}")
            return InventoryCheckResult(
                available=False,
                qty_available=0,
                cost_price=0,
                unit="kg",
                product_id="",
                product_name=product_name,
            )

    async def decrement_stock(
        self, seller_id: str, product_id: str, quantity: float
    ) -> bool:
        """Decrement inventory after order confirmation."""
        try:
            async with httpx.AsyncClient() as client:
                response = await client.patch(
                    f"{self.base_url}/api/inventory/decrement",
                    json={
                        "seller_id": seller_id,
                        "product_id": product_id,
                        "quantity": quantity,
                    },
                    headers={"Authorization": f"Bearer {self.settings.mera_munshi_api_key}"},
                    timeout=10.0,
                )
                response.raise_for_status()
                return True
        except httpx.HTTPError as e:
            logger.error(f"Inventory decrement failed: {e}")
            return False

    async def get_product_catalog(self, seller_id: str) -> list[str]:
        """Get list of product names for a seller (for RFQ matching)."""
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.base_url}/api/inventory/products",
                    params={"seller_id": seller_id},
                    headers={"Authorization": f"Bearer {self.settings.mera_munshi_api_key}"},
                    timeout=10.0,
                )
                response.raise_for_status()
                data = response.json()
                return [p["name"] for p in data.get("products", [])]
        except httpx.HTTPError:
            return []
