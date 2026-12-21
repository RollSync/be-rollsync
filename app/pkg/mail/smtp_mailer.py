# Sends through any SMTP server (on-prem: Google Workspace, Zoho, Microsoft 365
# or SES's SMTP endpoint).

from dataclasses import dataclass
from email.message import EmailMessage as MimeMessage
from email.utils import make_msgid, parseaddr

import aiosmtplib

from app.pkg.mail.mailer import EmailMessage, MailDeliveryError, Mailer, MailReceipt

# SMTP reply codes from this one up mean "permanent failure" (RFC 5321).
PERMANENT_REPLY_CODE = 500
MESSAGE_ID_HEADER = "Message-ID"


@dataclass(frozen=True)
class SmtpOptions:
    host: str
    port: int
    username: str | None
    password: str | None
    startTls: bool
    timeoutSeconds: float


class SmtpMailer(Mailer):
    def __init__(self, options: SmtpOptions) -> None:
        self.options = options

    # Raises MailDeliveryError: permanent for a 5xx answer, otherwise temporary.
    async def send(self, message: EmailMessage) -> MailReceipt:
        mime = toMime(message)
        try:
            await aiosmtplib.send(
                mime,
                hostname=self.options.host,
                port=self.options.port,
                username=self.options.username,
                password=self.options.password,
                start_tls=self.options.startTls,
                timeout=self.options.timeoutSeconds,
            )
        except aiosmtplib.SMTPResponseException as err:
            raise MailDeliveryError(
                f"SMTP {err.code}: {err.message}", permanent=err.code >= PERMANENT_REPLY_CODE
            ) from err
        except (aiosmtplib.SMTPException, OSError) as err:
            raise MailDeliveryError(f"SMTP unavailable: {err}", permanent=False) from err
        return MailReceipt(providerMessageId=mime[MESSAGE_ID_HEADER])


# A multipart message: plain text first, HTML as the alternative.
def toMime(message: EmailMessage) -> MimeMessage:
    mime = MimeMessage()
    mime["From"] = message.sender
    mime["To"] = message.to
    mime["Subject"] = message.subject
    mime[MESSAGE_ID_HEADER] = makeMessageId(message.sender)
    mime.set_content(message.text)
    mime.add_alternative(message.html, subtype="html")
    return mime


def makeMessageId(sender: str) -> str:
    domain = parseaddr(sender)[1].rpartition("@")[2] or None
    return make_msgid(domain=domain)
