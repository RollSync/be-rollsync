from pydantic import BaseModel


# The envelope of every JSON answer: success uses code "00000", errors use an
# UPPER_SNAKE code with details in data.
class RestResponse[T](BaseModel):
    code: str
    message: str
    data: T | None = None
