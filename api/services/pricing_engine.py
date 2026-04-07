"""
5-level pricing engine for B2B sellers.
Handles: base markup → volume breaks → buyer tier discounts → seller overrides → floor price guard.
"""

import logging
from api.models.schemas import PricingRules, PricingResult, BuyerTier

logger = logging.getLogger(__name__)

# Default buyer tier discounts
TIER_DISCOUNTS = {
    BuyerTier.NEW: 0.0,
    BuyerTier.REGULAR: 2.0,
    BuyerTier.VIP: 5.0,
    BuyerTier.TRUSTED: 7.0,
}


def calculate_price(
    cost_price: float,
    quantity: float,
    rules: PricingRules,
    buyer_tier: BuyerTier = BuyerTier.NEW,
    seller_override_price: float = None,
    gst_rate: float = 18.0,
) -> PricingResult:
    """
    Calculate the quoted price using the 5-level pricing hierarchy.

    Level 1: Base price = cost × (1 + markup_pct/100)
    Level 2: Volume discount (if quantity exceeds break thresholds)
    Level 3: Buyer tier discount
    Level 4: Seller manual override (if provided)
    Level 5: Floor price guard (never go below floor)

    Returns:
        PricingResult with all calculations
    """

    # ─── Level 1: Base markup ──────────────────────
    base_price = cost_price * (1 + rules.markup_pct / 100)

    # ─── Level 2: Volume breaks ────────────────────
    volume_discount = 0.0
    for vb in sorted(rules.volume_breaks, key=lambda x: x.min_qty, reverse=True):
        if quantity >= vb.min_qty:
            volume_discount = vb.discount_pct
            break

    price_after_volume = base_price * (1 - volume_discount / 100)

    # ─── Level 3: Buyer tier discount ──────────────
    tier_discount = TIER_DISCOUNTS.get(buyer_tier, 0.0)
    total_discount = min(volume_discount + tier_discount, rules.max_discount_pct)
    price_after_tier = base_price * (1 - total_discount / 100)

    # ─── Level 4: Seller override ──────────────────
    if seller_override_price is not None:
        final_price = seller_override_price
    else:
        final_price = price_after_tier

    # ─── Level 5: Floor price guard ────────────────
    is_above_floor = True
    if rules.floor_price and final_price < rules.floor_price:
        final_price = rules.floor_price
        is_above_floor = False  # Hit the floor
        logger.warning(
            f"Price hit floor for product {rules.product_id}: "
            f"calculated={price_after_tier:.2f}, floor={rules.floor_price:.2f}"
        )

    # ─── Calculate totals ──────────────────────────
    total_amount = round(final_price * quantity, 2)
    gst_amount = round(total_amount * gst_rate / 100, 2)
    grand_total = round(total_amount + gst_amount, 2)

    return PricingResult(
        base_price=round(base_price, 2),
        final_price=round(final_price, 2),
        discount_applied=round(total_discount, 2),
        total_amount=total_amount,
        gst_amount=gst_amount,
        grand_total=grand_total,
        gst_rate=gst_rate,
        is_above_floor=is_above_floor,
    )


def check_counter_offer(
    counter_price: float,
    rules: PricingRules,
    cost_price: float,
) -> dict:
    """
    Evaluate a buyer's counter-offer against seller's pricing rules.

    Returns:
        {
            "acceptable": bool,
            "reason": str,
            "suggested_counter": float or None,
            "action": "accept" | "counter" | "decline"
        }
    """
    floor = rules.floor_price or (cost_price * 1.05)  # Min 5% margin if no floor set

    if counter_price >= floor:
        return {
            "acceptable": True,
            "reason": "Counter-offer is above floor price",
            "suggested_counter": None,
            "action": "accept",
        }

    # How far below floor?
    gap_pct = ((floor - counter_price) / floor) * 100

    if gap_pct <= 5:
        # Close enough — counter with floor price
        return {
            "acceptable": False,
            "reason": f"Counter is {gap_pct:.1f}% below minimum. Suggesting floor price.",
            "suggested_counter": floor,
            "action": "counter",
        }
    else:
        # Too far below — decline
        return {
            "acceptable": False,
            "reason": f"Counter is {gap_pct:.1f}% below minimum. Cannot match.",
            "suggested_counter": None,
            "action": "decline",
        }
