"""
WhatsApp RFQ/Invoice Agent — FastAPI Application
Autonomous B2B commerce agent for Indian SMB sellers.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from api.config import get_settings
from api.routes import webhook, sellers, buyers, orders
from api.utils.redis_store import RedisStore


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup & shutdown lifecycle."""
    settings = get_settings()

    # Initialize Redis connection for conversation state
    app.state.redis = RedisStore(settings.redis_url)
    await app.state.redis.connect()

    yield

    # Cleanup
    await app.state.redis.disconnect()


app = FastAPI(
    title="WhatsApp RFQ Agent",
    description="Autonomous B2B commerce agent — RFQ → Quote → Invoice → Dispatch",
    version="0.1.0",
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
app.include_router(webhook.router, prefix="/webhook", tags=["WhatsApp Webhook"])
app.include_router(sellers.router, prefix="/api/sellers", tags=["Sellers"])
app.include_router(buyers.router, prefix="/api/buyers", tags=["Buyers"])
app.include_router(orders.router, prefix="/api/orders", tags=["Orders"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "whatsapp-rfq-agent"}
