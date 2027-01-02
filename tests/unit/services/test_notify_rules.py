# Who gets a notice on which channel, when quiet hours hold it back, how
# failed sends are retried, and that every email template renders.

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.constants.const_auth import NEW_DEVICE_LOOKBACK_DAYS, SESSION_RETENTION_DAYS
from app.constants.const_notify import OUTBOX_MAX_ATTEMPTS
from app.dependencies.deps_notify import TEMPLATES_PATH, buildTemplateRenderer
from app.services.service_channels import ChannelSendError, OutboundMessage
from app.services.service_notify import ChannelChoices, Recipient, Route, quietUntil, routesFor
from app.services.service_outbox import failed

IST = ZoneInfo("Asia/Kolkata")
WITH_WHATSAPP = Recipient(
    userId=1, email="a@example.com", phone="+919812345678", whatsappOptedIn=True
)
EMAIL_ROUTE = Route(channel="email", address="a@example.com")
WHATSAPP_ROUTE = Route(channel="whatsapp", address="+919812345678")

# Sample values for each email template (every value the template reads).
TEMPLATE_SAMPLES: dict[str, dict[str, object]] = {
    "security_new_device": {
        "ip": "203.0.113.9",
        "device": "<b>Firefox</b>",
        "at": "2026-12-21T10:50:00Z",
    },
    "security_mfa_reset": {"email": "a@example.com", "at": "2026-12-21T10:50:00Z"},
    "test_email": {"at": "2026-12-21T10:50:00Z"},
    "hold_expiring": {
        "holdId": 7,
        "holdNo": "H-000007",
        "customer": "<b>Prime</b> Flexipack",
        "rollCount": 3,
        "totalKg": "1250.50",
        "expiresAt": "2026-12-21T10:50:00Z",
    },
    "hold_expired": {
        "holdId": 7,
        "holdNo": "H-000007",
        "customer": "<b>Prime</b> Flexipack",
        "rollCount": 3,
        "totalKg": "1250.50",
        "expiredAt": "2026-12-21T10:50:00Z",
        "releasedRolls": 3,
    },
}
# Templates that show no time: each with its sample and a line it must show.
UNTIMED_SAMPLES: dict[str, tuple[dict[str, object], str]] = {
    "offer": (
        {
            "offerNo": "OF-2627-000018",
            "company": "<b>Acme</b> Films",
            "companyEmail": "sales@acme.example",
            "companyPhone": "98200 00000",
            "customer": "Prime Flexipack",
            "rolls": "3 rolls",
            "validUntil": "04 Jan 2027",
            "grandTotal": "1,23,456.00",
        },
        "OF-2627-000018",
    ),
    "dispatch_review": (
        {
            "dispatchId": 14,
            "dispatchNo": "D-2627-000014",
            "customer": "Prime Flexipack",
            "loadNo": "L-000003",
            "swaps": 2,
        },
        "with 2 swaps: a different roll of the same spec",
    ),
    "count_waiting": (
        {
            "countId": 5,
            "countNo": "SC-000005",
            "scope": "Bay A",
            "matched": 40,
            "problems": 1,
        },
        "40 matched, 1 roll needs a decision",
    ),
    "recon_waiting": (
        {
            "inwardId": 9,
            "inwardNo": "IN-000009",
            "supplier": "Northline Poly",
            "differences": "3 differences",
        },
        "3 differences to decide",
    ),
    "low_stock": (
        {
            "levelId": 2,
            "spec": "BOPP Metalized · 12 mic",
            "freeKg": "1,850",
            "freeRolls": 6,
            "minKg": "3,000",
            "minRolls": None,
        },
        "1,850 kg free in 6 rolls",
    ),
    "integrity": (
        {
            "rolls": "2 rolls",
            "issues": [
                {"rollNo": "S 44702", "status": "on_hold", "issue": "status vs open hold mismatch"}
            ],
            "more": 1,
        },
        "status vs open hold mismatch",
    ),
    "override_used": (
        {
            "by": "Asha Rao",
            "dispatchId": 12,
            "dispatchNo": "D-2627-000012",
            "customer": "Prime Flexipack",
            "rolls": "2 rolls",
            "reason": "Customer swapped orders",
        },
        "Customer swapped orders",
    ),
    "digest": (
        {
            "greeting": "Good morning, Rakesh.",
            "headline": "3 holds end today and 2 specs are low on stock.",
            "longDay": "Friday, 18 December 2026",
            "figuresAt": "8:00 am",
            "films": [{"film": "BOPP Gloss", "kg": "2,86,400", "rolls": 812}],
            "filmsTotal": {"kg": "2,86,400", "rolls": 812},
            "holdsEnding": [
                {
                    "holdNo": "H-000221",
                    "customer": "Metro Pouches",
                    "rolls": "4 rolls",
                    "kg": "1,388.4",
                    "at": "3:40 pm",
                }
            ],
            "holdsNote": "14 active holds · 214 rolls",
            "dispatches": [],
            "dispatchesNote": "Thu 17 Dec · no swaps",
            "dispatchesTotal": {"rolls": "0 rolls", "kg": "0"},
            "inwards": [],
            "reconsLine": "No open packing-list differences.",
            "countsLine": "No stock checks open.",
            "lowStock": [
                {"spec": "PET · 12 mic", "free": "14 rolls free", "level": "level 20 rolls"}
            ],
        },
        "3 holds end today and 2 specs are low on stock.",
    ),
}


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 21, hour, minute, tzinfo=IST)


