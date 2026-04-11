"""
Supabase database client.
Handles seller routing, buyer management, order persistence, and pricing rules.
"""

import logging
from typing import Optional
from api.config import get_settings

logger = logging.getLogger(__name__)

_client = None


def get_supabase():
    """Get or create the Supabase client singleton."""
    global _client
    if _client is not None:
        return _client

    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_key:
        logger.warning("⚠️ Supabase not configured — DB operations will be skipped")
        return None

    try:
        from supabase import create_client
        _client = create_client(settings.supabase_url, settings.supabase_key)
        logger.info("✅ Supabase connected")
        return _client
    except Exception as e:
        logger.error(f"Supabase connection failed: {e}")
        return None


# ─── Seller Routing ───────────────────────────────

async def get_seller_for_buyer(buyer_phone: str) -> Optional[dict]:
    """
    Look up which seller a buyer belongs to.
    Returns: {seller_id, seller_name, whatsapp_number} or None
    """
    db = get_supabase()
    if not db:
        return None

    try:
        result = db.table("buyers").select(
            "seller_id, sellers(name, whatsapp_number)"
        ).eq("phone", buyer_phone).limit(1).execute()

        if result.data:
            row = result.data[0]
            return {
                "seller_id": row["seller_id"],
                "seller_name": row.get("sellers", {}).get("name", ""),
                "whatsapp_number": row.get("sellers", {}).get("whatsapp_number", ""),
            }
        return None
    except Exception as e:
        logger.error(f"Seller lookup failed: {e}")
        return None


# ─── Buyer CRUD ───────────────────────────────────

async def upsert_buyer(seller_id: str, phone: str, name: str = None) -> Optional[dict]:
    """Create or update a buyer record."""
    db = get_supabase()
    if not db:
        return None

    try:
        data = {"seller_id": seller_id, "phone": phone}
        if name:
            data["name"] = name

        result = db.table("buyers").upsert(
            data, on_conflict="seller_id,phone"
        ).execute()
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Buyer upsert failed: {e}")
        return None


async def get_buyer(seller_id: str, phone: str) -> Optional[dict]:
    """Get buyer profile."""
    db = get_supabase()
    if not db:
        return None

    try:
        result = db.table("buyers").select("*").eq(
            "seller_id", seller_id
        ).eq("phone", phone).limit(1).execute()
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Buyer fetch failed: {e}")
        return None


# ─── Pricing Rules ────────────────────────────────

async def get_pricing_rules(seller_id: str, product_id: str) -> Optional[dict]:
    """Get custom pricing rules for a seller's product."""
    db = get_supabase()
    if not db:
        return None

    try:
        result = db.table("pricing_rules").select("*").eq(
            "seller_id", seller_id
        ).eq("product_id", product_id).limit(1).execute()
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Pricing rules fetch failed: {e}")
        return None


# ─── Orders ───────────────────────────────────────

async def save_order(order_data: dict) -> Optional[dict]:
    """Persist a confirmed order."""
    db = get_supabase()
    if not db:
        return None

    try:
        result = db.table("orders").insert(order_data).execute()
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Order save failed: {e}")
        return None


async def save_quote(quote_data: dict) -> Optional[dict]:
    """Persist a generated quote."""
    db = get_supabase()
    if not db:
        return None

    try:
        result = db.table("rfq_quotes").insert(quote_data).execute()
        return result.data[0] if result.data else None
    except Exception as e:
        logger.error(f"Quote save failed: {e}")
        return None


# ─── Daily Digest Stats ──────────────────────────

async def get_daily_stats(seller_id: str) -> dict:
    """Get today's order stats for the daily digest."""
    db = get_supabase()
    if not db:
        return {"total_rfqs": 0, "total_orders": 0, "total_value": 0}

    try:
        # Count today's quotes
        quotes = db.table("rfq_quotes").select("id", count="exact").eq(
            "seller_id", seller_id
        ).gte("created_at", "today").execute()

        # Count today's orders
        orders = db.table("orders").select("amount", count="exact").eq(
            "seller_id", seller_id
        ).gte("created_at", "today").execute()

        total_value = sum(o.get("amount", 0) for o in (orders.data or []))

        return {
            "total_rfqs": quotes.count or 0,
            "total_orders": orders.count or 0,
            "total_value": total_value,
        }
    except Exception as e:
        logger.error(f"Daily stats fetch failed: {e}")
        return {"total_rfqs": 0, "total_orders": 0, "total_value": 0}
