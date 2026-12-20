# The one place every route file is mounted under /api/v1. Each new business
# area adds one include_router line here.

from fastapi import APIRouter

from app.constants.const_app import API_PREFIX
from app.routes import route_health

apiRouter = APIRouter(prefix=API_PREFIX)

apiRouter.include_router(route_health.router)
