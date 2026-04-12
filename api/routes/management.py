"""
Seller, buyer, and order management routes.
Real CRUD operations backed by Supabase.
"""

from fastapi import APIRouter
from pydantic import BaseModel
from typing import Optional
from api.utils.database import get_supabase, get_daily_stats

# ─── Sellers ──────────────────────────────────────
sellers_router = APIRouter()


class SellerCreate(BaseModel):
    name: str
    whatsapp_number: str
    business_name: Optional[str] = None
    address: Optional[str] = None
    pickup_pincode: Optional[str] = None


class PricingRuleUpdate(BaseModel):
    product_id: str
    markup_pct: float = 15.0
    max_discount_pct: float = 10.0
    floor_price: Optional[float] = None
    gst_rate: float = 18.0
    volume_breaks: list = []


@sellers_router.get("/")
async def list_sellers():
    db = get_supabase()
    if not db:
        return {"sellers": [], "message": "Database not configured"}
    try:
        result = db.table("sellers").select("id, name, whatsapp_number, is_active").execute()
        return {"sellers": result.data or [], "count": len(result.data or [])}
    except Exception as e:
        return {"sellers": [], "error": str(e)}


@sellers_router.post("/")
async def create_seller(seller: SellerCreate):
    db = get_supabase()
    if not db:
        return {"error": "Database not configured"}
    try:
        result = db.table("sellers").insert(seller.dict()).execute()
        return {"seller": result.data[0] if result.data else None, "status": "created"}
    except Exception as e:
        return {"error": str(e)}


@sellers_router.post("/pricing-rules")
async def upsert_pricing_rules(seller_id: str, rule: PricingRuleUpdate):
    db = get_supabase()
    if not db:
        return {"error": "Database not configured"}
    try:
        data = rule.dict()
        data["seller_id"] = seller_id
        result = db.table("pricing_rules").upsert(
            data, on_conflict="seller_id,product_id"
        ).execute()
        return {"rule": result.data[0] if result.data else None, "status": "saved"}
    except Exception as e:
        return {"error": str(e)}


@sellers_router.get("/{seller_id}/pricing-rules")
async def get_seller_pricing(seller_id: str):
    db = get_supabase()
    if not db:
        return {"rules": []}
    try:
        result = db.table("pricing_rules").select("*").eq("seller_id", seller_id).execute()
        return {"rules": result.data or []}
    except Exception as e:
        return {"rules": [], "error": str(e)}


# ─── Buyers ───────────────────────────────────────
buyers_router = APIRouter()


@buyers_router.get("/{seller_id}")
async def list_buyers(seller_id: str, tier: Optional[str] = None):
    db = get_supabase()
    if not db:
        return {"buyers": []}
    try:
        query = db.table("buyers").select("*").eq("seller_id", seller_id)
        if tier:
            query = query.eq("tier", tier)
        result = query.order("total_value", desc=True).execute()
        return {"buyers": result.data or [], "count": len(result.data or [])}
    except Exception as e:
        return {"buyers": [], "error": str(e)}


@buyers_router.get("/{seller_id}/credit-report")
async def buyer_credit_report(seller_id: str):
    """Get buyers with outstanding amounts."""
    db = get_supabase()
    if not db:
        return {"buyers": []}
    try:
        result = db.table("buyers").select(
            "name, phone, tier, outstanding_amount, credit_limit, order_count"
        ).eq("seller_id", seller_id).gt("outstanding_amount", 0).order(
            "outstanding_amount", desc=True
        ).execute()
        total_outstanding = sum(float(b.get("outstanding_amount", 0)) for b in (result.data or []))
        return {
            "buyers": result.data or [],
            "total_outstanding": total_outstanding,
            "count": len(result.data or []),
        }
    except Exception as e:
        return {"buyers": [], "error": str(e)}


@buyers_router.put("/{seller_id}/{buyer_phone}/credit-limit")
async def update_credit_limit(seller_id: str, buyer_phone: str, credit_limit: float):
    db = get_supabase()
    if not db:
        return {"error": "Database not configured"}
    try:
        result = db.table("buyers").update({"credit_limit": credit_limit}).eq(
            "seller_id", seller_id
        ).eq("phone", buyer_phone).execute()
        return {"status": "updated", "credit_limit": credit_limit}
    except Exception as e:
        return {"error": str(e)}


# ─── Orders ───────────────────────────────────────
orders_router = APIRouter()


@orders_router.get("/{seller_id}")
async def list_orders(seller_id: str, status: Optional[str] = None, limit: int = 50):
    db = get_supabase()
    if not db:
        return {"orders": []}
    try:
        query = db.table("orders").select(
            "id, buyer_id, amount, status, created_at, invoice_number, awb_number, buyers(name, phone)"
        ).eq("seller_id", seller_id)
        if status:
            query = query.eq("status", status)
        result = query.order("created_at", desc=True).limit(limit).execute()
        return {"orders": result.data or [], "count": len(result.data or [])}
    except Exception as e:
        return {"orders": [], "error": str(e)}


@orders_router.get("/{seller_id}/daily-digest")
async def daily_digest(seller_id: str):
    """Get today's business stats for a seller."""
    stats = await get_daily_stats(seller_id)
    return {"stats": stats, "seller_id": seller_id}


@orders_router.get("/{seller_id}/analytics")
async def order_analytics(seller_id: str, days: int = 30):
    """Basic order analytics for a seller."""
    db = get_supabase()
    if not db:
        return {"analytics": {}}
    try:
        from datetime import datetime, timedelta
        start_date = (datetime.utcnow() - timedelta(days=days)).isoformat()

        orders = db.table("orders").select(
            "amount, status, created_at"
        ).eq("seller_id", seller_id).gte("created_at", start_date).execute()

        order_data = orders.data or []
        total_revenue = sum(float(o.get("amount", 0)) for o in order_data)
        confirmed = len([o for o in order_data if o.get("status") == "confirmed"])
        delivered = len([o for o in order_data if o.get("status") == "delivered"])

        return {
            "analytics": {
                "period_days": days,
                "total_orders": len(order_data),
                "total_revenue": total_revenue,
                "avg_order_value": round(total_revenue / len(order_data), 2) if order_data else 0,
                "confirmed": confirmed,
                "delivered": delivered,
            }
        }
    except Exception as e:
        return {"analytics": {}, "error": str(e)}