@pytest.mark.parametrize(
    ("now", "window", "expected"),
    [
        (at(22), "21:00-07:00", datetime(2026, 12, 22, 7, 0, tzinfo=IST)),
        (at(3), "21:00-07:00", at(7)),
        (at(7), "21:00-07:00", None),
        (at(12), "21:00-07:00", None),
        (at(13, 30), "13:00-14:00", at(14)),
        (at(14), "13:00-14:00", None),
        (at(12), "00:00-00:00", None),
    ],
)
def testQuietUntil(now: datetime, window: str, expected: datetime | None) -> None:
    assert quietUntil(now, window) == expected


def testEmailIsOnAndWhatsAppOffByDefault() -> None:
    assert routesFor(WITH_WHATSAPP, ChannelChoices(urgent=False, saved={})) == [EMAIL_ROUTE]


def testUrgentKindsGoByEmailEvenWhenTurnedOff() -> None:
    choices = ChannelChoices(urgent=True, saved={"email": False})
    assert routesFor(WITH_WHATSAPP, choices) == [EMAIL_ROUTE]


def testWhatsAppNeedsPhoneOptInAndChoice() -> None:
    wanted = ChannelChoices(urgent=False, saved={"email": False, "whatsapp": True})
    assert routesFor(WITH_WHATSAPP, wanted) == [WHATSAPP_ROUTE]
    notOptedIn = Recipient(userId=1, email="a@example.com", phone="+919812345678")
    assert routesFor(notOptedIn, wanted) == []


def message(attempts: int) -> OutboundMessage:
    return OutboundMessage(
        rowId=1,
        channel="email",
        template="t",
        toAddress="a@example.com",
        subject="s",
        payload={},
        attempts=attempts,
    )


@pytest.mark.parametrize(("attempts", "gapMinutes"), [(1, 1), (2, 2), (3, 4), (7, 64)])
def testRetriesWaitLongerEachTime(attempts: int, gapMinutes: int) -> None:
    before = datetime.now(UTC)
    result = failed(message(attempts), ChannelSendError("busy", permanent=False))
    assert result.status == "pending"
    gap = result.at - before
    assert timedelta(minutes=gapMinutes) <= gap < timedelta(minutes=gapMinutes, seconds=5)


def testTheLastTryOrAPermanentErrorIsDead() -> None:
    temporary = ChannelSendError("busy", permanent=False)
    assert failed(message(OUTBOX_MAX_ATTEMPTS), temporary).status == "dead"
    assert failed(message(1), ChannelSendError("bad address", permanent=True)).status == "dead"


def testSessionsAreKeptAsLongAsTheNewDeviceCheckLooksBack() -> None:
    assert SESSION_RETENTION_DAYS >= NEW_DEVICE_LOOKBACK_DAYS


def emailTemplates() -> list[str]:
    return sorted(
        path.stem for path in (TEMPLATES_PATH / "email").glob("*.txt") if path.stem[0] != "_"
    )


