"""Decisions and ports for experimental anomaly detection."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Protocol

from pydantic import Field

Product = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]


class Decision(StrEnum):
    EXPERIMENTAL_ANOMALY = "experimental_anomaly"
    EXPERIMENTAL_NO_ANOMALY = "experimental_no_anomaly"
    HUMAN_REVIEW_REQUIRED = "human_review_required"


class Qualification(StrEnum):
    EXPERIMENTAL = "experimental_candidate"
    PREDICTIVE_NO_GO = "predictive_no_go"


@dataclass(frozen=True)
class ModelSpec:
    product: Product
    version: str
    l07_run_id: str
    gold_version: str
    image_threshold: float
    pixel_threshold: float | None
    size: int
    parameters: dict
    algorithm: str = "patchcore"
    registry_name: str | None = None
    registry_version: int | None = None
    diagnostic_only: bool = False

    @property
    def qualification(self) -> Qualification:
        return Qualification.PREDICTIVE_NO_GO if self.diagnostic_only else Qualification.EXPERIMENTAL

    def decide(self, score: float) -> Decision:
        if self.diagnostic_only:
            return Decision.HUMAN_REVIEW_REQUIRED
        return Decision.EXPERIMENTAL_ANOMALY if score > self.image_threshold else Decision.EXPERIMENTAL_NO_ANOMALY


class DefectClassifier(Protocol):
    """Future independent classifier over the source image and optional region mask."""

    def classify(self, image, mask) -> str: ...


class VisionError(Exception):
    """Service failure with a safe public error code."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code, self.status = code, status
