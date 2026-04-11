"""
LangGraph node implementations for the RFQ Agent.
Each function takes RFQState and returns partial state updates.
"""

import json
import logging
from api.agents.graph import RFQState
from api.services.rfq_parser import parse_rfq
from api.services.inventory import InventoryService
from api.services.pricing_engine import calculate_price, check_counter_offer
from api.services.invosmith import InvosmithService
from api.services.shiprocket import ShiprocketService
from api.utils.llm import get_llm_response
from api.models.schemas import (
    ConversationState, BuyerTier, PricingRules, VolumeBreak,
)

logger = logging.getLogger(__name__)
inventory_svc = InventoryService()
invosmith_svc = InvosmithService()
shiprocket_svc = ShiprocketService()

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
    """Check stock availability in Mera Munshi."""
    rfq = state["parsed_rfq"]
    result = await inventory_svc.check_stock(state["seller_id"], rfq.product_name, rfq.quantity)

    if result.partial_fill and result.shortfall_pct > 20:
        return {
            "inventory_result": result,
            "should_escalate": True,
            "escalation_reason": f"Only {result.qty_available}{result.unit} available, buyer wants {rfq.quantity}{rfq.unit}",
        }
    return {"inventory_result": result}


async def calculate_pricing_node(state: RFQState) -> dict:
    """Apply 5-level pricing rules."""
    inv = state["inventory_result"]
    rfq = state["parsed_rfq"]
    buyer_tier = BuyerTier.NEW
    if state.get("conversation") and state["conversation"].buyer:
        buyer_tier = state["conversation"].buyer.tier

    rules = PricingRules(
        seller_id=state["seller_id"],
        product_id=inv.product_id,
        markup_pct=15.0,
        max_discount_pct=10.0,
        volume_breaks=[VolumeBreak(min_qty=100, discount_pct=2.0), VolumeBreak(min_qty=500, discount_pct=5.0)],
    )

    result = calculate_price(inv.cost_price, rfq.quantity, rules, buyer_tier)
    return {"pricing_result": result}


QUOTE_PROMPT = """Generate a WhatsApp quote message in Hindi/Hinglish for a B2B buyer.
Seller name: {seller}
Product: {product} | Qty: {qty} {unit}
Rate: ₹{rate}/{unit} | Total: ₹{total} + GST ₹{gst} = ₹{grand_total}
Stock: {stock} {unit} available | Delivery: {delivery}
Discount: {discount}%

Rules:
- Keep it professional but warm (use "bhai", "ji" appropriately)
- Use emojis: ✅ for stock, 💰 for rate, 📦 for delivery, 💳 for total
- End with: "Confirm karna ho to reply karein: *HAAN* ✓"
- Sign as: "{seller} (Automated)"
- Max 500 characters"""


async def generate_quote_node(state: RFQState) -> dict:
    """Generate and return a WhatsApp-formatted quote."""
    rfq = state["parsed_rfq"]
    inv = state["inventory_result"]
    price = state["pricing_result"]

    msg = await get_llm_response(
        QUOTE_PROMPT.format(
            seller="Seller", product=rfq.product_name, qty=rfq.quantity,
            unit=rfq.unit, rate=price.final_price, total=price.total_amount,
            gst=price.gst_amount, grand_total=price.grand_total,
            stock=inv.qty_available, delivery=rfq.delivery_timeline or "1-2 din",
            discount=price.discount_applied,
        ),
        "Generate the quote message", temperature=0.4,
    )
    return {"response_message": msg, "current_state": ConversationState.QUOTE_SENT}


async def handle_confirmation_node(state: RFQState) -> dict:
    """Handle buyer confirmation (HAAN/YES/OK)."""
    msg = state["incoming_message"].strip().upper()
    positive = {"HAAN", "YES", "OK", "CONFIRM", "DONE", "HA", "HAN", "THEEK", "BOOK"}

    if any(word in msg for word in positive):
        return {"current_state": "confirmed"}
    return {"current_state": "rejected", "response_message": "Order cancel. Koi aur cheez chahiye to batayein!"}


