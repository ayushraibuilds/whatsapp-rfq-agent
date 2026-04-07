"""
LangGraph state machine for WhatsApp RFQ Agent.
7 states: Route → Parse → Inventory → Price → Quote → Confirm → Dispatch
"""

from typing import TypedDict, Optional
from langgraph.graph import StateGraph, END
from api.models.schemas import (
    ConversationState, ConversationContext, ParsedRFQ,
    InventoryCheckResult, PricingResult, Quote, AgentMode,
)


class RFQState(TypedDict):
    seller_id: str
    buyer_phone: str
    buyer_name: str
    incoming_message: str
    conversation: Optional[ConversationContext]
    current_state: ConversationState
    parsed_rfq: Optional[ParsedRFQ]
    inventory_result: Optional[InventoryCheckResult]
    pricing_result: Optional[PricingResult]
    quote: Optional[Quote]
    response_message: str
    should_send_document: bool
    document_url: Optional[str]
    should_escalate: bool
    mode: AgentMode


def build_rfq_graph() -> StateGraph:
    """Build and compile the LangGraph state machine."""
    from api.agents.nodes import (
        route_message, parse_rfq_node, check_inventory_node,
        calculate_pricing_node, generate_quote_node,
        handle_confirmation_node, handle_negotiation_node,
        process_order_node, escalate_node, handle_clarification_node,
    )

    graph = StateGraph(RFQState)

    graph.add_node("route", route_message)
    graph.add_node("parse_rfq", parse_rfq_node)
    graph.add_node("check_inventory", check_inventory_node)
    graph.add_node("calculate_pricing", calculate_pricing_node)
    graph.add_node("generate_quote", generate_quote_node)
    graph.add_node("handle_confirmation", handle_confirmation_node)
    graph.add_node("handle_negotiation", handle_negotiation_node)
    graph.add_node("process_order", process_order_node)
    graph.add_node("escalate", escalate_node)
    graph.add_node("clarify", handle_clarification_node)

    graph.set_entry_point("route")

    graph.add_conditional_edges("route", lambda s: s.get("current_state", "new_rfq"), {
        "new_rfq": "parse_rfq",
        "existing_quote_response": "handle_confirmation",
        "negotiation": "handle_negotiation",
        "unrelated": "escalate",
    })

    graph.add_conditional_edges("parse_rfq", lambda s: "clarify" if s.get("parsed_rfq", {}) and getattr(s.get("parsed_rfq"), "needs_clarification", False) else "check_inventory", {
        "clarify": "clarify",
        "check_inventory": "check_inventory",
    })

    graph.add_conditional_edges("check_inventory", lambda s: "unavailable" if not s.get("inventory_result") or (not s["inventory_result"].available and not s["inventory_result"].partial_fill) else "available", {
        "available": "calculate_pricing",
        "unavailable": "escalate",
    })

    graph.add_edge("calculate_pricing", "generate_quote")
    graph.add_edge("generate_quote", END)

    graph.add_conditional_edges("handle_confirmation", lambda s: s.get("current_state", "rejected"), {
        "confirmed": "process_order",
        "rejected": END,
        "negotiation": "handle_negotiation",
    })

    graph.add_edge("process_order", END)

    graph.add_conditional_edges("handle_negotiation", lambda s: s.get("current_state", "decline"), {
        "accept": "process_order",
        "counter": "generate_quote",
        "decline": END,
    })

    graph.add_edge("clarify", END)
    graph.add_edge("escalate", END)

    return graph.compile()
