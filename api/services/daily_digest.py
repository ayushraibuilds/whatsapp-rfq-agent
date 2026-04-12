"""
Daily digest service — sends daily summary to sellers at 9 PM IST.
Summarizes: RFQs received, quotes sent, orders confirmed, revenue.
"""

import logging
from datetime import datetime
from api.services.whatsapp import WhatsAppService
from api.utils.database import get_daily_stats, get_supabase

logger = logging.getLogger(__name__)
wa = WhatsAppService()


async def send_daily_digest_to_all_sellers():
    """
    Send daily business summary to all registered sellers.
    Called by APScheduler at 9 PM IST.
    """
    db = get_supabase()
    if not db:
        logger.warning("Supabase not configured — skipping daily digest")
        return

    try:
        # Get all active sellers
        result = db.table("sellers").select(
            "id, name, whatsapp_number"
        ).eq("is_active", True).execute()

        sellers = result.data or []
        logger.info(f"Sending daily digest to {len(sellers)} sellers")

        for seller in sellers:
            try:
                await send_digest_to_seller(
                    seller_id=seller["id"],
                    seller_name=seller.get("name", ""),
                    seller_phone=seller.get("whatsapp_number", ""),
                )
            except Exception as e:
                logger.error(f"Digest failed for seller {seller['id']}: {e}")

    except Exception as e:
        logger.error(f"Daily digest broadcast failed: {e}")


async def send_digest_to_seller(
    seller_id: str,
    seller_name: str,
    seller_phone: str,
):
    """Send personalized daily summary to one seller."""
    if not seller_phone:
        return

    stats = await get_daily_stats(seller_id)

    # Get top buyer today
    top_buyer = await _get_top_buyer_today(seller_id)

    # Format message
    msg = _format_digest_message(seller_name, stats, top_buyer)

    try:
        await wa.send_text(seller_phone, msg)
        logger.info(f"Digest sent to {seller_name} ({seller_phone})")
    except Exception as e:
        logger.error(f"Failed to send digest to {seller_phone}: {e}")


async def _get_top_buyer_today(seller_id: str) -> dict:
    """Get the buyer with highest order value today."""
    db = get_supabase()
    if not db:
        return {}

    try:
        result = db.table("orders").select(
            "buyer_id, amount, buyers(name, phone)"
        ).eq("seller_id", seller_id).gte(
            "created_at", datetime.utcnow().strftime("%Y-%m-%d")
        ).order("amount", desc=True).limit(1).execute()

        if result.data:
            row = result.data[0]
            buyer = row.get("buyers", {})
            return {
                "name": buyer.get("name", "Unknown"),
                "phone": buyer.get("phone", ""),
                "amount": row.get("amount", 0),
            }
    except Exception:
        pass
    return {}


def _format_digest_message(
    seller_name: str,
    stats: dict,
    top_buyer: dict,
) -> str:
    """Format the WhatsApp daily digest message."""
    now = datetime.now()
    date_str = now.strftime("%d %b %Y")

    lines = [
        f"📊 *Daily Summary — {date_str}*",
        f"Namaste {seller_name} ji! 🙏\n",
    ]

    rfqs = stats.get("total_rfqs", 0)
    orders = stats.get("total_orders", 0)
    value = stats.get("total_value", 0)
    conversion = round((orders / rfqs * 100), 1) if rfqs > 0 else 0

    lines.append(f"📩 RFQs received: *{rfqs}*")
    lines.append(f"✅ Orders confirmed: *{orders}*")
    lines.append(f"💰 Revenue: *₹{value:,.0f}*")
    lines.append(f"📈 Conversion rate: *{conversion}%*")

    if top_buyer and top_buyer.get("name"):
        lines.append(f"\n🏆 Top buyer: *{top_buyer['name']}* (₹{top_buyer.get('amount', 0):,.0f})")

    if rfqs == 0:
        lines.append("\n💡 Tip: Share your WhatsApp number with more buyers to get more RFQs!")
    elif conversion < 50:
        lines.append("\n💡 Tip: Reply faster to RFQs for better conversion!")
    else:
        lines.append("\n🎉 Great conversion rate today! Keep it up!")

    lines.append("\n_Powered by RFQ Agent_ 🤖")

    return "\n".join(lines)
