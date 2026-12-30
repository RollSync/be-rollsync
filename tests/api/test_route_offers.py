# Offers through the API: the rules and letterhead readiness, available rolls
# priced for a customer, drafts priced and totalled, issuing (refused without
# a letterhead or with a roll gone; the PDF and image frozen), sending by
# email (the PDF attached) or WhatsApp, holding from an offer (accepted),
# cancelling, expiry, the stock sheet and who may see what.

import hashlib
import json
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.core.database import Database
from app.core.logs import getLogger
from app.dependencies.deps_files import buildFileStore
from app.dependencies.deps_notify import SendingKit, buildOutboxService, buildTemplateRenderer
from app.dependencies.deps_offers import buildOfferExpiryService
from app.pkg.mail.fake_mailer import FakeMailer
from tests.api.test_route_prices import madePrice
from tests.api.test_route_rolls import ROWS, fieldErrors, receive, rollIds
from tests.support.accounts import DbProbe
from tests.support.holds import createHold, hold, madeHold
from tests.support.offers import (
    OFFERS,
    act,
    createOffer,
    fillLetterhead,
    issuedOffer,
    madeOffer,
    offer,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
async def stock(staffClient: AsyncClient, masters: dict[str, int], db: DbProbe) -> dict[str, int]:
    await receive(staffClient, masters["mill"], *ROWS)
    return await rollIds(db)


# A general BOPP 20 mic price, and Prime's own for BOPP Corona 20 mic 1000 mm.
@pytest.fixture
async def prices(adminClient: AsyncClient, customers: dict[str, int], stock: Any) -> None:
    await madePrice(adminClient, ratePerKg="182.50")
    await madePrice(
        adminClient,
        customerId=customers["prime"],
        treatment="Corona",
        widthMm="1000",
        ratePerKg="179.00",
    )


async def testTheRulesSayWhetherTheLetterheadIsReady(
    staffClient: AsyncClient, viewerClient: AsyncClient, db: DbProbe
) -> None:
    rules = (await staffClient.get(f"{OFFERS}/rules")).json()["data"]
    assert (rules["gstPct"], rules["validityDays"], rules["canManage"]) == ("18", 7, True)
    assert rules["defaultValidUntil"] == (date.today() + timedelta(days=7)).isoformat()
    assert rules["letterhead"]["missing"] == ["company name", "GSTIN"]
    assert rules["letterhead"]["logoMaxBytes"] == 512 * 1024
    await fillLetterhead(db)
    ready = (await staffClient.get(f"{OFFERS}/rules")).json()["data"]["letterhead"]
    assert (ready["ready"], ready["missing"]) == (True, [])
    assert (await viewerClient.get(f"{OFFERS}/rules")).status_code == 403


async def testAvailableRollsArePricedForTheCustomer(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], prices: None
) -> None:
    await madeHold(staffClient, customers["apex"], [stock["S 3"]])
    page = await staffClient.get(f"{OFFERS}/candidates", params={"customerId": customers["prime"]})
    assert page.status_code == 200, page.text
    data = page.json()["data"]
    byRoll = {item["rollNo"]: item for item in data["items"]}
    assert set(byRoll) == {"S 1", "S 2"}
    assert (byRoll["S 1"]["ratePerKg"], byRoll["S 1"]["source"]) == (
        "179.00",
        "Customer price · BOPP · Corona · 20 mic · 1,000 mm",
    )
    assert (byRoll["S 2"]["ratePerKg"], byRoll["S 2"]["source"]) == (
        "182.50",
        "Price list · BOPP · 20 mic",
    )
    assert (data["customerHasPrices"], data["total"]) == (True, 2)
    other = await staffClient.get(f"{OFFERS}/candidates", params={"customerId": customers["apex"]})
    assert other.json()["data"]["customerHasPrices"] is False
    gone = await staffClient.get(f"{OFFERS}/candidates", params={"customerId": customers["closed"]})
    assert "customerId" in fieldErrors(gone)


