"""
Redis-backed conversation state store.
Manages multi-turn WhatsApp conversations with TTL expiration.
"""

import json
import redis.asyncio as redis
from typing import Optional
from api.models.schemas import ConversationContext
from datetime import datetime


class RedisStore:
    """Async Redis wrapper for conversation state persistence."""

    def __init__(self, redis_url: str, ttl_hours: int = 48):
        self.redis_url = redis_url
        self.ttl_seconds = ttl_hours * 3600
        self._redis: Optional[redis.Redis] = None

    async def connect(self):
        self._redis = redis.from_url(
            self.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )

    async def disconnect(self):
        if self._redis:
            await self._redis.close()

    def _key(self, seller_id: str, buyer_phone: str) -> str:
        """Conversation key: unique per seller-buyer pair."""
        return f"rfq:conv:{seller_id}:{buyer_phone}"

    async def get_conversation(
        self, seller_id: str, buyer_phone: str
    ) -> Optional[ConversationContext]:
        """Retrieve active conversation for a seller-buyer pair."""
        key = self._key(seller_id, buyer_phone)
        data = await self._redis.get(key)
        if data:
            return ConversationContext(**json.loads(data))
        return None

    async def save_conversation(self, ctx: ConversationContext):
        """Save/update conversation state with TTL refresh."""
        key = self._key(ctx.seller_id, ctx.buyer_phone)
        ctx.updated_at = datetime.utcnow()
        await self._redis.setex(
            key,
            self.ttl_seconds,
            ctx.model_dump_json(),
        )

    async def delete_conversation(self, seller_id: str, buyer_phone: str):
        """Remove conversation (on completion or expiry)."""
        key = self._key(seller_id, buyer_phone)
        await self._redis.delete(key)

    async def get_pending_quotes(self, seller_id: str) -> list[str]:
        """List all active conversations for a seller (for dashboard)."""
        pattern = f"rfq:conv:{seller_id}:*"
        keys = []
        async for key in self._redis.scan_iter(match=pattern):
            keys.append(key)
        return keys
