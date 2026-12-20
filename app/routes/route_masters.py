# Master lists: customers, suppliers, films and treatments. Anyone signed in
# reads them; parties need MANAGE_PARTIES to change, films and treatments
# MANAGE_FILMS. Rows are deactivated, never deleted.

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.auth import AuthContext
from app.core.pagination import Page, PageParams, pageParams
from app.core.permissions import Permission
from app.core.response.factory import sendSuccessResponse
from app.core.response.model import RestResponse
from app.dependencies.deps_auth import require
from app.dependencies.deps_masters import (
    getCustomerService,
    getFilmService,
    getSupplierService,
    getTreatmentService,
)
from app.schemas.schema_masters import (
    CustomerIn,
    CustomerOut,
    CustomerUpdateIn,
    FilmIn,
    FilmOut,
    FilmUpdateIn,
    MasterFilters,
    SupplierIn,
    SupplierOut,
    SupplierUpdateIn,
    TreatmentIn,
    TreatmentOut,
    TreatmentUpdateIn,
)
from app.services.service_masters import MasterChange, MasterServiceInf

router = APIRouter(tags=["masters"])

CustomerService = Annotated[MasterServiceInf[int, CustomerOut], Depends(getCustomerService)]
SupplierService = Annotated[MasterServiceInf[int, SupplierOut], Depends(getSupplierService)]
FilmService = Annotated[MasterServiceInf[str, FilmOut], Depends(getFilmService)]
TreatmentService = Annotated[MasterServiceInf[str, TreatmentOut], Depends(getTreatmentService)]
Params = Annotated[PageParams, Depends(pageParams)]
ViewStock = [Depends(require(Permission.VIEW_STOCK))]
ManageParties = Annotated[AuthContext, Depends(require(Permission.MANAGE_PARTIES))]
ManageFilms = Annotated[AuthContext, Depends(require(Permission.MANAGE_FILMS))]


@router.get("/customers", dependencies=ViewStock)
async def listCustomers(
    service: CustomerService,
    params: Params,
    search: str | None = None,
    isActive: bool | None = None,
) -> RestResponse[Page[CustomerOut]]:
    return sendSuccessResponse(await service.listRows(MasterFilters(search, isActive), params))


@router.get("/customers/{customerId}", dependencies=ViewStock)
async def getCustomer(customerId: int, service: CustomerService) -> RestResponse[CustomerOut]:
    return sendSuccessResponse(await service.getRow(customerId))


@router.post("/customers")
async def createCustomer(
    body: CustomerIn, context: ManageParties, service: CustomerService
) -> RestResponse[CustomerOut]:
    return sendSuccessResponse(await service.create(context.actor(), body))


@router.patch("/customers/{customerId}")
async def updateCustomer(
    customerId: int, body: CustomerUpdateIn, context: ManageParties, service: CustomerService
) -> RestResponse[CustomerOut]:
    change = MasterChange(key=customerId, body=body)
    return sendSuccessResponse(await service.update(context.actor(), change))


@router.get("/suppliers", dependencies=ViewStock)
async def listSuppliers(
    service: SupplierService,
    params: Params,
    search: str | None = None,
    isActive: bool | None = None,
) -> RestResponse[Page[SupplierOut]]:
    return sendSuccessResponse(await service.listRows(MasterFilters(search, isActive), params))


@router.get("/suppliers/{supplierId}", dependencies=ViewStock)
async def getSupplier(supplierId: int, service: SupplierService) -> RestResponse[SupplierOut]:
    return sendSuccessResponse(await service.getRow(supplierId))


@router.post("/suppliers")
async def createSupplier(
    body: SupplierIn, context: ManageParties, service: SupplierService
) -> RestResponse[SupplierOut]:
    return sendSuccessResponse(await service.create(context.actor(), body))


@router.patch("/suppliers/{supplierId}")
async def updateSupplier(
    supplierId: int, body: SupplierUpdateIn, context: ManageParties, service: SupplierService
) -> RestResponse[SupplierOut]:
    change = MasterChange(key=supplierId, body=body)
    return sendSuccessResponse(await service.update(context.actor(), change))


@router.get("/films", dependencies=ViewStock)
async def listFilms(
    service: FilmService, params: Params, search: str | None = None, isActive: bool | None = None
) -> RestResponse[Page[FilmOut]]:
    return sendSuccessResponse(await service.listRows(MasterFilters(search, isActive), params))


@router.get("/films/{name}", dependencies=ViewStock)
async def getFilm(name: str, service: FilmService) -> RestResponse[FilmOut]:
    return sendSuccessResponse(await service.getRow(name))


@router.post("/films")
async def createFilm(
    body: FilmIn, context: ManageFilms, service: FilmService
) -> RestResponse[FilmOut]:
    return sendSuccessResponse(await service.create(context.actor(), body))


# A film's name can't change (rolls refer to it); deactivate it and add another.
@router.patch("/films/{name}")
async def updateFilm(
    name: str, body: FilmUpdateIn, context: ManageFilms, service: FilmService
) -> RestResponse[FilmOut]:
    change = MasterChange(key=name, body=body)
    return sendSuccessResponse(await service.update(context.actor(), change))


@router.get("/treatments", dependencies=ViewStock)
async def listTreatments(
    service: TreatmentService,
    params: Params,
    search: str | None = None,
    isActive: bool | None = None,
) -> RestResponse[Page[TreatmentOut]]:
    return sendSuccessResponse(await service.listRows(MasterFilters(search, isActive), params))


@router.get("/treatments/{name}", dependencies=ViewStock)
async def getTreatment(name: str, service: TreatmentService) -> RestResponse[TreatmentOut]:
    return sendSuccessResponse(await service.getRow(name))


@router.post("/treatments")
async def createTreatment(
    body: TreatmentIn, context: ManageFilms, service: TreatmentService
) -> RestResponse[TreatmentOut]:
    return sendSuccessResponse(await service.create(context.actor(), body))


@router.patch("/treatments/{name}")
async def updateTreatment(
    name: str, body: TreatmentUpdateIn, context: ManageFilms, service: TreatmentService
) -> RestResponse[TreatmentOut]:
    change = MasterChange(key=name, body=body)
    return sendSuccessResponse(await service.update(context.actor(), change))
