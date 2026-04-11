"""
Shiprocket API integration.
Handles delivery rate estimation and courier booking.
Free dev account available at shiprocket.in.
"""

import httpx
import logging
from typing import Optional
from api.config import get_settings

logger = logging.getLogger(__name__)

SHIPROCKET_API = "https://apiv2.shiprocket.in/v1/external"


class ShiprocketService:
    """Interface to Shiprocket courier aggregation API."""

    def __init__(self):
        self.settings = get_settings()
        self._token: Optional[str] = None

    async def _get_token(self) -> str:
        """Authenticate and cache the JWT token."""
        if self._token:
            return self._token

        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{SHIPROCKET_API}/auth/login",
                    json={
                        "email": self.settings.shiprocket_email,
                        "password": self.settings.shiprocket_password,
                    },
                    timeout=10.0,
                )
                response.raise_for_status()
                self._token = response.json()["token"]
                return self._token
        except Exception as e:
            logger.error(f"Shiprocket auth failed: {e}")
            return ""

    async def check_serviceability(
        self,
        pickup_pincode: str,
        delivery_pincode: str,
        weight: float = 1.0,
        cod: bool = False,
    ) -> Optional[dict]:
        """
        Check which couriers can deliver and get rates.
        Returns cheapest option with ETA.
        """
        token = await self._get_token()
        if not token:
            return None

        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{SHIPROCKET_API}/courier/serviceability/",
                    params={
                        "pickup_postcode": pickup_pincode,
                        "delivery_postcode": delivery_pincode,
                        "weight": weight,
                        "cod": 1 if cod else 0,
                    },
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=10.0,
                )
                response.raise_for_status()
                data = response.json()

                couriers = data.get("data", {}).get("available_courier_companies", [])
                if not couriers:
                    return None

                # Sort by freight + cod charges, pick cheapest
                cheapest = min(couriers, key=lambda c: c.get("freight_charge", 9999))

                return {
                    "courier_name": cheapest.get("courier_name", ""),
                    "courier_id": cheapest.get("courier_company_id"),
                    "rate": cheapest.get("freight_charge", 0),
                    "etd": cheapest.get("etd", "2-3 days"),
                    "cod_available": cheapest.get("cod", 0) == 1,
                }

        except Exception as e:
            logger.error(f"Shiprocket serviceability check failed: {e}")
            return None

    async def create_order_and_book(
        self,
        order_id: str,
        buyer_name: str,
        buyer_phone: str,
        buyer_address: str,
        buyer_pincode: str,
        buyer_city: str,
        buyer_state: str,
        seller_name: str,
        pickup_pincode: str,
        items: list,
        total_amount: float,
        weight: float = 1.0,
        payment_method: str = "Prepaid",
    ) -> Optional[dict]:
        """
        Create a Shiprocket order and auto-book the cheapest courier.
        Returns: {order_id, shipment_id, awb_number, courier_name, tracking_url}
        """
        token = await self._get_token()
        if not token:
            return None

        # Step 1: Create order
        order_payload = {
            "order_id": order_id,
            "order_date": "",  # Auto-filled
            "pickup_location": "Primary",
            "billing_customer_name": buyer_name,
            "billing_last_name": "",
            "billing_address": buyer_address,
            "billing_city": buyer_city,
            "billing_pincode": buyer_pincode,
            "billing_state": buyer_state,
            "billing_country": "India",
            "billing_email": "",
            "billing_phone": buyer_phone,
            "shipping_is_billing": True,
            "order_items": [
                {
                    "name": item.get("name", "Product"),
                    "sku": item.get("sku", f"SKU-{order_id}"),
                    "units": item.get("qty", 1),
                    "selling_price": item.get("rate", 0),
                }
                for item in items
            ],
            "payment_method": payment_method,
            "sub_total": total_amount,
            "length": 30,
            "breadth": 20,
            "height": 15,
            "weight": weight,
        }

        try:
            async with httpx.AsyncClient() as client:
                # Create order
                resp = await client.post(
                    f"{SHIPROCKET_API}/orders/create/adhoc",
                    json=order_payload,
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=15.0,
                )
                resp.raise_for_status()
                order_data = resp.json()

                shipment_id = order_data.get("shipment_id")
                sr_order_id = order_data.get("order_id")

                if not shipment_id:
                    logger.error(f"Shiprocket order created but no shipment_id: {order_data}")
                    return {"order_id": sr_order_id, "shipment_id": None, "awb_number": None}

                # Step 2: Auto-assign cheapest courier
                assign_resp = await client.post(
                    f"{SHIPROCKET_API}/courier/assign/ship",
                    json={"shipment_id": [shipment_id]},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=15.0,
                )
                assign_resp.raise_for_status()
                assign_data = assign_resp.json()

                awb = assign_data.get("response", {}).get("data", {}).get("awb_code", "")
                courier = assign_data.get("response", {}).get("data", {}).get("courier_name", "")

                tracking_url = f"https://shiprocket.co/tracking/{awb}" if awb else ""

                return {
                    "order_id": sr_order_id,
                    "shipment_id": shipment_id,
                    "awb_number": awb,
                    "courier_name": courier,
                    "tracking_url": tracking_url,
                }

        except Exception as e:
            logger.error(f"Shiprocket order/booking failed: {e}")
            return None
