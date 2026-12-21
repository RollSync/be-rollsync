# Keeps messages in memory instead of sending them: for tests and local work.

from app.pkg.mail.mailer import EmailMessage, Mailer, MailReceipt

FAKE_MESSAGE_ID_FORMAT = "fake-{number}"


class FakeMailer(Mailer):
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> MailReceipt:
        self.sent.append(message)
        return MailReceipt(providerMessageId=FAKE_MESSAGE_ID_FORMAT.format(number=len(self.sent)))
