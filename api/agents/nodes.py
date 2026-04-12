"""
LangGraph node implementations for the RFQ Agent.
Each function takes RFQState and returns partial state updates.

Week 2-3 upgrades:
- Multi-product RFQ support
- Credit tracker / outstanding amount check
- Pricing rules loaded from Supabase (with fallback defaults)
- Razorpay payment link in order confirmation
- Voice note transcription
"""

import json
import logging
from api.agents.graph import RFQState
from api.services.rfq_parser import parse_rfq
from api.services.inventory import InventoryService
from api.services.pricing_engine import calculate_price, check_counter_offer
from api.services.invosmith import InvosmithService
from api.services.shiprocket import ShiprocketService
from api.services.razorpay import RazorpayService
from api.utils.llm import get_llm_response
from api.utils.database import get_pricing_rules, get_buyer, upsert_buyer
from api.models.schemas import (
    ConversationState, BuyerTier, PricingRules, VolumeBreak,
)

logger = logging.getLogger(__name__)
inventory_svc = InventoryService()
invosmith_svc = InvosmithService()
shiprocket_svc = ShiprocketService()
razorpay_svc = RazorpayService()

INTENT_PROMPT = """Classify this WhatsApp message intent. The sender is a B2B buyer.
Context: {context}
Message: "{message}"

Return JSON: {{"intent": "new_rfq"|"confirmation"|"negotiation"|"query"|"unrelated", "confidence": 0-1}}
- "confirmation": HAAN, YES, OK, confirm, theek hai, done, book karo
- "negotiation": contains a counter-price like "45 pe do" or "discount de do"
- "new_rfq": asking about a product, quantity, price, or delivery
- "query": asking about status, tracking, or general info
- "unrelated": greetings, spam, or irrelevant"""


async def route_message(state: RFQState) -> dict:
    """Classify intent: new RFQ, quote response, negotiation, or unrelated."""
    msg = state["incoming_message"]
    conv = state.get("conversation")

    context = "No pending conversation" if not conv else f"Pending quote for {conv.parsed_rfq.product_name if conv.parsed_rfq else 'unknown'}"

    resp = await get_llm_response(
        INTENT_PROMPT.format(context=context, message=msg), msg, json_mode=True, temperature=0.1,
    )
    data = json.loads(resp)
    intent = data.get("intent", "new_rfq")

    mapping = {
        "confirmation": "existing_quote_response",
        "negotiation": "negotiation",
        "new_rfq": "new_rfq",
        "unrelated": "unrelated",
    }
    return {"current_state": mapping.get(intent, "new_rfq")}


async def parse_rfq_node(state: RFQState) -> dict:
    """Parse buyer message into structured RFQ."""
    catalog = await inventory_svc.get_product_catalog(state["seller_id"])
    parsed = await parse_rfq(state["incoming_message"], catalog)
    return {"parsed_rfq": parsed}


async def check_inventory_node(state: RFQState) -> dict:
    """
    Check stock for all products in the RFQ (multi-product support).
    Returns combined inventory result for the primary product,
    plus additional_inventory for extra products.
    """
    rfq = state["parsed_rfq"]
    seller_id = state["seller_id"]

    # Check primary product
    result = await inventory_svc.check_stock(seller_id, rfq.product_name, rfq.quantity)

    # Check additional products (multi-product RFQ)
    additional_inventory = []
    if rfq.is_multi_product and rfq.additional_products:
        for extra in rfq.additional_products:
            extra_result = await inventory_svc.check_stock(
                seller_id,
                extra.get("product_name", ""),
                extra.get("quantity", 0),
            )
            additional_inventory.append({
                "product_name": extra.get("product_name", ""),
                "quantity": extra.get("quantity", 0),
                "unit": extra.get("unit", "kg"),
                "available": extra_result.available,
                "qty_available": extra_result.qty_available,
                "cost_price": extra_result.cost_price,
                "product_id": extra_result.product_id,
                "partial_fill": extra_result.partial_fill,
            })

    # Check for major stock issues
    if not result.available and not result.partial_fill:
        return {
            "inventory_result": result,
            "should_escalate": True,
            "escalation_reason": f"{rfq.product_name}: Out of stock. Buyer wants {rfq.quantity}{rfq.unit}",
        }

    if result.partial_fill and result.shortfall_pct > 20:
        return {
            "inventory_result": result,
            "should_escalate": True,
            "escalation_reason": f"Only {result.qty_available}{result.unit} available, buyer wants {rfq.quantity}{rfq.unit}",
        }

    return {"inventory_result": result, "additional_inventory": additional_inventory}


