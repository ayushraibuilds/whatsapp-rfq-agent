"""
RFQ Parser — LLM-powered extraction of structured data from Hinglish messages.
Handles abbreviations, dialects, multi-product requests, and voice note transcripts.
"""

import json
import logging
from api.models.schemas import ParsedRFQ
from api.utils.llm import get_llm_response

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an Indian B2B trade order parser. Extract structured order details from buyer WhatsApp messages.

RULES:
1. Messages are in Hindi, English, or Hinglish — handle all three
2. Common abbreviations: "kg" = kilograms, "pcs" = pieces, "dz" = dozen, "qtl" = quintal (100kg)
3. If the buyer asks for multiple products, set is_multi_product=true and list them
4. If the message is unclear, set needs_clarification=true and write clarification_question in Hindi
5. Confidence must reflect how sure you are about the extraction (0.0 to 1.0)
6. If quantity or product cannot be determined, set confidence < 0.5

OUTPUT FORMAT (JSON):
{
  "product_name": "string — canonical product name",
  "quantity": number,
  "unit": "kg|pcs|dozen|quintal|litre|meter|box",
  "delivery_timeline": "string or null — e.g., 'aaj', 'kal', '2 din mein'",
  "quality_specs": "string or null — any quality requirement mentioned",
  "is_multi_product": boolean,
  "additional_products": [{"product_name": "...", "quantity": ..., "unit": "..."}],
  "confidence": number,
  "needs_clarification": boolean,
  "clarification_question": "string in Hindi or null"
}

EXAMPLES:
- "200 kg dhaniya bhejo kal" → product_name:"dhaniya", quantity:200, unit:"kg", delivery_timeline:"kal"
- "bhai 5 dozen white shirt M size" → product_name:"white shirt M size", quantity:5, unit:"dozen"
- "rate kya hai?" → needs_clarification:true, clarification_question:"Kaunse product ka rate chahiye?"
- "200 kg dhaniya, 100 kg haldi, 50 kg jeera" → is_multi_product:true, product_name:"dhaniya", quantity:200, additional_products:[{haldi,100,kg},{jeera,50,kg}]
"""


async def parse_rfq(message: str, seller_product_catalog: list[str] = None) -> ParsedRFQ:
    """
    Parse a buyer's WhatsApp message into structured RFQ data.

    Args:
        message: Raw text from WhatsApp (Hindi/English/Hinglish)
        seller_product_catalog: Optional list of seller's product names for matching

    Returns:
        ParsedRFQ with extracted details
    """
    user_prompt = f"Buyer message: \"{message}\""

    if seller_product_catalog:
        catalog_str = ", ".join(seller_product_catalog)
        user_prompt += f"\n\nSeller's product catalog: [{catalog_str}]"
        user_prompt += "\nMatch the buyer's request to the closest product in the catalog."

    try:
        response = await get_llm_response(
            system_prompt=SYSTEM_PROMPT,
            user_message=user_prompt,
            json_mode=True,
            temperature=0.1,
        )

        data = json.loads(response)
        return ParsedRFQ(**data)

    except json.JSONDecodeError:
        logger.error(f"Failed to parse LLM JSON response for message: {message}")
        return ParsedRFQ(
            product_name="",
            quantity=0,
            unit="kg",
            confidence=0.0,
            needs_clarification=True,
            clarification_question="Maaf kijiye, aapka message samajh nahi aaya. Kaunsa product aur kitna chahiye?",
        )

    except Exception as e:
        logger.error(f"RFQ parsing error: {e}")
        return ParsedRFQ(
            product_name="",
            quantity=0,
            unit="kg",
            confidence=0.0,
            needs_clarification=True,
            clarification_question="Kuch technical issue hai. Kripya dobara try karein.",
        )
