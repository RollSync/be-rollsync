from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from app.schemas.schema_common import ApiModel, Email, Name, ShortText

Gstin = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[0-9A-Za-z]{15}$"),
    AfterValidator(str.upper),
]
Density = Annotated[Decimal, Field(gt=0, lt=10, max_digits=4, decimal_places=3)]
TolerancePct = Annotated[Decimal, Field(ge=0, lt=100, max_digits=4, decimal_places=2)]


# A PATCH body: fields not sent stay as they are; only `optional` fields may be
# sent as null (to clear them), and at least one field must be sent.
class PatchModel(ApiModel):
    @model_validator(mode="after")
    def checkSentFields(self) -> "PatchModel":
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change")
        required = set(self.model_fields_set) - self.clearableFields()
        cleared = sorted(name for name in required if getattr(self, name) is None)
        if cleared:
            raise ValueError(f"These can't be empty: {', '.join(cleared)}")
        return self

    @classmethod
    def clearableFields(cls) -> set[str]:
        return set()


class CustomerIn(ApiModel):
    name: Name
    gstin: Gstin | None = None
    contactPerson: ShortText | None = None
    phone: ShortText | None = None
    email: Email | None = None
    city: ShortText | None = None


class CustomerUpdateIn(PatchModel):
    name: Name | None = None
    gstin: Gstin | None = None
    contactPerson: ShortText | None = None
    phone: ShortText | None = None
    email: Email | None = None
    city: ShortText | None = None
    isActive: bool | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return {"gstin", "contactPerson", "phone", "email", "city"}


class CustomerOut(ApiModel):
    id: int
    name: str
    gstin: str | None
    contactPerson: str | None
    phone: str | None
    email: str | None
    city: str | None
    isActive: bool


class SupplierIn(ApiModel):
    name: Name
    gstin: Gstin | None = None


class SupplierUpdateIn(PatchModel):
    name: Name | None = None
    gstin: Gstin | None = None
    isActive: bool | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return {"gstin"}


class SupplierOut(ApiModel):
    id: int
    name: str
    gstin: str | None
    isActive: bool


class FilmIn(ApiModel):
    name: Name
    densityGCm3: Density | None = None
    packingTolerancePct: TolerancePct | None = None


# A film's name can't change: rolls refer to it.
class FilmUpdateIn(PatchModel):
    densityGCm3: Density | None = None
    packingTolerancePct: TolerancePct | None = None
    isActive: bool | None = None

    @classmethod
    def clearableFields(cls) -> set[str]:
        return {"densityGCm3", "packingTolerancePct"}


class FilmOut(ApiModel):
    name: str
    densityGCm3: Decimal | None
    packingTolerancePct: Decimal | None
    isActive: bool


class TreatmentIn(ApiModel):
    name: Name


class TreatmentUpdateIn(PatchModel):
    isActive: bool | None = None


class TreatmentOut(ApiModel):
    name: str
    isActive: bool


# Filters of a master list. Blank means "any".
@dataclass(frozen=True)
class MasterFilters:
    search: str | None = None
    isActive: bool | None = None
