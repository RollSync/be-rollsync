# The one place every route file is mounted under /api/v1. Each new business
# area adds one include_router line here.

from fastapi import APIRouter

from app.constants.const_app import API_PREFIX
from app.routes import (
    route_audit,
    route_auth,
    route_counts,
    route_dispatch,
    route_health,
    route_holds,
    route_inwards,
    route_labels,
    route_loads,
    route_masters,
    route_mfa,
    route_notify,
    route_offers,
    route_overview,
    route_packing,
    route_prices,
    route_reconciliation,
    route_reports,
    route_rolls,
    route_settings,
    route_stock_levels,
    route_users,
)

apiRouter = APIRouter(prefix=API_PREFIX)

apiRouter.include_router(route_health.router)
apiRouter.include_router(route_auth.router)
apiRouter.include_router(route_mfa.router)
apiRouter.include_router(route_users.router)
apiRouter.include_router(route_masters.router)
apiRouter.include_router(route_audit.router)
apiRouter.include_router(route_settings.router)
apiRouter.include_router(route_notify.router)
apiRouter.include_router(route_inwards.router)
apiRouter.include_router(route_rolls.router)
apiRouter.include_router(route_holds.router)
apiRouter.include_router(route_labels.router)
apiRouter.include_router(route_reports.router)
apiRouter.include_router(route_packing.router)
apiRouter.include_router(route_dispatch.router)
apiRouter.include_router(route_prices.router)
apiRouter.include_router(route_offers.router)
apiRouter.include_router(route_loads.router)
apiRouter.include_router(route_counts.router)
apiRouter.include_router(route_overview.router)
apiRouter.include_router(route_stock_levels.router)
apiRouter.include_router(route_reconciliation.router)
