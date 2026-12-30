from datetime import date
from decimal import Decimal

import pytest
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError
from starlette.exceptions import HTTPException

from app.core.errors.domain import InternalError, ResourceNotFound, ValidationError
from app.core.errors.mapper import ErrorMapper


class Probe(BaseModel):
    rollNo: str


class Typed(BaseModel):
    micron: Decimal
    asOn: date


def testUnknownExceptionsNeverLeakTheirText() -> None:
    mapped = ErrorMapper().toAppException(RuntimeError("secret detail"))
    assert isinstance(mapped, InternalError)
    assert "secret" not in mapped.message


def testPydanticErrorsListEachField() -> None:
    with pytest.raises(PydanticValidationError) as caught:
        Probe.model_validate({})
    mapped = ErrorMapper().toAppException(caught.value)
    assert isinstance(mapped, ValidationError)
    assert mapped.data == {"errors": [{"field": "rollNo", "reason": "Field required"}]}


def testHttpNotFoundMapsToResourceNotFound() -> None:
    assert isinstance(ErrorMapper().toAppException(HTTPException(404)), ResourceNotFound)


def testABadNumberOrDateIsWordedPlainly() -> None:
    with pytest.raises(PydanticValidationError) as caught:
        Typed.model_validate({"micron": "abc", "asOn": "2026-13-45"})
    mapped = ErrorMapper().toAppException(caught.value)
    assert mapped.data == {
        "errors": [
            {"field": "micron", "reason": "Enter a number"},
            {"field": "asOn", "reason": "Enter a valid date"},
        ]
    }
