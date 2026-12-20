# Builds one master-list service per list.

from typing import Annotated

from fastapi import Depends

from app.constants.const_audit import (
    ENTITY_CUSTOMER,
    ENTITY_FILM,
    ENTITY_SUPPLIER,
    ENTITY_TREATMENT,
)
from app.dependencies.deps_common import DbSession, getAuditService
from app.models.model_masters import Customer, Film, Supplier, Treatment
from app.repositories.repo_masters import (
    CustomerRepository,
    FilmRepository,
    SupplierRepository,
    TreatmentRepository,
)
from app.schemas.schema_masters import CustomerOut, FilmOut, SupplierOut, TreatmentOut
from app.services.service_audit import AuditServiceInf
from app.services.service_masters import (
    MasterKind,
    MasterServiceInf,
    NamedService,
    NamedServiceDependencies,
    PartyService,
    PartyServiceDependencies,
)

AuditDep = Annotated[AuditServiceInf, Depends(getAuditService)]

CUSTOMERS = MasterKind(ENTITY_CUSTOMER, "Customer", Customer, CustomerOut)
SUPPLIERS = MasterKind(ENTITY_SUPPLIER, "Supplier", Supplier, SupplierOut)
FILMS = MasterKind(ENTITY_FILM, "Film", Film, FilmOut)
TREATMENTS = MasterKind(ENTITY_TREATMENT, "Treatment", Treatment, TreatmentOut)


def getCustomerService(session: DbSession, audit: AuditDep) -> MasterServiceInf[int, CustomerOut]:
    return PartyService(
        PartyServiceDependencies(
            session=session, rows=CustomerRepository(session), audit=audit, kind=CUSTOMERS
        )
    )


def getSupplierService(session: DbSession, audit: AuditDep) -> MasterServiceInf[int, SupplierOut]:
    return PartyService(
        PartyServiceDependencies(
            session=session, rows=SupplierRepository(session), audit=audit, kind=SUPPLIERS
        )
    )


def getFilmService(session: DbSession, audit: AuditDep) -> MasterServiceInf[str, FilmOut]:
    return NamedService(
        NamedServiceDependencies(
            session=session, rows=FilmRepository(session), audit=audit, kind=FILMS
        )
    )


def getTreatmentService(session: DbSession, audit: AuditDep) -> MasterServiceInf[str, TreatmentOut]:
    return NamedService(
        NamedServiceDependencies(
            session=session, rows=TreatmentRepository(session), audit=audit, kind=TREATMENTS
        )
    )