async def calculate_pricing_node(state: RFQState) -> dict:
    """
    Apply pricing rules from Supabase (with hardcoded fallbacks).
    Supports multi-product pricing.
    """
    inv = state["inventory_result"]
    rfq = state["parsed_rfq"]
    seller_id = state["seller_id"]

    # Get buyer tier from DB
    buyer_tier = BuyerTier.NEW
    buyer_data = await get_buyer(seller_id, state["buyer_phone"])
    if buyer_data:
        tier_str = buyer_data.get("tier", "new")
        try:
            buyer_tier = BuyerTier(tier_str)
        except ValueError:
            buyer_tier = BuyerTier.NEW

    # Load pricing rules from Supabase (falls back to defaults)
    db_rules = await get_pricing_rules(seller_id, inv.product_id)
    if db_rules:
        volume_breaks = [
            VolumeBreak(min_qty=vb["min_qty"], discount_pct=vb["discount_pct"])
            for vb in (db_rules.get("volume_breaks") or [])
        ]
        rules = PricingRules(
            seller_id=seller_id,
            product_id=inv.product_id,
            markup_pct=db_rules.get("markup_pct", 15.0),
            max_discount_pct=db_rules.get("max_discount_pct", 10.0),
            floor_price=db_rules.get("floor_price"),
            volume_breaks=volume_breaks,
        )
        gst_rate = db_rules.get("gst_rate", 18.0)
    else:
        rules = PricingRules(
            seller_id=seller_id,
            product_id=inv.product_id,
            markup_pct=15.0,
            max_discount_pct=10.0,
            volume_breaks=[
                VolumeBreak(min_qty=100, discount_pct=2.0),
                VolumeBreak(min_qty=500, discount_pct=5.0),
            ],
        )
        gst_rate = 18.0

    # Price primary product
    result = calculate_price(inv.cost_price, rfq.quantity, rules, buyer_tier, gst_rate=gst_rate)

    # Price additional products (multi-product RFQ)
    additional_pricing = []
    combined_grand_total = result.grand_total
    for extra_inv in state.get("additional_inventory", []):
        if extra_inv.get("cost_price", 0) > 0:
            extra_rules = PricingRules(
                seller_id=seller_id,
                product_id=extra_inv.get("product_id", ""),
                markup_pct=15.0,
                max_discount_pct=10.0,
            )
            extra_price = calculate_price(
                extra_inv["cost_price"], extra_inv["quantity"],
                extra_rules, buyer_tier, gst_rate=gst_rate,
            )
            additional_pricing.append({
                "product_name": extra_inv["product_name"],
                "quantity": extra_inv["quantity"],
                "unit": extra_inv["unit"],
                "final_price": extra_price.final_price,
                "total_amount": extra_price.total_amount,
                "gst_amount": extra_price.gst_amount,
                "grand_total": extra_price.grand_total,
            })
            combined_grand_total += extra_price.grand_total

    return {
        "pricing_result": result,
        "additional_pricing": additional_pricing,
        "combined_grand_total": combined_grand_total,
    }


QUOTE_PROMPT = """Generate a WhatsApp quote message in Hindi/Hinglish for a B2B buyer.
{product_lines}
Delivery: {delivery}

Rules:
- Keep it professional but warm (use "bhai", "ji" appropriately)
- Use emojis: ✅ for stock, 💰 for rate, 📦 for delivery, 💳 for total
- Show each product on its own line with rate and subtotal
- Show combined grand total at the end
- End with: "Confirm karna ho to reply karein: *HAAN* ✓"
- Max 600 characters"""


