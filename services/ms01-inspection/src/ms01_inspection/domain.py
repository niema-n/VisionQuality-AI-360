"""Workflow contracts for inspection ingestion and human feedback."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Product = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
Source = Literal["operational", "qualification"]
Verdict = Literal["normal", "defect", "unresolved"]
Coordinate = Annotated[float, Field(ge=0, le=1)]
Label = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]


class WorkflowError(Exception):
    def __init__(self, code: str, status: int = 409):
        super().__init__(code)
        self.code, self.status = code, status


class Region(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Label
    box: tuple[Coordinate, Coordinate, Coordinate, Coordinate]

    @model_validator(mode="after")
    def ordered_box(self):
        left, top, right, bottom = self.box
        if left >= right or top >= bottom:
            raise ValueError("Invalid box geometry")
        return self


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(ge=0)
    verdict: Verdict
    defect_type: Label | None = None
    regions: list[Region] = Field(default_factory=list, max_length=50)
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def annotation_supports_verdict(self):
        if self.verdict != "defect" and (self.defect_type is not None or self.regions):
            raise ValueError("Defect annotations require a defect verdict")
        return self