async def handle_negotiation_node(state: RFQState) -> dict:
    """Handle buyer counter-offer."""
    conv = state.get("conversation")
    if conv and conv.negotiation_count >= conv.max_negotiations:
        return {"current_state": "max_reached", "should_escalate": True}

    # Extract counter price from message
    resp = await get_llm_response(
        "Extract the counter-offer price from this message. Return JSON: {\"price\": number_or_null}",
        state["incoming_message"], json_mode=True,
    )
    data = json.loads(resp)
    counter_price = data.get("price")

    if not counter_price:
        return {"current_state": "decline", "response_message": "Maaf kijiye, yeh humara best rate hai."}

    inv = state.get("inventory_result")
    rules = PricingRules(seller_id=state["seller_id"], product_id=inv.product_id if inv else "")
    result = check_counter_offer(counter_price, rules, inv.cost_price if inv else 0)

    return {"current_state": result["action"], "response_message": result.get("reason", "")}


async def process_order_node(state: RFQState) -> dict:
    """Execute the order: generate invoice, book courier, update inventory."""
    rfq = state["parsed_rfq"]
    price = state["pricing_result"]
    inv = state["inventory_result"]

    # Step 1: Generate invoice via Invosmith
    invoice = await invosmith_svc.generate_invoice(
        seller_id=state["seller_id"],
        buyer_name=state.get("buyer_name", "Buyer"),
        buyer_gstin="", buyer_address="",
        line_items=[{
            "description": rfq.product_name, "qty": rfq.quantity,
            "unit": rfq.unit, "rate": price.final_price,
            "hsn": "0000", "gst_rate": price.gst_rate,
        }],
    )

    # Step 2: Book courier via Shiprocket
    shipment = None
    try:
        shipment = await shiprocket_svc.create_order_and_book(
            order_id=invoice.get("invoice_number", "ORD-001"),
            buyer_name=state.get("buyer_name", "Buyer"),
            buyer_phone=state["buyer_phone"],
            buyer_address="",  # TODO: fetch from buyer profile
            buyer_pincode="121001",  # TODO: fetch from buyer
            buyer_city="Faridabad",
            buyer_state="Haryana",
            seller_name="",
            pickup_pincode="121001",
            items=[{"name": rfq.product_name, "qty": rfq.quantity, "rate": price.final_price}],
            total_amount=price.grand_total,
            weight=rfq.quantity if rfq.unit == "kg" else 1.0,
        )
    except Exception as e:
        logger.error(f"Shiprocket booking failed: {e}")

    # Step 3: Decrement inventory
    await inventory_svc.decrement_stock(state["seller_id"], inv.product_id, rfq.quantity)

    # Build response message
    msg_lines = [
        "✅ Order confirmed!",
        f"📄 Invoice: {invoice.get('invoice_number', 'N/A')}",
        f"💳 Total: ₹{price.grand_total}",
    ]

    if shipment and shipment.get("awb_number"):
        msg_lines.append(f"🚚 Courier: {shipment.get('courier_name', 'N/A')}")
        msg_lines.append(f"📦 AWB: {shipment['awb_number']}")
        msg_lines.append(f"📍 Track: {shipment.get('tracking_url', '')}")
    else:
        msg_lines.append("📦 Dispatch details aapko jaldi milenge")

    msg_lines.append("\nInvoice PDF bhej rahe hain...")

    return {
        "response_message": "\n".join(msg_lines),
        "should_send_document": True,
        "document_url": invoice.get("pdf_url"),
        "current_state": ConversationState.ORDER_CONFIRMED,
    }


async def escalate_node(state: RFQState) -> dict:
    """Escalate to seller for manual handling."""
    reason = state.get("escalation_reason", "Manual review needed")
    return {
        "response_message": f"Is order ke baare mein seller se baat hogi. Thoda wait karein. 🙏",
        "should_escalate": True,
        "escalation_reason": reason,
    }


async def handle_clarification_node(state: RFQState) -> dict:
    """Send clarification question to buyer."""
    rfq = state.get("parsed_rfq")
    question = rfq.clarification_question if rfq else "Kaunsa product aur kitna chahiye?"
    return {"response_message": question}
