"""Route package — re-export all routers."""

from api.routes.webhook import router as webhook_router
from api.routes.stubs import sellers_router, buyers_router, orders_router

# Create module-level aliases for main.py imports
class _Router:
    pass

sellers = _Router()
sellers.router = sellers_router

buyers = _Router()
buyers.router = buyers_router

orders = _Router()
orders.router = orders_router

webhook = _Router()
webhook.router = webhook_router
