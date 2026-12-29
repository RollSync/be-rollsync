# Sends through any SMTP server (on-prem: Google Workspace, Zoho, Microsoft 365
# or SES's SMTP endpoint).

from dataclasses import dataclass

import aiosmtplib

from app.pkg.mail.mailer import EmailMessage, MailDeliveryError, Mailer, MailReceipt
from app.pkg.mail.mime import MESSAGE_ID_HEADER, toMime

# SMTP reply codes from this one up mean "permanent failure" (RFC 5321).
PERMANENT_REPLY_CODE = 500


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
