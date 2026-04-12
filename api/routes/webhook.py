"""
WhatsApp webhook — Meta Cloud API verification and message processing.
Routes incoming messages through the LangGraph agent.
"""

from fastapi import APIRouter, Request, HTTPException, Query
import logging

from api.config import get_settings
from api.services.whatsapp import WhatsAppService
from api.services.voice import WhisperService
from api.agents.graph import build_rfq_graph
from api.models.schemas import ConversationContext, AgentMode
from api.utils.database import get_seller_for_buyer, upsert_buyer, save_quote

router = APIRouter()
logger = logging.getLogger(__name__)
wa = WhatsAppService()
whisper = WhisperService()

# Compile graph once at module load
_graph = None


def get_graph():
    global _graph
    if _graph is None:
        _graph = build_rfq_graph()
    return _graph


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
    msg_id = parsed["message_id"]

    # ─── Voice Note Transcription ─────────────────
    if parsed["type"] == "audio" and text == "[VOICE_NOTE]":
        # Extract media_id from the webhook payload
        try:
            audio_msg = body["entry"][0]["changes"][0]["value"]["messages"][0]
            media_id = audio_msg.get("audio", {}).get("id")
            if media_id:
                transcribed = await whisper.transcribe_whatsapp_voice(media_id)
                if transcribed:
                    text = transcribed
                    logger.info(f"🎙️ Voice transcribed: {text[:80]}...")
                else:
                    await wa.send_text(sender, "Maaf kijiye, voice message samajh nahi aaya. Text mein bhejein? 🙏")
                    return {"status": "transcription_failed"}
        except Exception as e:
            logger.error(f"Voice note processing failed: {e}")

    logger.info(f"📩 Message from {sender}: {text[:80]}...")

    # Mark as read immediately (blue ticks)
    try:
        await wa.mark_read(msg_id)
    except Exception:
        pass  # Non-critical

    # ─── Seller Routing ───────────────────────────
    # Look up which seller this buyer belongs to
    seller_info = await get_seller_for_buyer(sender)
    if seller_info:
        seller_id = seller_info["seller_id"]
    else:
        # Default seller for unregistered buyers
        # TODO: Multi-seller onboarding flow
        seller_id = "default_seller"
        # Auto-create buyer record
        await upsert_buyer(seller_id, sender, parsed.get("sender_name", ""))

    # ─── Conversation State ───────────────────────
    redis_store = request.app.state.redis
    conversation = await redis_store.get_conversation(seller_id, sender)

    # ─── Run LangGraph Agent ──────────────────────
    graph = get_graph()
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

    try:
        result = await graph.ainvoke(initial_state)
    except Exception as e:
        logger.error(f"Agent execution failed: {e}")
        await wa.send_text(sender, "Maaf kijiye, kuch technical issue hai. Kripya thodi der baad try karein. 🙏")
        return {"status": "error", "error": str(e)}

    # ─── Send Response ────────────────────────────
    if result.get("response_message"):
        await wa.send_text(sender, result["response_message"])

    if result.get("should_send_document") and result.get("document_url"):
        await wa.send_document(sender, result["document_url"], "invoice.pdf", "Invoice attached ✅")

    # ─── Seller Escalation ────────────────────────
    if result.get("should_escalate") and seller_info:
        escalation_msg = (
            f"⚠️ *Escalation Alert*\n"
            f"Buyer: {parsed.get('sender_name', sender)}\n"
            f"Reason: {result.get('escalation_reason', 'Unknown')}\n"
            f"Message: {text[:100]}"
        )
        try:
            seller_wa = seller_info.get("whatsapp_number")
            if seller_wa:
                await wa.send_text(seller_wa, escalation_msg)
        except Exception:
            logger.warning("Failed to send escalation to seller")

    # ─── Persist Conversation State ───────────────
    ctx = ConversationContext(
        seller_id=seller_id,
        buyer_phone=sender,
        state=result.get("current_state"),
        parsed_rfq=result.get("parsed_rfq"),
        inventory_result=result.get("inventory_result"),
        pricing_result=result.get("pricing_result"),
    )
    await redis_store.save_conversation(ctx)

    # ─── Persist Quote to DB ──────────────────────
    if result.get("pricing_result") and result.get("parsed_rfq"):
        try:
            rfq = result["parsed_rfq"]
            price = result["pricing_result"]
            await save_quote({
                "conversation_id": ctx.id,
                "seller_id": seller_id,
                "buyer_phone": sender,
                "product_name": rfq.product_name,
                "quantity": rfq.quantity,
                "unit": rfq.unit,
                "quoted_price": price.final_price,
                "total_amount": price.total_amount,
                "gst_amount": price.gst_amount,
                "grand_total": price.grand_total,
            })
        except Exception as e:
            logger.warning(f"Quote persistence failed (non-critical): {e}")

    return {"status": "processed"}


@router.post("/test")
async def test_message(request: Request):
    """
    Test endpoint — simulate an incoming WhatsApp message.
    POST /webhook/test with JSON: {"from": "919876543210", "text": "200 kg dhaniya rate batao"}
    """
    body = await request.json()

    # Build fake webhook payload in Meta's format
    fake_payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "messages": [{
                        "from": body.get("from", "919999999999"),
                        "type": "text",
                        "id": "test-msg-id",
                        "text": {"body": body.get("text", "test")},
                    }],
                    "contacts": [{
                        "profile": {"name": body.get("name", "Test Buyer")}
                    }],
                }
            }]
        }]
    }

    # Process through the same pipeline (but skip actual WhatsApp sending)
    parsed = wa.parse_incoming_message(fake_payload)
    if not parsed:
        return {"error": "Parse failed"}

    seller_id = "default_seller"
    redis_store = request.app.state.redis
    conversation = await redis_store.get_conversation(seller_id, parsed["sender"])

    graph = get_graph()
    result = await graph.ainvoke({
        "seller_id": seller_id,
        "buyer_phone": parsed["sender"],
        "buyer_name": parsed.get("sender_name", ""),
        "incoming_message": parsed["text"],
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
    })

    # Save state
    ctx = ConversationContext(
        seller_id=seller_id,
        buyer_phone=parsed["sender"],
        state=result.get("current_state"),
        parsed_rfq=result.get("parsed_rfq"),
    )
    await redis_store.save_conversation(ctx)

    return {
        "status": "processed",
        "response": result.get("response_message", ""),
        "state": str(result.get("current_state")),
        "parsed_rfq": result.get("parsed_rfq").dict() if result.get("parsed_rfq") else None,
        "pricing": result.get("pricing_result").dict() if result.get("pricing_result") else None,
    }
