# The Overview screen (design 02): stock cards, holds ending soon, recent
# dispatches and available stock by film, read live on each visit; and the
# summary download (available and on-hold stock per spec).

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta, tzinfo
from decimal import Decimal

from app.constants.const_overview import (
    OVERVIEW_HOLDS_AHEAD_HOURS,
    OVERVIEW_LIST_LIMIT,
    OVERVIEW_RECENT_DAYS,
)
from app.constants.const_reports import SUMMARY_COLUMNS, SUMMARY_FILE_NAME, SUMMARY_SHEET_TITLE
from app.constants.const_rolls import RollStatus
from app.core.response.factory import FileStream
from app.pkg.excel.xlsx_writer import CellValue
from app.pkg.utils.time import nowUtc, todayIn
from app.repositories.repo_overview import OverviewRepositoryInf, RollFigure, SpecStock, Window
from app.schemas.schema_overview import (
    DispatchedFigureOut,
    EndingHoldOut,
    FilmStockOut,
    HeldFigureOut,
    OverviewCardsOut,
    OverviewOut,
    RecentDispatchOut,
    StockFigureOut,
)
from app.services.service_workbooks import WorkbookMaker, WorkbookRequest, layoutOf, oneBatch

NO_STOCK = RollFigure(rolls=0, kg=Decimal(0))


@dataclass(frozen=True)
class OverviewServiceDependencies:
    figures: OverviewRepositoryInf
    workbooks: WorkbookMaker
    zone: tzinfo


class OverviewServiceInf(ABC):
    @abstractmethod
    async def overview(self) -> OverviewOut: ...

    @abstractmethod
    async def summaryWorkbook(self) -> FileStream: ...


class OverviewService(OverviewServiceInf):
    def __init__(self, deps: OverviewServiceDependencies) -> None:
        self.figures = deps.figures
        self.workbooks = deps.workbooks
        self.zone = deps.zone

    async def overview(self) -> OverviewOut:
        today = todayIn(self.zone)
        now = nowUtc()
        films = await self.figures.availableByFilm()
        holds = await self.figures.holdsEnding(
            Window(start=now, end=now + timedelta(hours=OVERVIEW_HOLDS_AHEAD_HOURS)),
            OVERVIEW_LIST_LIMIT,
        )
        dispatches = await self.figures.dispatchesSince(
            today - timedelta(days=OVERVIEW_RECENT_DAYS), OVERVIEW_LIST_LIMIT
        )
        return OverviewOut(
            today=today,
            cards=await self.cards(),
            holdsEndingSoon=[EndingHoldOut(**vars(hold)) for hold in holds],
            recentDispatches=[RecentDispatchOut(**vars(dispatch)) for dispatch in dispatches],
            availableByFilm=[FilmStockOut(**vars(film)) for film in films],
            availableTotal=StockFigureOut(
                rolls=sum(film.rolls for film in films),
                kg=sum((film.kg for film in films), Decimal(0)),
            ),
        )

    async def cards(self) -> OverviewCardsOut:
        byStatus = await self.figures.stockByStatus()
        available = byStatus.get(RollStatus.AVAILABLE, NO_STOCK)
        held = byStatus.get(RollStatus.ON_HOLD, NO_STOCK)
        monthStart = todayIn(self.zone).replace(day=1)
        dispatched = await self.figures.dispatchedSince(monthStart)
        return OverviewCardsOut(
            inStock=StockFigureOut(rolls=available.rolls + held.rolls, kg=available.kg + held.kg),
            available=StockFigureOut(rolls=available.rolls, kg=available.kg),
            onHold=HeldFigureOut(
                rolls=held.rolls, kg=held.kg, holds=await self.figures.activeHolds()
            ),
            dispatchedThisMonth=DispatchedFigureOut(
                rolls=dispatched.rolls, kg=dispatched.kg, since=monthStart
            ),
        )

    async def summaryWorkbook(self) -> FileStream:
        rows = [summaryRow(spec) for spec in await self.figures.stockBySpec()]
        layout = layoutOf(
            SUMMARY_SHEET_TITLE, [(column.header, column.width) for column in SUMMARY_COLUMNS]
        )
        return await self.workbooks.stream(
            WorkbookRequest(
                layout=layout,
                batches=oneBatch(rows),
                fileName=SUMMARY_FILE_NAME.format(day=todayIn(self.zone).isoformat()),
            )
        )


# The row's values in SUMMARY_COLUMNS order.
def summaryRow(spec: SpecStock) -> list[CellValue]:
    return [getattr(spec, column.key) for column in SUMMARY_COLUMNS]
