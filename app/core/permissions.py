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
    SCAN_LOADS = "scan_loads"  # start, scan, finish and finalize a loading list
    SCAN_COUNTS = "scan_counts"  # start, scan and close a stock check
    RECONCILE = "reconcile"  # upload a packing list and run the check
    VIEW_PRICES = "view_prices"  # viewers never see prices
    MANAGE_OFFERS = "manage_offers"  # build and issue offers
    PRINT_LABELS = "print_labels"
    # admin only
    EXTEND_HOLDS = "extend_holds"  # past the default, or no expiry
    OVERRIDE_HOLDS = "override_holds"  # dispatch a roll held for another customer
    EDIT_CLOSED_ROLLS = "edit_closed_rolls"  # dispatched or written off, with a reason
    RENUMBER_LABELLED_ROLLS = "renumber_labelled_rolls"  # once the label is printed
    CANCEL_DISPATCH = "cancel_dispatch"  # cancel, or take a return
    WRITE_OFF = "write_off"
    CANCEL_INWARD = "cancel_inward"
    MANAGE_COUNTS = "manage_counts"  # approve, recount or cancel a stock check
    DECIDE_RECONCILIATION = "decide_reconciliation"
    RESOLVE_SWAPS = "resolve_swaps"  # decide what happened to a swapped held roll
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
    Permission.PRINT_LABELS,
}
ADMIN_PERMISSIONS = frozenset(Permission)

ROLE_PERMISSIONS = MappingProxyType(
    {Role.VIEWER: VIEWER_PERMISSIONS, Role.STAFF: STAFF_PERMISSIONS, Role.ADMIN: ADMIN_PERMISSIONS}
)


# Whether a role holds a permission.
def hasPermission(role: Role, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]


# The area each permission belongs to, for the role table on the Users screen.
PERMISSION_AREAS = MappingProxyType(
    {
        Permission.VIEW_STOCK: "stock",
        Permission.MANAGE_OWN_ACCOUNT: "account",
        Permission.RECEIVE_STOCK: "inward",
        Permission.EDIT_ROLLS: "stock",
        Permission.MANAGE_PARTIES: "masters",
        Permission.MANAGE_HOLDS: "holds",
        Permission.PACK: "dispatch",
        Permission.DISPATCH: "dispatch",
        Permission.SCAN_LOADS: "scanning",
        Permission.SCAN_COUNTS: "scanning",
        Permission.RECONCILE: "inward",
        Permission.VIEW_PRICES: "prices",
        Permission.MANAGE_OFFERS: "prices",
        Permission.PRINT_LABELS: "stock",
        Permission.EXTEND_HOLDS: "holds",
        Permission.OVERRIDE_HOLDS: "holds",
        Permission.EDIT_CLOSED_ROLLS: "stock",
        Permission.RENUMBER_LABELLED_ROLLS: "stock",
        Permission.CANCEL_DISPATCH: "dispatch",
        Permission.WRITE_OFF: "stock",
        Permission.CANCEL_INWARD: "inward",
        Permission.MANAGE_COUNTS: "counts",
        Permission.DECIDE_RECONCILIATION: "inward",
        Permission.RESOLVE_SWAPS: "dispatch",
        Permission.MANAGE_PRICES: "prices",
        Permission.MANAGE_STOCK_LEVELS: "stock",
        Permission.MANAGE_FILMS: "masters",
        Permission.MANAGE_USERS: "admin",
        Permission.RESET_MFA: "admin",
        Permission.MANAGE_SETTINGS: "admin",
        Permission.VIEW_AUDIT: "admin",
    }
)


# A role's permissions, sorted, as plain strings.
def permissionsOf(role: Role) -> list[str]:
    return sorted(permission.value for permission in ROLE_PERMISSIONS[role])
