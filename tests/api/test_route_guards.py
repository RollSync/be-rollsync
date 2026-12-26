# Every route must declare who may call it: a require/requireStepUp/allowStages
# guard. Only the routes listed here are public on purpose. Routes are read
# from each routes/route_*.py module (paths without the /api/v1 prefix).

import importlib
import pkgutil

from fastapi import APIRouter
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

import app.routes
from app.dependencies.deps_auth import AuthRule

PUBLIC_ROUTES = {
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("POST", "/auth/login"),
}


def hasAuthRule(dependant: Dependant) -> bool:
    return any(
        isinstance(child.call, AuthRule) or hasAuthRule(child) for child in dependant.dependencies
    )


def routeRouters() -> list[APIRouter]:
    names = [
        info.name
        for info in pkgutil.iter_modules(app.routes.__path__)
        if info.name.startswith("route_")
    ]
    return [importlib.import_module(f"app.routes.{name}").router for name in names]


def unguardedRoutes() -> set[tuple[str, str]]:
    return {
        (method, route.path)
        for router in routeRouters()
        for route in router.routes
        if isinstance(route, APIRoute) and not hasAuthRule(route.dependant)
        for method in route.methods or set()
    }


def testEveryRouteButThePublicOnesHasAnAuthRule() -> None:
    assert unguardedRoutes() == PUBLIC_ROUTES


def testTheWalkSeesEveryRouteModule() -> None:
    assert len(routeRouters()) == 11
