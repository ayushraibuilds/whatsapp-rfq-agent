-- WhatsApp RFQ Agent — Database Schema
-- Extends Mera Munshi with RFQ-specific tables

-- Buyers (per seller)
CREATE TABLE IF NOT EXISTS buyers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seller_id UUID NOT NULL REFERENCES auth.users(id),
    phone VARCHAR(20) NOT NULL,
    name VARCHAR(255),
    business_name VARCHAR(255),
    gstin VARCHAR(15),
    address TEXT,
    tier VARCHAR(20) DEFAULT 'new' CHECK (tier IN ('new', 'regular', 'vip', 'trusted')),
    order_count INTEGER DEFAULT 0,
    total_value DECIMAL(12, 2) DEFAULT 0,
    credit_limit DECIMAL(12, 2) DEFAULT 0,
    outstanding_amount DECIMAL(12, 2) DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(seller_id, phone)
);

-- Pricing rules (per seller per product)
CREATE TABLE IF NOT EXISTS pricing_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seller_id UUID NOT NULL REFERENCES auth.users(id),
    product_id VARCHAR(255) NOT NULL,
    markup_pct DECIMAL(5, 2) DEFAULT 15.0,
    max_discount_pct DECIMAL(5, 2) DEFAULT 10.0,
    floor_price DECIMAL(10, 2),
    volume_breaks JSONB DEFAULT '[]',
    gst_rate DECIMAL(5, 2) DEFAULT 18.0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(seller_id, product_id)
);

-- RFQ quotes
CREATE TABLE IF NOT EXISTS rfq_quotes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id VARCHAR(255) NOT NULL,
    seller_id UUID NOT NULL REFERENCES auth.users(id),
    buyer_phone VARCHAR(20) NOT NULL,
    product_name VARCHAR(255) NOT NULL,
    quantity DECIMAL(10, 2) NOT NULL,
    unit VARCHAR(20) DEFAULT 'kg',
    quoted_price DECIMAL(10, 2) NOT NULL,
    floor_price DECIMAL(10, 2),
    total_amount DECIMAL(12, 2),
    gst_amount DECIMAL(12, 2),
    grand_total DECIMAL(12, 2),
    delivery_estimate VARCHAR(100),
    status VARCHAR(20) DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected', 'expired', 'negotiating')),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ DEFAULT (NOW() + INTERVAL '48 hours')
);

-- Orders
CREATE TABLE IF NOT EXISTS orders (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seller_id UUID NOT NULL REFERENCES auth.users(id),
    buyer_id UUID REFERENCES buyers(id),
    quote_id UUID REFERENCES rfq_quotes(id),
    invoice_id VARCHAR(255),
    invoice_url TEXT,
    invoice_number VARCHAR(50),
    awb_number VARCHAR(100),
    tracking_url TEXT,
    courier_name VARCHAR(100),
    amount DECIMAL(12, 2) NOT NULL,
    gst_amount DECIMAL(12, 2),
    grand_total DECIMAL(12, 2),
    payment_status VARCHAR(20) DEFAULT 'pending',
    status VARCHAR(20) DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'invoiced', 'dispatched', 'delivered', 'cancelled')),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Buyer tiers configuration
CREATE TABLE IF NOT EXISTS buyer_tiers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seller_id UUID NOT NULL REFERENCES auth.users(id),
    tier_name VARCHAR(20) NOT NULL,
    discount_pct DECIMAL(5, 2) DEFAULT 0,
    auto_approve_limit DECIMAL(12, 2) DEFAULT 0,
    min_orders_to_upgrade INTEGER DEFAULT 3,
    UNIQUE(seller_id, tier_name)
);

-- Product aliases (for matching buyer queries to catalog)
CREATE TABLE IF NOT EXISTS product_aliases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    seller_id UUID NOT NULL REFERENCES auth.users(id),
    product_id VARCHAR(255) NOT NULL,
    canonical_name VARCHAR(255) NOT NULL,
    alias VARCHAR(255) NOT NULL,
    language VARCHAR(10) DEFAULT 'hi',
    UNIQUE(seller_id, product_id, alias)
);

-- RLS policies
ALTER TABLE buyers ENABLE ROW LEVEL SECURITY;
ALTER TABLE pricing_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE rfq_quotes ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Sellers see own buyers" ON buyers FOR ALL USING (seller_id = auth.uid());
CREATE POLICY "Sellers see own pricing" ON pricing_rules FOR ALL USING (seller_id = auth.uid());
CREATE POLICY "Sellers see own quotes" ON rfq_quotes FOR ALL USING (seller_id = auth.uid());
CREATE POLICY "Sellers see own orders" ON orders FOR ALL USING (seller_id = auth.uid());
