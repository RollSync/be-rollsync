# Sends through Amazon SES (API v2). boto3 is blocking, so each call runs on a
# worker thread.

import asyncio
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from app.pkg.mail.mailer import EmailMessage, MailDeliveryError, Mailer, MailReceipt
from app.pkg.mail.mime import toMime

# SES error codes that retrying can't fix.
PERMANENT_ERROR_CODES = frozenset(
    {
        "MessageRejected",
        "MailFromDomainNotVerifiedException",
        "BadRequestException",
        "NotFoundException",
    }
)
CHARSET = "UTF-8"


class SesMailer(Mailer):
    # client is a boto3 "sesv2" client.
    def __init__(self, client: Any) -> None:
        self.client = client

    # Raises MailDeliveryError: permanent for a rejected message, otherwise temporary.
    async def send(self, message: EmailMessage) -> MailReceipt:
        try:
            answer = await asyncio.to_thread(self.client.send_email, **requestOf(message))
        except ClientError as err:
            code = str(err.response.get("Error", {}).get("Code", "Unknown"))
            raise MailDeliveryError(
                f"SES {code}: {err}", permanent=code in PERMANENT_ERROR_CODES
            ) from err
        except BotoCoreError as err:
            raise MailDeliveryError(f"SES unavailable: {err}", permanent=False) from err
        return MailReceipt(providerMessageId=answer.get("MessageId"))


# A simple message, or the raw MIME when it carries attachments.
def requestOf(message: EmailMessage) -> dict[str, Any]:
    if message.attachments:
        return {
            "FromEmailAddress": message.sender,
            "Destination": {"ToAddresses": [message.to]},
            "Content": {"Raw": {"Data": toMime(message).as_bytes()}},
        }
    return {
        "FromEmailAddress": message.sender,
        "Destination": {"ToAddresses": [message.to]},
        "Content": {
            "Simple": {
                "Subject": {"Data": message.subject, "Charset": CHARSET},
                "Body": {
                    "Text": {"Data": message.text, "Charset": CHARSET},
                    "Html": {"Data": message.html, "Charset": CHARSET},
                },
            }
        },
    }