async def generate_quote_node(state: RFQState) -> dict:
    """Generate multi-product WhatsApp quote."""
    rfq = state["parsed_rfq"]
    inv = state["inventory_result"]
    price = state["pricing_result"]

    # Build product lines for prompt
    product_lines = []
    product_lines.append(
        f"1. {rfq.product_name}: {rfq.quantity} {rfq.unit} × ₹{price.final_price}/{rfq.unit} "
        f"= ₹{price.total_amount} + GST ₹{price.gst_amount} = ₹{price.grand_total}"
    )

    for i, extra in enumerate(state.get("additional_pricing", []), start=2):
        product_lines.append(
            f"{i}. {extra['product_name']}: {extra['quantity']} {extra['unit']} × ₹{extra['final_price']}/{extra['unit']} "
            f"= ₹{extra['total_amount']} + GST ₹{extra['gst_amount']} = ₹{extra['grand_total']}"
        )

    combined = state.get("combined_grand_total", price.grand_total)
    product_lines.append(f"\nCombined Total: ₹{combined}")

    msg = await get_llm_response(
        QUOTE_PROMPT.format(
            product_lines="\n".join(product_lines),
            delivery=rfq.delivery_timeline or "1-2 din",
        ),
        "Generate the quote message", temperature=0.4,
    )
    return {"response_message": msg, "current_state": ConversationState.QUOTE_SENT}


async def handle_confirmation_node(state: RFQState) -> dict:
    """Handle buyer confirmation (HAAN/YES/OK) with credit check."""
    msg = state["incoming_message"].strip().upper()
    positive = {"HAAN", "YES", "OK", "CONFIRM", "DONE", "HA", "HAN", "THEEK", "BOOK"}

    if not any(word in msg for word in positive):
        return {"current_state": "rejected", "response_message": "Order cancel. Koi aur cheez chahiye to batayein!"}

    # ─── Credit Check ─────────────────────────────
    buyer_data = await get_buyer(state["seller_id"], state["buyer_phone"])
    if buyer_data:
        outstanding = float(buyer_data.get("outstanding_amount", 0))
        credit_limit = float(buyer_data.get("credit_limit", 0))
        order_total = state.get("combined_grand_total", 0)

        if credit_limit > 0 and (outstanding + order_total) > credit_limit:
            return {
                "current_state": "rejected",
                "should_escalate": True,
                "escalation_reason": f"Credit limit exceeded. Outstanding: ₹{outstanding:,.0f}, New order: ₹{order_total:,.0f}, Limit: ₹{credit_limit:,.0f}",
                "response_message": (
                    f"⚠️ Bhai, aapka outstanding ₹{outstanding:,.0f} hai.\n"
                    f"Credit limit ₹{credit_limit:,.0f} hai.\n"
                    f"Pehle ka payment clear karein, phir order confirm hoga. 🙏"
                ),
            }

    return {"current_state": "confirmed"}


async def handle_negotiation_node(state: RFQState) -> dict:
    """Handle buyer counter-offer."""
    conv = state.get("conversation")
    if conv and conv.negotiation_count >= conv.max_negotiations:
        return {"current_state": "max_reached", "should_escalate": True}

    resp = await get_llm_response(
        "Extract the counter-offer price from this message. Return JSON: {\"price\": number_or_null}",
        state["incoming_message"], json_mode=True,
    )
    data = json.loads(resp)
    counter_price = data.get("price")

    if not counter_price:
        return {"current_state": "decline", "response_message": "Maaf kijiye, yeh humara best rate hai."}

    inv = state.get("inventory_result")
    # Load floor from DB
    db_rules = await get_pricing_rules(state["seller_id"], inv.product_id if inv else "")
    floor = db_rules.get("floor_price") if db_rules else None

    rules = PricingRules(
        seller_id=state["seller_id"],
        product_id=inv.product_id if inv else "",
        floor_price=floor,
    )
    result = check_counter_offer(counter_price, rules, inv.cost_price if inv else 0)

    if result["action"] == "counter" and result.get("suggested_counter"):
        return {
            "current_state": "counter",
            "response_message": f"₹{counter_price} nahi ho payega bhai. Best price ₹{result['suggested_counter']:.0f} hai. Chalega? *HAAN* ya *NAHI*?",
        }

    return {"current_state": result["action"], "response_message": result.get("reason", "")}