async def testADraftIsPricedTotalledAndCanBeChanged(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    prices: None,
    db: DbProbe,
) -> None:
    draft = await madeOffer(
        staffClient, customers["prime"], [(stock["S 1"], "179.00"), (stock["S 2"], "185.00")]
    )
    assert draft["offerNo"].startswith("OF-")
    assert draft["status"] == "draft"
    first, second = draft["lines"]
    assert (first["listRate"], first["amount"], first["priceId"] is not None) == (
        "179.00",
        "89500.00",
        True,
    )
    assert (second["listRate"], second["ratePerKg"], second["priceId"]) == (
        "182.50",
        "185.00",
        None,
    )
    assert draft["totals"] == {
        "rolls": 2,
        "kg": "1010.50",
        "subtotal": "183942.50",
        "gstPct": "18.00",
        "gstAmount": "33109.65",
        "grandTotal": "217052.15",
    }
    assert (draft["actions"]["edit"], draft["actions"]["download"]) == (True, False)
    listed = (await staffClient.get(OFFERS)).json()["data"]["items"][0]
    assert listed["specSummary"] == "BOPP · Corona · 20 mic · +1 more"
    changed = await staffClient.put(
        f"{OFFERS}/{draft['id']}",
        json={
            "version": draft["version"],
            "customerId": customers["prime"],
            "validUntil": draft["validUntil"],
            "terms": "Changed terms",
            "lines": [{"rollId": stock["S 2"], "ratePerKg": "182.50"}],
        },
    )
    assert changed.status_code == 200, changed.text
    after = changed.json()["data"]
    assert (after["version"], after["terms"], after["totals"]["subtotal"]) == (
        2,
        "Changed terms",
        "93166.25",
    )
    assert after["lines"][0]["priceId"] is not None
    logged = await db.fetchval("SELECT changes FROM audit_log WHERE action = 'offer.update'")
    assert json.loads(logged) == {
        "terms": {"old": draft["terms"], "new": "Changed terms"},
        "rolls": {"old": 2, "new": 1},
        "subtotal": {"old": "183942.50", "new": "93166.25"},
    }
    preview = await staffClient.get(f"{OFFERS}/{draft['id']}/preview.pdf")
    assert (preview.status_code, preview.content[:5]) == (200, b"%PDF-")
    stale = await act(staffClient, draft["id"], "issue", version=1)
    assert stale.status_code == 409


async def testADraftIsRefusedForPastDatesRepeatsAndHeldRolls(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int]
) -> None:
    past = await createOffer(
        staffClient,
        customers["prime"],
        [(stock["S 1"], "180")],
        validUntil=(date.today() - timedelta(days=1)).isoformat(),
    )
    assert "validUntil" in fieldErrors(past)
    twice = await createOffer(
        staffClient, customers["prime"], [(stock["S 1"], "180"), (stock["S 1"], "181")]
    )
    assert "lines" in fieldErrors(twice)
    await madeHold(staffClient, customers["apex"], [stock["S 2"]])
    held = await createOffer(staffClient, customers["prime"], [(stock["S 2"], "180")])
    assert held.status_code == 409
    assert held.json()["data"]["rolls"][0]["rollNo"] == "S 2"


async def testIssuingNeedsTheLetterheadAndFreezesThePdfAndImage(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    prices: None,
    db: DbProbe,
) -> None:
    draft = await madeOffer(staffClient, customers["prime"], [(stock["S 1"], "179.00")])
    refused = await act(staffClient, draft["id"], "issue")
    assert refused.status_code == 400
    assert "company name and GSTIN" in refused.json()["message"]
    await fillLetterhead(db)
    issued = await act(staffClient, draft["id"], "issue")
    assert issued.status_code == 200, issued.text
    data = issued.json()["data"]
    assert (data["status"], data["issuedBy"] is not None) == ("issued", True)
    assert data["actions"] == {
        "edit": False,
        "issue": False,
        "send": True,
        "cancel": True,
        "hold": True,
        "download": True,
        "image": True,
    }
    pdf = await staffClient.get(f"{OFFERS}/{draft['id']}/pdf")
    assert (pdf.status_code, pdf.content[:5]) == (200, b"%PDF-")
    stored = await db.fetchval("SELECT pdf_sha256 FROM offers WHERE id = $1", draft["id"])
    assert bytes(stored) == hashlib.sha256(pdf.content).digest()
    image = await staffClient.get(f"{OFFERS}/{draft['id']}/image")
    assert (image.status_code, image.content[:8]) == (200, PNG_SIGNATURE)
    edit = await staffClient.put(
        f"{OFFERS}/{draft['id']}",
        json={
            "version": data["version"],
            "customerId": customers["prime"],
            "validUntil": data["validUntil"],
            "terms": "x",
            "lines": [{"rollId": stock["S 1"], "ratePerKg": "1"}],
        },
    )
    assert edit.status_code == 400
    assert (await staffClient.get(f"{OFFERS}/{draft['id']}/preview.pdf")).status_code == 400


