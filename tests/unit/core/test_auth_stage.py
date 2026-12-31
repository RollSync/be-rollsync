import pytest

from app.constants.const_auth import MfaMode
from app.core.auth import SessionStage, StageFacts, asksForCode, stageOf
from app.core.permissions import Role

ADMINS = MfaMode.ADMINS


@pytest.mark.parametrize(
    ("facts", "stage"),
    [
        (StageFacts("pending", Role.ADMIN, True, True, ADMINS), SessionStage.MFA_PENDING),
        (StageFacts("none", Role.ADMIN, False, True, ADMINS), SessionStage.MFA_SETUP_REQUIRED),
        (
            StageFacts("verified", Role.ADMIN, True, True, ADMINS),
            SessionStage.CREDENTIAL_CHANGE_REQUIRED,
        ),
        (
            StageFacts("none", Role.STAFF, False, True, ADMINS),
            SessionStage.CREDENTIAL_CHANGE_REQUIRED,
        ),
        (StageFacts("none", Role.STAFF, False, False, ADMINS), SessionStage.FULL),
        (StageFacts("verified", Role.ADMIN, True, False, ADMINS), SessionStage.FULL),
    ],
)
def testStageOrder(facts: StageFacts, stage: SessionStage) -> None:
    assert stageOf(facts) == stage


# Off: no code is asked for and no one must set 2FA up; optional: only those
# who set it up are asked; everyone: staff must set it up too.
@pytest.mark.parametrize(
    ("facts", "stage"),
    [
        (StageFacts("pending", Role.ADMIN, True, False, MfaMode.OFF), SessionStage.FULL),
        (StageFacts("none", Role.ADMIN, False, False, MfaMode.OFF), SessionStage.FULL),
        (StageFacts("none", Role.ADMIN, False, False, MfaMode.OPTIONAL), SessionStage.FULL),
        (
            StageFacts("pending", Role.STAFF, True, False, MfaMode.OPTIONAL),
            SessionStage.MFA_PENDING,
        ),
        (
            StageFacts("none", Role.STAFF, False, False, MfaMode.EVERYONE),
            SessionStage.MFA_SETUP_REQUIRED,
        ),
        (StageFacts("none", Role.STAFF, False, False, ADMINS), SessionStage.FULL),
    ],
)
def testStageByMode(facts: StageFacts, stage: SessionStage) -> None:
    assert stageOf(facts) == stage


@pytest.mark.parametrize(
    ("mode", "enabled", "asks"),
    [
        (MfaMode.OFF, True, False),
        (MfaMode.OPTIONAL, False, False),
        (MfaMode.OPTIONAL, True, True),
        (MfaMode.ADMINS, True, True),
        (MfaMode.EVERYONE, True, True),
    ],
)
def testAsksForCode(mode: MfaMode, enabled: bool, asks: bool) -> None:
    assert asksForCode(mode, enabled) is asks