async def process_order_node(state: RFQState) -> dict:
    """Execute the order: invoice → courier → payment link → inventory update."""
    rfq = state["parsed_rfq"]
    price = state["pricing_result"]
    inv = state["inventory_result"]
    combined_total = state.get("combined_grand_total", price.grand_total)

    # Build line items (multi-product)
    line_items = [{
        "description": rfq.product_name, "qty": rfq.quantity,
        "unit": rfq.unit, "rate": price.final_price,
        "hsn": "0000", "gst_rate": price.gst_rate,
    }]
    for extra in state.get("additional_pricing", []):
        line_items.append({
            "description": extra["product_name"], "qty": extra["quantity"],
            "unit": extra["unit"], "rate": extra["final_price"],
            "hsn": "0000", "gst_rate": price.gst_rate,
        })

    # Step 1: Generate invoice
    invoice = await invosmith_svc.generate_invoice(
        seller_id=state["seller_id"],
        buyer_name=state.get("buyer_name", "Buyer"),
        buyer_gstin="", buyer_address="",
        line_items=line_items,
    )

    # Step 2: Generate Razorpay payment link
    payment_link = await razorpay_svc.create_payment_link(
        amount=combined_total,
        buyer_name=state.get("buyer_name", "Buyer"),
        buyer_phone=state["buyer_phone"],
        description=f"Order: {rfq.product_name} x {rfq.quantity}{rfq.unit}",
        reference_id=invoice.get("invoice_number", "ORD-001"),
    )

    # Step 3: Book courier
    shipment = None
    try:
        shipment = await shiprocket_svc.create_order_and_book(
            order_id=invoice.get("invoice_number", "ORD-001"),
            buyer_name=state.get("buyer_name", "Buyer"),
            buyer_phone=state["buyer_phone"],
            buyer_address="", buyer_pincode="121001",
            buyer_city="Faridabad", buyer_state="Haryana",
            seller_name="", pickup_pincode="121001",
            items=[{"name": rfq.product_name, "qty": rfq.quantity, "rate": price.final_price}],
            total_amount=combined_total,
            weight=rfq.quantity if rfq.unit == "kg" else 1.0,
        )
    except Exception as e:
        logger.error(f"Shiprocket booking failed: {e}")

    # Step 4: Decrement inventory
    await inventory_svc.decrement_stock(state["seller_id"], inv.product_id, rfq.quantity)
    for extra_inv in state.get("additional_inventory", []):
        if extra_inv.get("product_id"):
            await inventory_svc.decrement_stock(
                state["seller_id"], extra_inv["product_id"], extra_inv["quantity"]
            )

    # Step 5: Update buyer stats (auto-tier upgrade)
    buyer_data = await get_buyer(state["seller_id"], state["buyer_phone"])
    if buyer_data:
        new_order_count = int(buyer_data.get("order_count", 0)) + 1
        new_total = float(buyer_data.get("total_value", 0)) + combined_total
        new_tier = _calculate_buyer_tier(new_order_count, new_total)
        await upsert_buyer(state["seller_id"], state["buyer_phone"])

    # Build response
    msg_lines = [
        "✅ Order confirmed!",
        f"📄 Invoice: {invoice.get('invoice_number', 'N/A')}",
        f"💳 Total: ₹{combined_total:,.0f}",
    ]

    if payment_link and payment_link.get("short_url"):
        msg_lines.append(f"\n💰 *Pay online:* {payment_link['short_url']}")

    if shipment and shipment.get("awb_number"):
        msg_lines.append(f"🚚 Courier: {shipment.get('courier_name', 'N/A')}")
        msg_lines.append(f"📦 AWB: {shipment['awb_number']}")
        msg_lines.append(f"📍 Track: {shipment.get('tracking_url', '')}")
    else:
        msg_lines.append("📦 Dispatch details aapko jaldi milenge")

    msg_lines.append("\nInvoice PDF bhej rahe hain... 📄")

    return {
        "response_message": "\n".join(msg_lines),
        "should_send_document": True,
        "document_url": invoice.get("pdf_url"),
        "current_state": ConversationState.ORDER_CONFIRMED,
    }


def _calculate_buyer_tier(order_count: int, total_value: float) -> str:
    """Auto-upgrade buyer tier based on order history."""
    if total_value >= 100000 or order_count >= 10:
        return "trusted"
    if total_value >= 50000 or order_count >= 5:
        return "vip"
    if order_count >= 3:
        return "regular"
    return "new"


async def escalate_node(state: RFQState) -> dict:
    """Escalate to seller for manual handling."""
    reason = state.get("escalation_reason", "Manual review needed")
    return {
        "response_message": "Is order ke baare mein seller se baat hogi. Thoda wait karein. 🙏",
        "should_escalate": True,
        "escalation_reason": reason,
    }


async def handle_clarification_node(state: RFQState) -> dict:
    """Send clarification question to buyer."""
    rfq = state.get("parsed_rfq")
    question = rfq.clarification_question if rfq else "Kaunsa product aur kitna chahiye?"
    return {"response_message": question}
