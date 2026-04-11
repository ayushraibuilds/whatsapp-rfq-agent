"""
Route package — cleanly re-exports all routers.
"""

from fastapi import APIRouter

# ─── Webhook ──────────────────────────────────────
from api.routes.webhook import router as webhook_router

# ─── Sellers ──────────────────────────────────────
sellers_router = APIRouter()

@sellers_router.get("/")
async def list_sellers():
    return {"sellers": [], "message": "TODO: Implement seller management"}

@sellers_router.post("/pricing-rules")
async def update_pricing_rules():
    return {"message": "TODO: Implement pricing rules configuration"}

# ─── Buyers ───────────────────────────────────────
buyers_router = APIRouter()

@buyers_router.get("/{seller_id}")
async def list_buyers(seller_id: str):
    return {"buyers": [], "message": "TODO: Implement buyer management"}

# ─── Orders ───────────────────────────────────────
orders_router = APIRouter()

@orders_router.get("/{seller_id}")
async def list_orders(seller_id: str):
    return {"orders": [], "message": "TODO: Implement order management"}

@orders_router.get("/{seller_id}/daily-digest")
async def daily_digest(seller_id: str):
    return {"message": "TODO: Implement daily digest summary"}
