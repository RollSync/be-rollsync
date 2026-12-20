# Role -> permissions: the one table (system design §9). Endpoints check a
# permission with require(Permission.X), never a role name. Step-up (a fresh
# 2FA code) is decided per action, not per permission.

from enum import StrEnum
from types import MappingProxyType


class Role(StrEnum):
    ADMIN = "admin"
    STAFF = "staff"
    VIEWER = "viewer"


class Permission(StrEnum):
    # everyone
    VIEW_STOCK = "view_stock"  # stock, holds, dispatches, reports, master lists, Excel downloads
    MANAGE_OWN_ACCOUNT = "manage_own_account"  # own email alerts, own 2FA, own password
    # staff and admin
    RECEIVE_STOCK = "receive_stock"  # inward, including OCR
    EDIT_ROLLS = "edit_rolls"  # available or on-hold rolls, with a version check
    MANAGE_PARTIES = "manage_parties"  # customers and suppliers
    MANAGE_HOLDS = "manage_holds"  # create and release
    PACK = "pack"
    DISPATCH = "dispatch"
    SCAN_LOADS = "scan_loads"  # scan onto a loading list, finalize it
    SCAN_COUNTS = "scan_counts"
    RECONCILE = "reconcile"  # upload a packing list and run the check
    VIEW_PRICES = "view_prices"  # viewers never see prices
    MANAGE_OFFERS = "manage_offers"  # build and issue offers
    # admin only
    EXTEND_HOLDS = "extend_holds"  # past the default, or no expiry
    OVERRIDE_HOLDS = "override_holds"  # dispatch a roll held for another customer
    EDIT_CLOSED_ROLLS = "edit_closed_rolls"  # dispatched or written off, with a reason
    CANCEL_DISPATCH = "cancel_dispatch"  # cancel, or take a return
    WRITE_OFF = "write_off"
    CANCEL_INWARD = "cancel_inward"
    MANAGE_COUNTS = "manage_counts"  # start, close, approve a stock count
    DECIDE_RECONCILIATION = "decide_reconciliation"
    RESOLVE_SWAPS = "resolve_swaps"
    MANAGE_PRICES = "manage_prices"
    MANAGE_STOCK_LEVELS = "manage_stock_levels"
    MANAGE_FILMS = "manage_films"  # films and treatments
    MANAGE_USERS = "manage_users"
    RESET_MFA = "reset_mfa"  # another user's 2FA
    MANAGE_SETTINGS = "manage_settings"
    VIEW_AUDIT = "view_audit"


VIEWER_PERMISSIONS = frozenset({Permission.VIEW_STOCK, Permission.MANAGE_OWN_ACCOUNT})
STAFF_PERMISSIONS = VIEWER_PERMISSIONS | {
    Permission.RECEIVE_STOCK,
    Permission.EDIT_ROLLS,
    Permission.MANAGE_PARTIES,
    Permission.MANAGE_HOLDS,
    Permission.PACK,
    Permission.DISPATCH,
    Permission.SCAN_LOADS,
    Permission.SCAN_COUNTS,
    Permission.RECONCILE,
    Permission.VIEW_PRICES,
    Permission.MANAGE_OFFERS,
}
ADMIN_PERMISSIONS = frozenset(Permission)

ROLE_PERMISSIONS = MappingProxyType(
    {Role.VIEWER: VIEWER_PERMISSIONS, Role.STAFF: STAFF_PERMISSIONS, Role.ADMIN: ADMIN_PERMISSIONS}
)


# Whether a role holds a permission.
def hasPermission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
