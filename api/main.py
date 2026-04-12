"""
WhatsApp RFQ/Invoice Agent — FastAPI Application
Autonomous B2B commerce agent for Indian SMB sellers.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import logging

from api.config import get_settings
from api.utils.redis_store import RedisStore

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup & shutdown lifecycle."""
    settings = get_settings()

    # Initialize Redis (gracefully falls back to in-memory)
    app.state.redis = RedisStore(settings.redis_url)
    await app.state.redis.connect()

    # Schedule daily digest at 9 PM IST
    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from api.services.daily_digest import send_daily_digest_to_all_sellers

        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            send_daily_digest_to_all_sellers,
            "cron",
            hour=21, minute=0,
            timezone="Asia/Kolkata",
            id="daily_digest",
            replace_existing=True,
        )
        scheduler.start()
        app.state.scheduler = scheduler
        logger.info("📊 Daily digest scheduled for 9 PM IST")
    except ImportError:
        logger.warning("APScheduler not installed — daily digest disabled")
        app.state.scheduler = None

    logger.info("🚀 WhatsApp RFQ Agent started")
    yield

    if app.state.scheduler:
        app.state.scheduler.shutdown()
    await app.state.redis.disconnect()
    logger.info("🛑 WhatsApp RFQ Agent stopped")


app = FastAPI(
    title="WhatsApp RFQ Agent",
    description="Autonomous B2B commerce agent — RFQ → Quote → Invoice → Dispatch",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Routes ───────────────────────────────────────
from api.routes import webhook_router, sellers_router, buyers_router, orders_router

app.include_router(webhook_router, prefix="/webhook", tags=["WhatsApp Webhook"])
app.include_router(sellers_router, prefix="/api/sellers", tags=["Sellers"])
app.include_router(buyers_router, prefix="/api/buyers", tags=["Buyers"])
app.include_router(orders_router, prefix="/api/orders", tags=["Orders"])


@app.get("/health")
async def health():
    scheduler = getattr(app.state, "scheduler", None)
    return {
        "status": "ok",
        "service": "whatsapp-rfq-agent",
        "version": "0.2.0",
        "redis": "connected" if app.state.redis._connected else "in-memory",
        "digest_scheduler": "active" if scheduler and scheduler.running else "inactive",
    }
