import pytest
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError
from starlette.exceptions import HTTPException

from app.core.errors.domain import InternalError, ResourceNotFound, ValidationError
from app.core.errors.mapper import ErrorMapper


class Probe(BaseModel):
    rollNo: str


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
