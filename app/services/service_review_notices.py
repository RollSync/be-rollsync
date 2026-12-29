# Alerts that wait on an admin: a dispatch finalized with swaps to decide
# (urgent, so always by email) and a stock count closed for approval. Every
# active admin gets them.

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.constants.const_notify import (
    COUNT_WAITING_EVENT_KEY_FORMAT,
    DISPATCH_REVIEW_EVENT_KEY_FORMAT,
    KIND_COUNT_WAITING,
    KIND_DISPATCH_REVIEW,
    SUBJECT_COUNT_WAITING,
    SUBJECT_DISPATCH_REVIEW,
    TEMPLATE_COUNT_WAITING,
    TEMPLATE_DISPATCH_REVIEW,
)
from app.repositories.repo_users import UserRepositoryInf
from app.services.service_notify import Notice, NotifyServiceInf, recipientOf


# A dispatch with swaps waiting, as the alert names it.
@dataclass(frozen=True)
class DispatchReviewNotice:
    dispatchId: int
    dispatchNo: str
    customer: str
    loadNo: str
    swaps: int


# A closed count waiting for approval, with what it found.
@dataclass(frozen=True)
class CountWaitingNotice:
    countId: int
    countNo: str
    scope: str
    matched: int
    problems: int


class ReviewNoticesInf(ABC):
    @abstractmethod
    async def dispatchNeedsReview(self, notice: DispatchReviewNotice) -> None: ...

    @abstractmethod
    async def countWaiting(self, notice: CountWaitingNotice) -> None: ...


@dataclass(frozen=True)
class ReviewNoticesDependencies:
    users: UserRepositoryInf
    notify: NotifyServiceInf


class ReviewNotices(ReviewNoticesInf):
    def __init__(self, deps: ReviewNoticesDependencies) -> None:
        self.users = deps.users
        self.notify = deps.notify

    async def dispatchNeedsReview(self, notice: DispatchReviewNotice) -> None:
        subject = SUBJECT_DISPATCH_REVIEW.format(
            dispatchNo=notice.dispatchNo, customer=notice.customer
        )
        eventKey = DISPATCH_REVIEW_EVENT_KEY_FORMAT.format(dispatchId=notice.dispatchId)
        payload = {
            "dispatchId": notice.dispatchId,
            "dispatchNo": notice.dispatchNo,
            "customer": notice.customer,
            "loadNo": notice.loadNo,
            "swaps": notice.swaps,
        }
        await self.toAdmins(
            Notice(KIND_DISPATCH_REVIEW, TEMPLATE_DISPATCH_REVIEW, subject, eventKey, payload)
        )

    async def countWaiting(self, notice: CountWaitingNotice) -> None:
        subject = SUBJECT_COUNT_WAITING.format(countNo=notice.countNo)
        eventKey = COUNT_WAITING_EVENT_KEY_FORMAT.format(countId=notice.countId)
        payload = {
            "countId": notice.countId,
            "countNo": notice.countNo,
            "scope": notice.scope,
            "matched": notice.matched,
            "problems": notice.problems,
        }
        await self.toAdmins(
            Notice(KIND_COUNT_WAITING, TEMPLATE_COUNT_WAITING, subject, eventKey, payload)
        )

    async def toAdmins(self, notice: Notice) -> None:
        for user in await self.users.listActiveAdmins():
            await self.notify.queue(recipientOf(user), notice)