async def testIssuingRefusesARollThatIsNoLongerAvailable(
    staffClient: AsyncClient, customers: dict[str, int], stock: dict[str, int], db: DbProbe
) -> None:
    await fillLetterhead(db)
    draft = await madeOffer(staffClient, customers["prime"], [(stock["S 1"], "180")])
    held = await madeHold(staffClient, customers["apex"], [stock["S 1"]])
    refused = await act(staffClient, draft["id"], "issue")
    assert refused.status_code == 409
    assert held["holdNo"] in refused.json()["data"]["rolls"][0]["reason"]
    line = (await offer(staffClient, draft["id"]))["lines"][0]
    assert (line["available"], line["heldFor"]["customerName"]) == (False, "Apex Packaging")


async def testSendingEmailsThePdfOrMarksAWhatsAppShare(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
    database: Database,
    settings: Settings,
) -> None:
    await fillLetterhead(db)
    draft = await madeOffer(staffClient, customers["prime"], [(stock["S 1"], "180")])
    early = await act(staffClient, draft["id"], "send", to="buyer@prime.example")
    assert early.status_code == 400
    issued = await act(staffClient, draft["id"], "issue")
    pdfKey = await db.fetchval("SELECT pdf_key FROM offers WHERE id = $1", draft["id"])
    noEmail = await act(staffClient, draft["id"], "send")
    assert "to" in fieldErrors(noEmail)
    sent = await act(staffClient, draft["id"], "send", to="buyer@prime.example")
    assert sent.status_code == 200, sent.text
    data = sent.json()["data"]
    assert (data["status"], data["sentVia"], data["sentTo"]) == (
        "sent",
        "email",
        "buyer@prime.example",
    )
    assert issued.json()["data"]["version"] + 1 == data["version"]
    row = (await db.fetch("SELECT * FROM notification_outbox WHERE kind = 'offer'"))[0]
    assert (row["to_address"], row["to_user_id"], row["template"]) == (
        "buyer@prime.example",
        None,
        "offer",
    )
    mailer = FakeMailer()
    kit = SendingKit(
        mailer=mailer,
        renderer=buildTemplateRenderer(settings.timezone),
        fileStore=buildFileStore(settings),
        appUrl=settings.publicUrl,
        logger=getLogger("test.offers"),
    )
    async with database.sessionFactory() as session:
        await buildOutboxService(session, kit).dispatchDue()
    email = mailer.sent[0]
    assert email.subject == f"Offer {data['offerNo']} from Acme Films Pvt Ltd"
    attachment = email.attachments[0]
    assert (attachment.fileName, attachment.mediaType) == (
        f"{data['offerNo']}.pdf",
        "application/pdf",
    )
    assert attachment.content.startswith(b"%PDF-")
    assert pdfKey.startswith("offers/")
    audit = await db.fetchval(
        "SELECT changes FROM audit_log WHERE action = 'offer.send' ORDER BY id DESC LIMIT 1"
    )
    assert json.loads(audit) == {
        "status": {"old": "issued", "new": "sent"},
        "sentVia": {"old": None, "new": "email"},
        "sentTo": {"old": None, "new": "buyer@prime.example"},
    }
    shared = await act(staffClient, draft["id"], "send", channel="whatsapp")
    assert (shared.json()["data"]["sentVia"], shared.json()["data"]["sentTo"]) == (
        "whatsapp",
        None,
    )


