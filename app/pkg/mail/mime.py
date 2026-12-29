# A message as MIME: plain text first, HTML as the alternative, then any
# attachments. SMTP sends it as is; SES sends it raw when it has attachments.

from email.message import EmailMessage as MimeMessage
from email.utils import make_msgid, parseaddr

from app.pkg.mail.mailer import EmailMessage

MESSAGE_ID_HEADER = "Message-ID"
MEDIA_TYPE_SEPARATOR = "/"


def toMime(message: EmailMessage) -> MimeMessage:
    mime = MimeMessage()
    mime["From"] = message.sender
    mime["To"] = message.to
    mime["Subject"] = message.subject
    mime[MESSAGE_ID_HEADER] = makeMessageId(message.sender)
    mime.set_content(message.text)
    mime.add_alternative(message.html, subtype="html")
    for attachment in message.attachments:
        mainType, _, subType = attachment.mediaType.partition(MEDIA_TYPE_SEPARATOR)
        mime.add_attachment(
            attachment.content, maintype=mainType, subtype=subType, filename=attachment.fileName
        )
    return mime


def makeMessageId(sender: str) -> str:
    domain = parseaddr(sender)[1].rpartition("@")[2] or None
    return make_msgid(domain=domain)
