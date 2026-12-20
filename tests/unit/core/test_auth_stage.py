import pytest

from app.core.auth import SessionStage, StageFacts, stageOf
from app.core.permissions import Role


@pytest.mark.parametrize(
    ("facts", "stage"),
    [
        (StageFacts("pending", Role.ADMIN, True, True), SessionStage.MFA_PENDING),
        (StageFacts("none", Role.ADMIN, False, True), SessionStage.MFA_SETUP_REQUIRED),
        (StageFacts("verified", Role.ADMIN, True, True), SessionStage.CREDENTIAL_CHANGE_REQUIRED),
        (StageFacts("none", Role.STAFF, False, True), SessionStage.CREDENTIAL_CHANGE_REQUIRED),
        (StageFacts("none", Role.STAFF, False, False), SessionStage.FULL),
        (StageFacts("verified", Role.ADMIN, True, False), SessionStage.FULL),
    ],
)
def testStageOrder(facts: StageFacts, stage: SessionStage) -> None:
    assert stageOf(facts) == stage
