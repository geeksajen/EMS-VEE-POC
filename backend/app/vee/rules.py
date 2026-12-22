"""Validation and estimation thresholds: site defaults plus overrides per meter."""
from __future__ import annotations

import math
from dataclasses import dataclass, fields, replace

from sqlalchemy.orm import Session

from ..config import FLATLINE_MIN_INTERVALS, KWH_RANGE_TOLERANCE, MAX_LINEAR_INTERVALS, SPIKE_RATIO
from ..models import Meter, MeterRules


@dataclass(frozen=True)
class Rules:
    rated_kw: float = math.inf  # unknown rating: range checks are skipped
    flatline_min_intervals: int = FLATLINE_MIN_INTERVALS  # 0 = no frozen-value check
    spike_ratio: float = SPIKE_RATIO
    kwh_range_tolerance: float = KWH_RANGE_TOLERANCE
    max_linear_intervals: int = MAX_LINEAR_INTERVALS

    @property
    def kwh_limit(self) -> float:
        """Most energy one interval can plausibly hold."""
        return self.rated_kw * 0.25 * self.kwh_range_tolerance

    def override(self, values: dict) -> Rules:
        return replace(self, **{k: v for k, v in values.items() if v is not None})


OVERRIDABLE = [f.name for f in fields(Rules) if f.name != "rated_kw"]


def overrides(row: MeterRules | None) -> dict:
    return {k: getattr(row, k) if row else None for k in OVERRIDABLE}


def load_rules(db: Session, meter_id: str) -> Rules:
    rated = db.get(Meter, meter_id).max_rated_kw or math.inf
    return Rules(rated_kw=rated).override(overrides(db.get(MeterRules, meter_id)))