async def testHoldingFromAnOfferAcceptsIt(
    staffClient: AsyncClient,
    viewerClient: AsyncClient,
    adminClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
) -> None:
    await fillLetterhead(db)
    issued = await issuedOffer(
        staffClient, customers["prime"], [(stock["S 1"], "180"), (stock["S 2"], "181")]
    )
    stranger = await createHold(
        staffClient, customers["prime"], [stock["S 3"]], offerId=issued["id"]
    )
    assert "rollIds" in fieldErrors(stranger)
    other = await createHold(staffClient, customers["apex"], [stock["S 1"]], offerId=issued["id"])
    assert "offerId" in fieldErrors(other)
    made = await createHold(staffClient, customers["prime"], [stock["S 1"]], offerId=issued["id"])
    assert made.status_code == 200, made.text
    held = made.json()["data"]
    assert held["offer"] == {"id": issued["id"], "offerNo": issued["offerNo"]}
    accepted = await offer(staffClient, issued["id"])
    assert (accepted["status"], accepted["hold"]["holdNo"]) == ("accepted", held["holdNo"])
    assert accepted["acceptedAt"] is not None
    assert accepted["actions"]["hold"] is False
    again = await createHold(staffClient, customers["prime"], [stock["S 2"]], offerId=issued["id"])
    assert "offerId" in fieldErrors(again)
    assert (await hold(staffClient, held["id"]))["offer"]["offerNo"] == issued["offerNo"]
    assert (await hold(viewerClient, held["id"]))["offer"] is None
    entries = (await adminClient.get("/api/v1/audit?entityType=offer")).json()["data"]["items"]
    changes = {entry["action"]: entry["changes"] for entry in entries}
    assert changes["offer.accept"] == {"status": {"old": "issued", "new": "accepted"}}
    assert changes["offer.issue"]["status"] == {"old": "draft", "new": "issued"}


async def testCancellingAndExpiry(
    staffClient: AsyncClient,
    customers: dict[str, int],
    stock: dict[str, int],
    db: DbProbe,
    database: Database,
    settings: Settings,
) -> None:
    await fillLetterhead(db)
    draft = await madeOffer(staffClient, customers["prime"], [(stock["S 1"], "180")])
    cancelled = await act(staffClient, draft["id"], "cancel", reason="Customer bought elsewhere")
    assert cancelled.json()["data"]["status"] == "cancelled"
    again = await act(staffClient, draft["id"], "cancel", reason="Again")
    assert again.status_code == 400
    live = await issuedOffer(staffClient, customers["apex"], [(stock["S 2"], "180")])
    await db.execute("ALTER TABLE offers DISABLE TRIGGER offers_guard")
    await db.execute(
        "UPDATE offers SET offer_date = current_date - 10, issued_at = now() - interval '10 days',"
        " valid_until = current_date - 3 WHERE id = $1",
        live["id"],
    )
    await db.execute("ALTER TABLE offers ENABLE TRIGGER offers_guard")
    async with database.sessionFactory() as session:
        assert await buildOfferExpiryService(session, settings).expireDue() == 1
    expired = await offer(staffClient, live["id"])
    assert (expired["status"], expired["actions"]["send"]) == ("expired", False)
    async with database.sessionFactory() as session:
        assert await buildOfferExpiryService(session, settings).expireDue() == 0


async def testTheStockSheetListsAvailableRollsBySpec(
    viewerClient: AsyncClient, staffClient: AsyncClient, customers: dict[str, int], stock: Any
) -> None:
    await madeHold(staffClient, customers["prime"], [stock["S 3"]])
    sheet = (await viewerClient.get(f"{OFFERS}/stock-sheet")).json()["data"]
    assert (sheet["specs"], sheet["rolls"], sheet["totalKg"]) == (2, 2, "1010.50")
    assert [row["widthMm"] for row in sheet["rows"]] == ["1200.0", "1000.0"]
    assert sheet["text"].startswith("Available stock · ")
    assert "BOPP · Corona · 20 mic · 1,000 mm: 1 roll, 500.00 kg" in sheet["text"]
    for view, name in (("summary", "rollsync-stock-2"), ("rolls", "rollsync-stock-rolls-2")):
        response = await viewerClient.get(f"{OFFERS}/stock-sheet.xlsx", params={"view": view})
        assert (response.status_code, response.content[:2]) == (200, b"PK")
        assert f'filename="{name}' in response.headers["content-disposition"]
    assert (await viewerClient.get(OFFERS)).status_code == 403
