from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .quality import REASON_CODES, EditAction, MetricType


class MeterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    meter_id: str
    name: str
    site: str
    max_rated_kw: float | None
    is_main_meter: bool
    parent_meter_id: str | None
    ct_ratio: float


class TelemetryPoint(BaseModel):
    time: datetime
    raw_value: float | None
    raw_register: float | None
    value: float | None
    vee_status: str
    quality_code: int
    flags: list[str]
    version: int


class TelemetrySeries(BaseModel):
    meter: MeterOut
    metric_type: str
    unit: str
    points: list[TelemetryPoint]


class ExceptionEvent(BaseModel):
    event_id: str
    meter_id: str
    meter_name: str
    metric_type: str
    vee_status: str
    start_time: datetime
    end_time: datetime
    point_count: int
    anomalies: list[str]
    methods: list[str]


class KpiOut(BaseModel):
    total_points: int
    raw_received_pct: float
    completeness_pct: float
    estimated_pct: float
    edited_pct: float
    unresolved_points: int
    unresolved_events: int
    estimated_points: int
    edited_points: int
    by_status: dict[str, int]


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    audit_id: int
    meter_id: str
    metric_type: str
    target_time: datetime
    version: int
    action_type: str
    old_value: float | None
    new_value: float | None
    old_status: str
    new_status: str
    reason_code: str
    comment: str
    actor_id: str
    batch_id: str | None
    created_at: datetime


class EditRequest(BaseModel):
    meter_id: str
    metric_type: MetricType
    start_time: datetime
    end_time: datetime | None = Field(None, description="inclusive; omit for a single point")
    action: EditAction
    reason_code: str
    comment: str = Field(..., min_length=1)
    actor_id: str = Field("operator", min_length=1, max_length=64)
    # MANUAL_OVERRIDE parameters – exactly one of value / scale_factor
    value: float | None = None
    scale_factor: float | None = None
    scale_base: Literal["RAW", "CURRENT"] = "RAW"

    @field_validator("comment")
    @classmethod
    def _comment(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("comment is mandatory (at least 3 characters)")
        return v

    @field_validator("reason_code")
    @classmethod
    def _reason(cls, v: str) -> str:
        if v not in REASON_CODES:
            raise ValueError(f"reason_code must be one of {sorted(REASON_CODES)}")
        return v

    @model_validator(mode="after")
    def _check(self) -> "EditRequest":
        if self.end_time is None:
            self.end_time = self.start_time
        if self.end_time < self.start_time:
            raise ValueError("end_time must be >= start_time")
        if self.action == EditAction.MANUAL_OVERRIDE:
            if (self.value is None) == (self.scale_factor is None):
                raise ValueError("MANUAL_OVERRIDE needs exactly one of value or scale_factor")
        return self


class SkippedPoint(BaseModel):
    time: datetime
    reason: str


class EditResult(BaseModel):
    batch_id: str
    action: str
    selected: int
    updated: int
    skipped: list[SkippedPoint]


class EstimateRequest(BaseModel):
    meter_id: str | None = None
    metric_type: MetricType | None = None
