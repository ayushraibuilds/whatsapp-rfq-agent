"""
WhatsApp webhook routes — handles Meta Cloud API verification and incoming messages.
"""

from fastapi import APIRouter, Request, HTTPException, Query
import logging
from api.config import get_settings
from api.services.whatsapp import WhatsAppService
from api.agents.graph import build_rfq_graph
from api.models.schemas import ConversationContext, AgentMode

router = APIRouter()
logger = logging.getLogger(__name__)
wa = WhatsAppService()


@router.get("")
async def verify_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    """Meta webhook verification endpoint."""
    settings = get_settings()
    if hub_mode == "subscribe" and hub_verify_token == settings.whatsapp_verify_token:
        return int(hub_challenge)
    raise HTTPException(status_code=403, detail="Verification failed")


@router.post("")
async def receive_message(request: Request):
    """Process incoming WhatsApp messages through the LangGraph agent."""
    body = await request.json()
    parsed = wa.parse_incoming_message(body)

    if not parsed:
        return {"status": "ignored"}

    sender = parsed["sender"]
    text = parsed["text"]
    logger.info(f"Message from {sender}: {text}")

    # Mark as read immediately
    await wa.mark_read(parsed["message_id"])

    # TODO: Look up seller_id from buyer's phone number
    seller_id = "default_seller"

    # Check for existing conversation in Redis
    redis_store = request.app.state.redis
    conversation = await redis_store.get_conversation(seller_id, sender)

    # Build and run the LangGraph agent
    graph = build_rfq_graph()
    initial_state = {
        "seller_id": seller_id,
        "buyer_phone": sender,
        "buyer_name": parsed.get("sender_name", ""),
        "incoming_message": text,
        "conversation": conversation,
        "current_state": None,
        "parsed_rfq": None,
        "inventory_result": None,
        "pricing_result": None,
        "quote": None,
        "response_message": "",
        "should_send_document": False,
        "document_url": None,
        "should_escalate": False,
        "mode": AgentMode.APPROVAL,
    }

    result = await graph.ainvoke(initial_state)

    # Send response back via WhatsApp
    if result.get("response_message"):
        await wa.send_text(sender, result["response_message"])

    if result.get("should_send_document") and result.get("document_url"):
        await wa.send_document(sender, result["document_url"], "invoice.pdf", "Invoice attached")

    # Save updated conversation state
    ctx = ConversationContext(
        seller_id=seller_id,
        buyer_phone=sender,
        state=result.get("current_state"),
        parsed_rfq=result.get("parsed_rfq"),
        inventory_result=result.get("inventory_result"),
        pricing_result=result.get("pricing_result"),
    )
    await redis_store.save_conversation(ctx)

    return {"status": "processed"}
