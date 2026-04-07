"""
Pydantic models for conversations, quotes, buyers, orders, and pricing rules.
"""

from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum
from datetime import datetime
from uuid import uuid4


# ─── Enums ────────────────────────────────────────

class ConversationState(str, Enum):
    ROUTING = "routing"
    RFQ_PARSING = "rfq_parsing"
    INVENTORY_CHECK = "inventory_check"
    PRICING = "pricing"
    QUOTE_SENT = "quote_sent"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    NEGOTIATION = "negotiation"
    ORDER_CONFIRMED = "order_confirmed"
    INVOICE_DISPATCH = "invoice_dispatch"
    POST_ORDER = "post_order"
    ESCALATED = "escalated"


class BuyerTier(str, Enum):
    NEW = "new"
    REGULAR = "regular"
    VIP = "vip"
    TRUSTED = "trusted"


class QuoteStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"
    NEGOTIATING = "negotiating"


class OrderStatus(str, Enum):
    CONFIRMED = "confirmed"
    INVOICED = "invoiced"
    DISPATCHED = "dispatched"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class AgentMode(str, Enum):
    FULL_AUTO = "full_auto"
    APPROVAL = "approval"
    NEW_BUYER = "new_buyer"


# ─── RFQ Parsing ─────────────────────────────────

class ParsedRFQ(BaseModel):
    """Structured output from LLM parsing of buyer's WhatsApp message."""
    product_name: str
    quantity: float
    unit: str = "kg"
    delivery_timeline: Optional[str] = None
    quality_specs: Optional[str] = None
    is_multi_product: bool = False
    additional_products: list[dict] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1, description="Parser confidence 0-1")
    needs_clarification: bool = False
    clarification_question: Optional[str] = None


# ─── Inventory ────────────────────────────────────

class InventoryCheckResult(BaseModel):
    """Response from Mera Munshi inventory API."""
    available: bool
    qty_available: float
    cost_price: float
    unit: str
    product_id: str
    product_name: str
    partial_fill: bool = False
    shortfall_pct: float = 0.0


# ─── Pricing ──────────────────────────────────────

class VolumeBreak(BaseModel):
    min_qty: float
    discount_pct: float


class PricingRules(BaseModel):
    """Seller's pricing configuration per product."""
    seller_id: str
    product_id: str
    markup_pct: float = 15.0
    max_discount_pct: float = 10.0
    floor_price: Optional[float] = None
    volume_breaks: list[VolumeBreak] = Field(default_factory=list)


class PricingResult(BaseModel):
    """Output from the pricing engine."""
    base_price: float
    final_price: float
    discount_applied: float = 0.0
    total_amount: float
    gst_amount: float
    grand_total: float
    gst_rate: float = 18.0
    is_above_floor: bool = True


# ─── Quote ────────────────────────────────────────

class Quote(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    conversation_id: str
    seller_id: str
    buyer_phone: str
    product_name: str
    quantity: float
    unit: str
    quoted_price: float
    floor_price: float
    total_amount: float
    gst_amount: float
    grand_total: float
    delivery_estimate: Optional[str] = None
    status: QuoteStatus = QuoteStatus.PENDING
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: Optional[datetime] = None


# ─── Buyer ────────────────────────────────────────

class Buyer(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    seller_id: str
    phone: str
    name: Optional[str] = None
    business_name: Optional[str] = None
    gstin: Optional[str] = None
    address: Optional[str] = None
    tier: BuyerTier = BuyerTier.NEW
    order_count: int = 0
    total_value: float = 0.0
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ─── Order ────────────────────────────────────────

class Order(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    seller_id: str
    buyer_id: str
    quote_id: str
    invoice_id: Optional[str] = None
    invoice_url: Optional[str] = None
    awb_number: Optional[str] = None
    tracking_url: Optional[str] = None
    courier_name: Optional[str] = None
    amount: float
    status: OrderStatus = OrderStatus.CONFIRMED
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ─── Conversation Context ────────────────────────

class ConversationContext(BaseModel):
    """Full conversation state stored in Redis."""
    id: str = Field(default_factory=lambda: str(uuid4()))
    seller_id: str
    buyer_phone: str
    state: ConversationState = ConversationState.ROUTING
    mode: AgentMode = AgentMode.APPROVAL
    parsed_rfq: Optional[ParsedRFQ] = None
    inventory_result: Optional[InventoryCheckResult] = None
    pricing_result: Optional[PricingResult] = None
    quote: Optional[Quote] = None
    buyer: Optional[Buyer] = None
    negotiation_count: int = 0
    max_negotiations: int = 3
    message_history: list[dict] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
