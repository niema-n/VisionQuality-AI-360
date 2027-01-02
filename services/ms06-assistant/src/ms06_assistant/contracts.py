"""Typed requests, source records and HTTP-neutral errors."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Product = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
MAX_BODY = 1_500_000


class Problem(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ConversationRequest(Strict):
    title: str = Field(min_length=1, max_length=100)


class Attachment(Strict):
    media_type: Literal["image/png", "image/jpeg", "text/plain", "text/markdown", "text/csv", "application/pdf"]
    content_base64: str = Field(min_length=4, max_length=1_398_104)


class TurnRequest(Strict):
    message: str = Field(min_length=1, max_length=1600)
    product: Product | None = None
    attachment: Attachment | None = None

    @model_validator(mode="after")
    def product_requires_an_image(self):
        if self.product and (not self.attachment or not self.attachment.media_type.startswith("image/")):
            raise ValueError("An explicit product applies to a supplied image")
        return self


class Source(BaseModel):
    tool: str
    service: str
    route: str
    retrieved_at: str
    sha256: str


class Fact(BaseModel):
    source: Source
    data: dict | list


class Table(BaseModel):
    title: str
    columns: list[str]
    rows: list[list[str]]
    note: str | None = None


class TurnResult(BaseModel):
    answer: str
    status: Literal["evidence", "observation", "abstention"]
    facts: list[Fact] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    observations: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class Conversation(BaseModel):
    id: UUID
    title: str
    created_at: str
    updated_at: str


class HistoryTurn(BaseModel):
    sequence: int
    message: str
    reply: TurnResult
    created_at: str


class ConversationDetail(Conversation):
    turns: list[HistoryTurn]
