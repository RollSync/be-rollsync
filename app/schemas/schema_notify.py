# My email alerts: which kinds of message a user gets, on which channel.

from typing import Annotated

from pydantic import Field

from app.schemas.schema_common import ApiModel

MAX_CHOICES_PER_CHANGE = 100


# One channel of one kind. locked = can't be turned off (urgent kinds by email).
class ChannelChoiceOut(ApiModel):
    channel: str
    enabled: bool
    locked: bool


class NotifyKindOut(ApiModel):
    kind: str
    description: str
    urgent: bool
    choices: list[ChannelChoiceOut]


class NotifyPrefsOut(ApiModel):
    # where emails go and who they come from
    to: str
    sender: str
    # the channels messages can be sent on today
    channels: list[str]
    # the daily summary is one of the kinds ("digest"); these say when it goes,
    # and whether an admin has turned it off for everyone
    digestTime: str
    digestEnabled: bool
    # "HH:MM-HH:MM": non-urgent messages wait while it's quiet hours
    quietHours: str
    kinds: list[NotifyKindOut]


class ChannelChoiceIn(ApiModel):
    kind: str
    channel: str
    enabled: bool


# The choices to change; kinds and channels left out keep their setting.
class NotifyPrefsUpdateIn(ApiModel):
    choices: Annotated[
        list[ChannelChoiceIn], Field(min_length=1, max_length=MAX_CHOICES_PER_CHANGE)
    ]


class TestEmailOut(ApiModel):
    to: str
