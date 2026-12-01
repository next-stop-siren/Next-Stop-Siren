"""Public error bodies shared by API endpoints."""

from copy import deepcopy
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictStr, create_model
from pydantic.types import Strict
from pydantic_core import PydanticUndefined


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: StrictStr
    message: StrictStr
    fields: dict[str, str] = Field(default_factory=dict)
    trace_id: StrictStr


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail


def _legacy_chat_detail() -> type[BaseModel]:
    """Derive the old documented view from the shared fields, never a runtime validator.

    Old chat docs require fields but allow extras; auth/runtime errors forbid extras
    and default fields to {}. Keep both published contracts without duplicating the
    field definitions. Module identity preserves existing qualified OpenAPI refs.
    """
    definitions: dict[str, Any] = {}
    for name, field in ErrorDetail.model_fields.items():
        legacy = deepcopy(field)
        legacy.metadata = [item for item in legacy.metadata if not isinstance(item, Strict)]
        legacy.default = PydanticUndefined
        legacy.default_factory = None
        definitions[name] = (field.annotation, legacy)
    return create_model("ErrorDetail", __module__="app.api.schemas", **definitions)


ChatErrorDetail = _legacy_chat_detail()
ErrorBody = create_model(
    "ErrorBody",
    __module__="app.api.schemas",
    __doc__="The common error body that app.api.errors returns, described for OpenAPI.",
    error=(ChatErrorDetail, ...),
)
