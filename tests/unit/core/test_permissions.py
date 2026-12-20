from app.core.permissions import ROLE_PERMISSIONS, Permission, Role, hasPermission


def testAdminHasEveryPermission() -> None:
    assert ROLE_PERMISSIONS[Role.ADMIN] == frozenset(Permission)


def testViewersNeverSeePricesOrChangeAnything() -> None:
    assert ROLE_PERMISSIONS[Role.VIEWER] == {Permission.VIEW_STOCK, Permission.MANAGE_OWN_ACCOUNT}
    assert not hasPermission(Role.VIEWER, Permission.VIEW_PRICES)


def testStaffCannotDoAdminOnlyActions() -> None:
    for permission in (
        Permission.WRITE_OFF,
        Permission.CANCEL_DISPATCH,
        Permission.MANAGE_PRICES,
        Permission.RESOLVE_SWAPS,
        Permission.MANAGE_USERS,
    ):
        assert not hasPermission(Role.STAFF, permission)
