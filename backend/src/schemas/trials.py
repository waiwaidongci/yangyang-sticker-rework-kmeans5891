from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.enums import RolloutState, WipeMethod


class TrialCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    run_id: UUID
    name: str | None = Field(default=None, min_length=3, max_length=120)
    draw_seed: int = Field(default=41291, ge=1, le=2_147_483_647)


class PossibleRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    low: float = Field(ge=0, le=100)
    high: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def ordered(self):
        if self.low > self.high:
            raise ValueError("Possible low must not exceed high.")
        return self


class ReadingInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: str = Field(pattern=r"^(exact|range|missed)$")
    coverage_pct: float | None = Field(default=None, ge=0, le=100)
    coverage_low_pct: float | None = Field(default=None, ge=0, le=100)
    coverage_high_pct: float | None = Field(default=None, ge=0, le=100)
    possible: PossibleRange | None = None
    executed_method: WipeMethod | None = None
    note: str = Field(default="", max_length=600)

    @model_validator(mode="after")
    def coherent(self):
        if self.mode == "exact" and self.coverage_pct is None:
            raise ValueError("Exact reading requires coverage_pct.")
        if self.mode == "range" and (
            self.coverage_low_pct is None or self.coverage_high_pct is None
        ):
            raise ValueError("Range reading requires coverage_low_pct and coverage_high_pct.")
        if self.mode == "range" and self.coverage_low_pct > self.coverage_high_pct:
            raise ValueError("coverage_low_pct must not exceed coverage_high_pct.")
        return self


class TrialItem(BaseModel):
    id: UUID
    run_id: UUID
    name: str
    draw_seed: int
    unpaired_zone_ids: list[str]
    analysis: dict[str, Any]
    created_at: datetime


class ReadingResult(BaseModel):
    pair_no: int
    side: WipeMethod
    assigned_method: WipeMethod
    executed_method: WipeMethod
    protocol_deviation: bool
    is_correction: bool
    inserted: bool
    reading: dict[str, Any]
    analysis: dict[str, Any]
    rollout_changes: list[dict[str, Any]] = Field(default_factory=list)


class RolloutIssueInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    residue_profile: str = Field(min_length=2, max_length=16, pattern=r"^R[0-9]+$")
    zone_ids: list[str] = Field(min_length=1, max_length=500)


class RolloutStartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=600)


class RolloutRecheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    residue_area_pct: float = Field(ge=0, le=100)
    note: str = Field(default="", max_length=600)


class RolloutOrderItem(BaseModel):
    id: UUID
    trial_id: UUID
    zone_id: str
    board: str
    position: int
    residue_profile: str
    state: RolloutState
    wipe_method: WipeMethod
    evidence: dict[str, Any]
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class RolloutRecheckItem(BaseModel):
    id: int
    order_id: UUID
    residue_area_pct: float
    note: str
    created_at: datetime
