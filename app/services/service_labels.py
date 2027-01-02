# Roll labels: the sizes in Settings and the PDF of the chosen rolls' labels,
# one label per page in the order asked, each with the roll number as a
# Code 128 barcode (left out for a number it can't draw) and a QR code. The
# layout scales with the label's height. Each roll then remembers the number
# on its label, so a renumbered roll shows that its label is out of date.

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.const_files import PDF_MEDIA_TYPE
from app.constants.const_labels import (
    LABEL_BARCODE_MODULES,
    LABEL_BASE_HEIGHT_MM,
    LABEL_DATE_FORMAT,
    LABEL_FILE_DAY_FORMAT,
    LABEL_FILE_NAME,
    LABEL_LAYOUT_MM,
    LABEL_LAYOUT_PT,
    LABEL_MAX_COPIES,
    LABEL_MAX_LABELS,
    LABEL_MAX_ROLLS,
    LABEL_ROLLS_NOT_FOUND,
    LABEL_SIZE_SEPARATOR,
    LABEL_SIZE_TEXT,
    LABEL_SIZE_UNKNOWN,
    LABEL_TEMPLATE,
    LABEL_TOO_MANY,
    LABEL_WEIGHT_TEXT,
)
from app.constants.const_settings import SETTING_LABEL_SIZES, SETTING_LABEL_TITLE
from app.constants.const_specs import SPEC_SEPARATOR
from app.core.database import transaction
from app.core.errors.domain import ValidationError
from app.core.response.factory import FileDownload
from app.pkg.barcode.code128 import Code128
from app.pkg.barcode.qr import qrSvgDataUri
from app.pkg.pdf.html_pdf import renderPdf
from app.pkg.templates.renderer import TemplateRenderer
from app.pkg.utils.text import pluralOf
from app.pkg.utils.time import nowUtc
from app.repositories.repo_roll_labels import RollLabelRepositoryInf
from app.repositories.repo_rolls import RollRepositoryInf, RollRow
from app.schemas.schema_labels import LabelPrintIn, LabelRulesOut, LabelSizeOut
from app.services.service_settings import SettingsServiceInf


@dataclass(frozen=True)
class LabelServiceDependencies:
    session: AsyncSession
    rolls: RollRepositoryInf
    labels: RollLabelRepositoryInf
    settings: SettingsServiceInf
    renderer: TemplateRenderer
    zone: ZoneInfo


class LabelServiceInf(ABC):
    @abstractmethod
    async def rules(self) -> LabelRulesOut: ...

    @abstractmethod
    async def pdf(self, body: LabelPrintIn) -> FileDownload: ...


class LabelService(LabelServiceInf):
    def __init__(self, deps: LabelServiceDependencies) -> None:
        self.session = deps.session
        self.rolls = deps.rolls
        self.labels = deps.labels
        self.settings = deps.settings
        self.renderer = deps.renderer
        self.zone = deps.zone

    async def rules(self) -> LabelRulesOut:
        async with transaction(self.session):
            sizes = sizesOf(await self.settings.getTextList(SETTING_LABEL_SIZES))
        return LabelRulesOut(
            sizes=sizes,
            defaultSize=sizes[0].key,
            maxRolls=LABEL_MAX_ROLLS,
            maxCopies=LABEL_MAX_COPIES,
            maxLabels=LABEL_MAX_LABELS,
        )

    # Raises ValidationError for more labels than one PDF holds (field
    # copies), a size not in Settings (field size) or rolls that don't exist
    # (field rollIds).
    async def pdf(self, body: LabelPrintIn) -> FileDownload:
        count = len(body.rollIds) * body.copies
        if count > LABEL_MAX_LABELS:
            reason = LABEL_TOO_MANY.format(maxLabels=LABEL_MAX_LABELS, count=count)
            raise ValidationError.ofField("copies", reason)
        async with transaction(self.session):
            sizes = sizesOf(await self.settings.getTextList(SETTING_LABEL_SIZES))
            title = await self.settings.getText(SETTING_LABEL_TITLE)
            rows = {row.roll.id: row for row in await self.rolls.rowsOf(body.rollIds)}
        size = chosenSize(sizes, body.size)
        missing = [rollId for rollId in body.rollIds if rollId not in rows]
        if missing:
            raise ValidationError.ofField("rollIds", pluralOf(len(missing), LABEL_ROLLS_NOT_FOUND))
        labels = [labelOf(rows[rollId]) for rollId in body.rollIds for _ in range(body.copies)]
        html = self.renderer.render(
            LABEL_TEMPLATE, {"title": title, "labels": labels, **layoutOf(size)}
        )
        content = await asyncio.to_thread(renderPdf, html)
        async with transaction(self.session):
            await self.labels.markPrinted(list(rows), nowUtc())
        day = nowUtc().astimezone(self.zone).strftime(LABEL_FILE_DAY_FORMAT)
        return FileDownload(
            content=content, fileName=LABEL_FILE_NAME.format(day=day), mediaType=PDF_MEDIA_TYPE
        )


# The sizes as Settings lists them ("100x50"); the rule keeps them well formed.
def sizesOf(keys: list[str]) -> list[LabelSizeOut]:
    sizes = []
    for key in keys:
        width, height = key.strip().split(LABEL_SIZE_SEPARATOR)
        sizes.append(LabelSizeOut(key=key.strip(), widthMm=int(width), heightMm=int(height)))
    return sizes


# The asked size, or the first. Raises ValidationError for one not in Settings.
def chosenSize(sizes: list[LabelSizeOut], key: str | None) -> LabelSizeOut:
    if key is None:
        return sizes[0]
    for size in sizes:
        if size.key == key:
            return size
    raise ValidationError.ofField("size", LABEL_SIZE_UNKNOWN)


# The page size and the layout's measures, scaled to the label's height.
def layoutOf(size: LabelSizeOut) -> dict[str, object]:
    scale = size.heightMm / LABEL_BASE_HEIGHT_MM
    return {
        "widthMm": size.widthMm,
        "heightMm": size.heightMm,
        **scaled(LABEL_LAYOUT_MM, scale, "Mm"),
        **scaled(LABEL_LAYOUT_PT, scale, "Pt"),
    }


def scaled(measures: Mapping[str, float], scale: float, unit: str) -> dict[str, float]:
    return {f"{name}{unit}": round(value * scale, 2) for name, value in measures.items()}


def labelOf(row: RollRow) -> dict[str, object]:
    roll = row.roll
    spec = SPEC_SEPARATOR.join(part for part in (roll.film, roll.treatment) if part)
    return {
        "rollNo": roll.rollNo,
        "inwardNo": row.inwardNo,
        "spec": spec,
        "size": LABEL_SIZE_TEXT.format(
            micron=plainNumber(roll.micron), width=plainNumber(roll.widthMm)
        ),
        "weight": LABEL_WEIGHT_TEXT[roll.millWeightBasis].format(kg=f"{roll.millWeightKg:,.2f}"),
        "millRollNo": roll.millRollNo,
        "receivedOn": row.receivedOn.strftime(LABEL_DATE_FORMAT),
        "qr": qrSvgDataUri(roll.rollNo),
        "barcode": Code128.svgDataUri(roll.rollNo, LABEL_BARCODE_MODULES)
        if Code128.canEncode(roll.rollNo)
        else None,
    }


# A number without trailing zeros, with thousands separators ("1,250", "412.6").
def plainNumber(value: Decimal) -> str:
    return f"{value.normalize():,f}"