def testEveryEmailTemplateHasSamples() -> None:
    assert emailTemplates() == sorted([*TEMPLATE_SAMPLES, *UNTIMED_SAMPLES])
    for name in emailTemplates():
        assert Path(TEMPLATES_PATH / "email" / f"{name}.html").exists()


@pytest.mark.parametrize("name", sorted(TEMPLATE_SAMPLES))
def testEveryEmailTemplateRenders(name: str) -> None:
    renderer = buildTemplateRenderer("Asia/Kolkata")
    context = {**TEMPLATE_SAMPLES[name], "subject": "Subject", "appUrl": "https://app.example"}
    text = renderer.render(f"email/{name}.txt", context)
    html = renderer.render(f"email/{name}.html", context)
    assert "21 Dec 2026, 4:20 PM IST" in text
    assert "21 Dec 2026, 4:20 PM IST" in html


@pytest.mark.parametrize("name", sorted(UNTIMED_SAMPLES))
def testEveryUntimedEmailTemplateRenders(name: str) -> None:
    renderer = buildTemplateRenderer("Asia/Kolkata")
    sample, shown = UNTIMED_SAMPLES[name]
    context = {**sample, "subject": "Subject", "appUrl": "https://app.example"}
    assert shown in renderer.render(f"email/{name}.txt", context)
    assert shown in renderer.render(f"email/{name}.html", context)


def testTheOfferEmailEscapesTheCompanyName() -> None:
    renderer = buildTemplateRenderer("Asia/Kolkata")
    sample, _ = UNTIMED_SAMPLES["offer"]
    context = {**sample, "subject": "Subject", "appUrl": "https://app.example"}
    assert "&lt;b&gt;Acme&lt;/b&gt; Films" in renderer.render("email/offer.html", context)


def testTheDigestTextKeepsABlankLineBetweenItsSections() -> None:
    renderer = buildTemplateRenderer("Asia/Kolkata")
    sample, _ = UNTIMED_SAMPLES["digest"]
    context = {**sample, "subject": "Subject", "appUrl": "https://app.example"}
    text = renderer.render("email/digest.txt", context)
    for heading in ("HOLDS ENDING", "YESTERDAY'S DIS", "YESTERDAY'S REC", "LOW STOCK", "Figures"):
        before = text.split(heading)[0]
        assert before.endswith("\n\n"), heading
        assert not before.endswith("\n\n\n"), heading


def testValuesAreEscapedInHtmlEmails() -> None:
    renderer = buildTemplateRenderer("Asia/Kolkata")
    context = {**TEMPLATE_SAMPLES["security_new_device"], "subject": "S", "appUrl": "https://a"}
    html = renderer.render("email/security_new_device.html", context)
    assert "&lt;b&gt;Firefox&lt;/b&gt;" in html
    assert "<b>Firefox" not in html


@pytest.mark.parametrize(
    ("count", "expected"), [(1, "Its 1 roll is back"), (3, "Its 3 rolls are back")]
)
def testTheExpiredHoldEmailCountsItsRolls(count: int, expected: str) -> None:
    renderer = buildTemplateRenderer("Asia/Kolkata")
    sample = {**TEMPLATE_SAMPLES["hold_expired"], "releasedRolls": count}
    context = {**sample, "subject": "S", "appUrl": "https://a"}
    assert expected in renderer.render("email/hold_expired.txt", context)
    assert expected in renderer.render("email/hold_expired.html", context)


@pytest.mark.parametrize(
    ("count", "free", "level"),
    [(1, "free in 1 roll (", "The level is 1 roll."), (2, "free in 2 rolls (", "is 2 rolls.")],
)
def testTheLowStockEmailCountsItsRolls(count: int, free: str, level: str) -> None:
    renderer = buildTemplateRenderer("Asia/Kolkata")
    sample = {**UNTIMED_SAMPLES["low_stock"][0], "freeRolls": count, "minKg": None}
    context = {**sample, "minRolls": count, "subject": "S", "appUrl": "https://a"}
    for name in ("email/low_stock.txt", "email/low_stock.html"):
        shown = renderer.render(name, context)
        assert free in shown
        assert level in shown
