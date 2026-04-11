"""
Unit tests for the pricing engine.
No external dependencies — tests pure business logic.
"""

import pytest
from api.services.pricing_engine import calculate_price, check_counter_offer
from api.models.schemas import PricingRules, BuyerTier, VolumeBreak


# ─── Fixtures ─────────────────────────────────────

@pytest.fixture
def basic_rules():
    return PricingRules(
        seller_id="test-seller",
        product_id="dhaniya-001",
        markup_pct=15.0,
        max_discount_pct=10.0,
        floor_price=60.0,
        volume_breaks=[
            VolumeBreak(min_qty=100, discount_pct=2.0),
            VolumeBreak(min_qty=500, discount_pct=5.0),
        ],
    )


# ─── Basic Pricing ────────────────────────────────

def test_basic_markup(basic_rules):
    """Cost ₹100 × 15% markup = ₹115 base price."""
    result = calculate_price(100.0, 10, basic_rules, BuyerTier.NEW)
    assert result.base_price == 115.0
    assert result.final_price == 115.0  # No discounts for NEW + small qty


def test_volume_discount_100kg(basic_rules):
    """100+ kg → 2% volume discount."""
    result = calculate_price(100.0, 100, basic_rules, BuyerTier.NEW)
    # Base: 115, Volume disc: 2%, Tier disc: 0%, Total disc: 2%
    assert result.discount_applied == 2.0
    expected_price = 115.0 * (1 - 2.0/100)  # 112.70
    assert result.final_price == round(expected_price, 2)


def test_volume_discount_500kg(basic_rules):
    """500+ kg → 5% volume discount."""
    result = calculate_price(100.0, 500, basic_rules, BuyerTier.NEW)
    assert result.discount_applied == 5.0


def test_vip_buyer_discount(basic_rules):
    """VIP buyers get 5% tier discount."""
    result = calculate_price(100.0, 10, basic_rules, BuyerTier.VIP)
    # Volume disc: 0%, Tier disc: 5%, Total: 5%
    assert result.discount_applied == 5.0


def test_max_discount_cap(basic_rules):
    """Volume + Tier discounts are capped at max_discount_pct."""
    # 500 kg (5% vol) + VIP (5% tier) = 10% total → capped at 10%
    result = calculate_price(100.0, 500, basic_rules, BuyerTier.VIP)
    assert result.discount_applied == 10.0  # max_discount_pct cap


def test_trusted_buyer_capped(basic_rules):
    """TRUSTED gets 7% tier, but volume + tier shouldn't exceed max."""
    # 500 kg (5% vol) + TRUSTED (7% tier) = 12% → capped at 10%
    result = calculate_price(100.0, 500, basic_rules, BuyerTier.TRUSTED)
    assert result.discount_applied == 10.0


# ─── Floor Price Guard ────────────────────────────

def test_floor_price_blocks_under(basic_rules):
    """If discounted price drops below floor, enforce floor."""
    # Cost ₹50, markup 15% = ₹57.50. Floor is ₹60.
    result = calculate_price(50.0, 10, basic_rules, BuyerTier.NEW)
    assert result.final_price == 60.0  # Floor enforced
    assert result.is_above_floor is False


def test_above_floor_passes(basic_rules):
    """Price above floor should pass through."""
    result = calculate_price(100.0, 10, basic_rules, BuyerTier.NEW)
    assert result.final_price > basic_rules.floor_price
    assert result.is_above_floor is True


# ─── GST Calculations ────────────────────────────

def test_gst_calculation(basic_rules):
    """GST should be 18% of total amount."""
    result = calculate_price(100.0, 10, basic_rules, BuyerTier.NEW)
    expected_total = 115.0 * 10  # 1150
    expected_gst = round(expected_total * 18 / 100, 2)
    assert result.total_amount == expected_total
    assert result.gst_amount == expected_gst
    assert result.grand_total == expected_total + expected_gst


# ─── Counter Offer Evaluation ────────────────────

def test_counter_above_floor_accepted(basic_rules):
    """Counter-offer above floor should be accepted."""
    result = check_counter_offer(65.0, basic_rules, 50.0)
    assert result["acceptable"] is True
    assert result["action"] == "accept"


def test_counter_below_floor_close(basic_rules):
    """Counter just below floor → suggest floor price."""
    result = check_counter_offer(58.0, basic_rules, 50.0)
    # 58 is 3.3% below floor (60)
    assert result["action"] == "counter"
    assert result["suggested_counter"] == 60.0


def test_counter_way_below_floor(basic_rules):
    """Counter far below floor → decline."""
    result = check_counter_offer(40.0, basic_rules, 50.0)
    assert result["action"] == "decline"
    assert result["acceptable"] is False


def test_counter_no_floor():
    """If no floor set, auto-floor at cost + 5%."""
    rules = PricingRules(seller_id="s", product_id="p", floor_price=None)
    result = check_counter_offer(53.0, rules, 50.0)
    # Auto-floor: 50 * 1.05 = 52.50. Counter 53 > 52.50 → accept
    assert result["action"] == "accept"
