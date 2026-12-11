from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from pydantic.json_schema import SkipJsonSchema

from app.config import DocumentId


class AskRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={
        "example": {"question": "Does ridge or lasso set coefficients exactly to zero?"},
    })

    question: Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)]
    document_id: DocumentId | SkipJsonSchema[None] = None

    @field_validator("document_id", mode="before")
    @classmethod
    def require_id_if_present(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit document_id to ask the textbook.")
        return value
