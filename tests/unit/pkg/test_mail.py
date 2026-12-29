# The mail adapters turn each provider's answer into sent / retry later /
# give up, and the renderer escapes HTML and refuses missing values.

from pathlib import Path
from typing import Any

import aiosmtplib
import boto3
import pytest
from botocore.stub import Stubber
from jinja2 import UndefinedError

from app.pkg.mail.fake_mailer import FakeMailer
from app.pkg.mail.mailer import EmailAttachment, EmailMessage, MailDeliveryError
from app.pkg.mail.mime import toMime
from app.pkg.mail.ses_mailer import SesMailer, requestOf
from app.pkg.mail.smtp_mailer import SmtpMailer, SmtpOptions
from app.pkg.templates.renderer import TemplateRenderer

MESSAGE = EmailMessage(
    sender="RollSync <no-reply@rollsync.example>",
    to="user@example.com",
    subject="Hello",
    text="Plain body",
    html="<p>HTML body</p>",
)
SMTP = SmtpOptions(
    host="smtp.example",
    port=587,
    username=None,
    password=None,
    startTls=True,
    timeoutSeconds=5,
)


def sesClient() -> Any:
    return boto3.client(
        "sesv2",
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


async def testFakeMailerKeepsWhatItSends() -> None:
    mailer = FakeMailer()
    receipt = await mailer.send(MESSAGE)
    assert mailer.sent == [MESSAGE]
    assert receipt.providerMessageId == "fake-1"


async def testSesReturnsTheMessageId() -> None:
    client = sesClient()
    with Stubber(client) as stub:
        stub.add_response("send_email", {"MessageId": "ses-123"})
        receipt = await SesMailer(client).send(MESSAGE)
    assert receipt.providerMessageId == "ses-123"


@pytest.mark.parametrize(
    ("code", "permanent"),
    [("MessageRejected", True), ("TooManyRequestsException", False)],
)
async def testSesErrorsAreSortedIntoPermanentAndTemporary(code: str, permanent: bool) -> None:
    client = sesClient()
    with Stubber(client) as stub:
        stub.add_client_error("send_email", service_error_code=code)
        with pytest.raises(MailDeliveryError) as raised:
            await SesMailer(client).send(MESSAGE)
    assert raised.value.permanent is permanent


async def testSmtpSendsAndReturnsTheMessageId(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []

    async def fakeSend(message: Any, **options: Any) -> None:
        sent.append((message, options))

    monkeypatch.setattr(aiosmtplib, "send", fakeSend)
    receipt = await SmtpMailer(SMTP).send(MESSAGE)
    mime, options = sent[0]
    assert options["hostname"] == "smtp.example"
    assert options["start_tls"] is True
    assert receipt.providerMessageId == mime["Message-ID"]
    assert (receipt.providerMessageId or "").endswith("@rollsync.example>")


@pytest.mark.parametrize(
    ("error", "permanent"),
    [
        (aiosmtplib.SMTPResponseException(550, "No such user"), True),
        (aiosmtplib.SMTPResponseException(421, "Try again later"), False),
        (ConnectionRefusedError("refused"), False),
    ],
)
async def testSmtpErrorsAreSortedIntoPermanentAndTemporary(
    monkeypatch: pytest.MonkeyPatch, error: Exception, permanent: bool
) -> None:
    async def failingSend(message: Any, **options: Any) -> None:
        raise error

    monkeypatch.setattr(aiosmtplib, "send", failingSend)
    with pytest.raises(MailDeliveryError) as raised:
        await SmtpMailer(SMTP).send(MESSAGE)
    assert raised.value.permanent is permanent


def testMimeMessageHasTextAndHtml() -> None:
    mime = toMime(MESSAGE)
    assert mime["To"] == "user@example.com"
    assert [part.get_content_type() for part in mime.iter_parts()] == ["text/plain", "text/html"]


def testRendererEscapesHtmlButNotText(tmp_path: Path) -> None:
    (tmp_path / "note.html").write_text("<p>{{ value }}</p>")
    (tmp_path / "note.txt").write_text("{{ value }}")
    renderer = TemplateRenderer(tmp_path, {})
    assert renderer.render("note.html", {"value": "<b>"}) == "<p>&lt;b&gt;</p>"
    assert renderer.render("note.txt", {"value": "<b>"}) == "<b>"


def testRendererRefusesAMissingValue(tmp_path: Path) -> None:
    (tmp_path / "note.txt").write_text("Hello {{ name }}")
    with pytest.raises(UndefinedError):
        TemplateRenderer(tmp_path, {}).render("note.txt", {})


ATTACHED = EmailMessage(
    sender=MESSAGE.sender,
    to=MESSAGE.to,
    subject=MESSAGE.subject,
    text=MESSAGE.text,
    html=MESSAGE.html,
    attachments=(EmailAttachment("OF-1.pdf", "application/pdf", b"%PDF-1.7 body"),),
)


def testAttachmentsFollowTheTextAndHtml() -> None:
    mime = toMime(ATTACHED)
    parts = list(mime.iter_parts())
    assert parts[0].get_content_type() == "multipart/alternative"
    attachment = parts[1]
    assert (attachment.get_content_type(), attachment.get_filename()) == (
        "application/pdf",
        "OF-1.pdf",
    )
    assert attachment.get_content() == b"%PDF-1.7 body"


def testSesSendsAMessageWithAttachmentsRaw() -> None:
    assert "Simple" in requestOf(MESSAGE)["Content"]
    raw = requestOf(ATTACHED)["Content"]["Raw"]["Data"]
    assert b"OF-1.pdf" in raw
