# WhatsApp RFQ/Invoice Agent 🤖📦

Autonomous B2B commerce agent that handles buyer RFQs on WhatsApp — from quote to invoice to dispatch — without the seller touching their phone.

## How It Works

```
Buyer WhatsApp → RFQ Agent → Mera Munshi (stock check) → Pricing Engine → Quote
                                                                           ↓
Buyer confirms  → Invosmith (GST invoice) → Shiprocket (courier) → Mera Munshi (stock update)
```

## Tech Stack

| Component | Technology | Cost |
|-----------|-----------|------|
| API Framework | FastAPI | Free |
| Agent Orchestration | LangGraph | Free |
| WhatsApp | Meta Cloud API | Free (1K msgs/mo) |
| LLM | Groq (Llama 3.3 70B) → Gemini 2.0 Flash | Free tier |
| Database | Supabase (Postgres + Auth + RLS) | Free tier |
| Cache | Redis (Upstash) | Free tier |
| Invoice | Invosmith API | Your product |
| Inventory | Mera Munshi API | Your product |
| Courier | Shiprocket API | Free dev account |

**Total infra cost: ₹0/mo during beta**

## Quick Start

```bash
# Clone and setup
cd whatsapp-rfq-agent
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # Fill in your keys

# Run
uvicorn api.main:app --reload --port 8001
```

## Architecture

- `api/agents/graph.py` — LangGraph state machine (10 nodes)
- `api/agents/nodes.py` — Node implementations
- `api/services/` — External integrations (WhatsApp, Inventory, Invoice, Pricing)
- `api/utils/llm.py` — Free-tier LLM abstraction (Groq → Gemini → Claude)
- `api/utils/redis_store.py` — Conversation state persistence

## License

MIT
