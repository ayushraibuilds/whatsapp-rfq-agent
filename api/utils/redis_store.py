"""
Redis-backed conversation state store.
Gracefully degrades to in-memory dict if Redis is unavailable (dev mode).
"""

import json
import logging
from typing import Optional, Dict
from api.models.schemas import ConversationContext
from datetime import datetime

logger = logging.getLogger(__name__)


class RedisStore:
    """Async Redis wrapper with in-memory fallback for development."""

    def __init__(self, redis_url: str, ttl_hours: int = 48):
        self.redis_url = redis_url
        self.ttl_seconds = ttl_hours * 3600
        self._redis = None
        self._connected = False
        # In-memory fallback for when Redis is unavailable
        self._memory_store: Dict[str, str] = {}

    async def connect(self):
        """Connect to Redis. Fall back to in-memory if unavailable."""
        try:
            import redis.asyncio as redis_lib
            self._redis = redis_lib.from_url(
                self.redis_url,
                encoding="utf-8",
                decode_responses=True,
            )
            await self._redis.ping()
            self._connected = True
            logger.info("✅ Redis connected")
        except Exception as e:
            logger.warning(f"⚠️ Redis unavailable ({e}). Using in-memory store.")
            self._connected = False

    async def disconnect(self):
        if self._redis and self._connected:
            await self._redis.close()

    def _key(self, seller_id: str, buyer_phone: str) -> str:
        return f"rfq:conv:{seller_id}:{buyer_phone}"

    async def get_conversation(
        self, seller_id: str, buyer_phone: str
    ) -> Optional[ConversationContext]:
        key = self._key(seller_id, buyer_phone)
        try:
            if self._connected:
                data = await self._redis.get(key)
            else:
                data = self._memory_store.get(key)

            if data:
                return ConversationContext(**json.loads(data))
        except Exception as e:
            logger.error(f"Failed to get conversation: {e}")
        return None

    async def save_conversation(self, ctx: ConversationContext):
        key = self._key(ctx.seller_id, ctx.buyer_phone)
        ctx.updated_at = datetime.utcnow()
        payload = ctx.model_dump_json()

        try:
            if self._connected:
                await self._redis.setex(key, self.ttl_seconds, payload)
            else:
                self._memory_store[key] = payload
        except Exception as e:
            logger.error(f"Failed to save conversation: {e}")
            self._memory_store[key] = payload  # Fallback

    async def delete_conversation(self, seller_id: str, buyer_phone: str):
        key = self._key(seller_id, buyer_phone)
        try:
            if self._connected:
                await self._redis.delete(key)
            else:
                self._memory_store.pop(key, None)
        except Exception as e:
            logger.error(f"Failed to delete conversation: {e}")

    async def get_pending_quotes(self, seller_id: str) -> list:
        pattern = f"rfq:conv:{seller_id}:*"
        keys = []
        try:
            if self._connected:
                async for key in self._redis.scan_iter(match=pattern):
                    keys.append(key)
            else:
                keys = [k for k in self._memory_store if k.startswith(f"rfq:conv:{seller_id}:")]
        except Exception as e:
            logger.error(f"Failed to scan conversations: {e}")
        return keys
