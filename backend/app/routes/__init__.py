"""Flask REST API blueprints registry (3 existing + 10 core domain blueprints)."""

from app.routes.ai_routes import ai_bp
from app.routes.admin_routes import admin_bp
from app.routes.analytics_routes import analytics_bp
from app.routes.atm_routes import atm_bp
from app.routes.auth_routes import auth_bp
from app.routes.cards_routes import cards_bp
from app.routes.customer_routes import customer_bp
from app.routes.dashboard_routes import dashboard_bp
from app.routes.deposit_routes import deposit_bp
from app.routes.email_routes import email_bp
from app.routes.notifications_routes import notifications_bp
from app.routes.transactions_routes import transactions_bp
from app.routes.transfer_routes import transfer_bp
from app.routes.withdrawal_routes import withdrawal_bp

ALL_BLUEPRINTS = (
    auth_bp,
    email_bp,
    customer_bp,
    dashboard_bp,
    deposit_bp,
    withdrawal_bp,
    atm_bp,
    cards_bp,
    transfer_bp,
    analytics_bp,
    transactions_bp,
    notifications_bp,
    ai_bp,
    admin_bp,
)

__all__ = [
    "ALL_BLUEPRINTS",
    "admin_bp",
    "ai_bp",
    "analytics_bp",
    "atm_bp",
    "auth_bp",
    "cards_bp",
    "customer_bp",
    "dashboard_bp",
    "deposit_bp",
    "email_bp",
    "notifications_bp",
    "transactions_bp",
    "transfer_bp",
    "withdrawal_bp",
]
