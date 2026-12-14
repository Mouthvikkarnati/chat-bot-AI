"""Pydantic contracts shared by the AI adapters, services, and UI."""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ORDER_ID_PATTERN = r"^[A-Za-z0-9_-]{1,50}$"
NAME_PATTERN = r"^[A-Za-z][A-Za-z .'-]{0,99}$"
REQUEST_TYPES = ("return", "refund")
QUERY_KINDS = ("orders", "product", "account", "refunds", "returns")
DATED_KINDS = ("orders", "returns")


class UnsupportedQuery(ValueError):
    """The input is outside the supported query templates or could not be interpreted safely."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReturnRequest(_Model):
    """A validated structured return or refund request."""

    order_id: str = Field(pattern=ORDER_ID_PATTERN)
    customer: str = Field(pattern=NAME_PATTERN)
    reason: str = Field(min_length=1, max_length=200)
    request_type: Literal["return", "refund"]


class TextReturnRequest(_Model):
    """A validated natural-language return request before extraction."""

    text: str = Field(min_length=1, max_length=1000)
    customer: str = Field(pattern=NAME_PATTERN)
    request_type: Literal["return", "refund"]


class ExtractedReturn(_Model):
    """Fields the model is allowed to extract; everything else is decided by Python."""

    order_id: str = Field(pattern=ORDER_ID_PATTERN)
    reason: str = Field(min_length=1, max_length=200)


class RetrievalQuery(_Model):
    text: str = Field(min_length=1, max_length=500)


class QueryPlan(_Model):
    """Validated, structured interpretation of a support question."""

    kind: Literal["orders", "product", "account", "refunds", "returns"]
    name: str | None = Field(default=None, pattern=NAME_PATTERN)
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def check_fields_match_kind(self) -> "QueryPlan":
        if self.kind == "refunds":
            if self.name is not None or self.start is not None or self.end is not None:
                raise ValueError("refund queries accept no name or dates")
            return self
        if not self.name:
            raise ValueError(f"{self.kind} queries require a name")
        if self.kind in DATED_KINDS:
            if self.start is None and self.end is None:
                return self
            if self.start is None or self.end is None:
                raise ValueError(f"{self.kind} queries require both dates or neither date")
            if self.start > self.end:
                raise ValueError("start date must not be after end date")
        elif self.start is not None or self.end is not None:
            raise ValueError(f"{self.kind} queries do not accept dates")
        return self


@dataclass(frozen=True)
class CompiledQuery:
    """A fixed allowlisted SQL statement with bound parameters."""

    sql: str
    params: tuple[Any, ...]
