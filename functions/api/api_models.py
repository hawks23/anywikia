"""Small HTTP input models. Domain facts and RDF edits have their own schemas."""

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from functions.rdf.rdf_models import WriteRequest


class ErrorResponse(BaseModel):
    error: str


class ExtractionRequest(BaseModel):
    """Plain text, typed directly or returned by OCR."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=20000)

    @field_validator("text")
    @classmethod
    def require_text(cls, value):
        if not value.strip():
            raise ValueError("Enter some source text first.")
        return value


class ChangeRequest(WriteRequest):
    """One confirmed save. Reuse the request ID and body if the response is lost."""

    request_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    confirmed: StrictBool = False


class ExportRequest(BaseModel):
    """Explicit permission to export the live RDF and rebuild its index."""

    model_config = ConfigDict(extra="forbid")
    confirmed: StrictBool = False
