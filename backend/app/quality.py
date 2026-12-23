"""Enumerations and the quality_code bitmask.

quality_code is a 32-bit bitmask kept on every telemetry_effective row.
Low byte  = *why* the raw reading is suspect (validation findings).
High bits = *what* was done about it (provenance of the effective value).

Anomaly bits are intentionally kept after estimation/editing so the golden
record always tells you why a value is not the original reading.
"""
from __future__ import annotations

from enum import Enum, IntFlag


class Quality(IntFlag):
    NONE = 0
    # --- validation findings (0x00FF) ---
    MISSING = 0x0001          # no reading received for the interval
    NEGATIVE_DELTA = 0x0002   # cumulative register went backwards (rollover / meter exchange)
    SPIKE = 0x0004            # burst right after a communication outage
    FLATLINE = 0x0008         # value frozen (bit-identical) for too long
    OUT_OF_RANGE = 0x0010     # exceeds hardware rating (or negative demand)
    # --- provenance (0xFF00) ---
    EST_LINEAR = 0x0100
    EST_LIKE_DAY = 0x0200
    MANUAL_OVERRIDE = 0x0400
    MANUAL_ACCEPT = 0x0800
    MANUAL_SCALED = 0x1000
    EST_ALLOCATED = 0x2000    # share of the energy the register counted over an outage


ANOMALY_MASK = 0x00FF
PROVENANCE_MASK = 0xFF00

ANOMALY_FLAGS = [
    Quality.MISSING,
    Quality.NEGATIVE_DELTA,
    Quality.SPIKE,
    Quality.FLATLINE,
    Quality.OUT_OF_RANGE,
]
ALL_FLAGS = ANOMALY_FLAGS + [
    Quality.EST_LINEAR,
    Quality.EST_LIKE_DAY,
    Quality.EST_ALLOCATED,
    Quality.MANUAL_OVERRIDE,
    Quality.MANUAL_ACCEPT,
    Quality.MANUAL_SCALED,
]

FLAG_LABELS = {
    "MISSING": "缺值 / 通訊中斷",
    "NEGATIVE_DELTA": "負值差分 / 換表歸零",
    "SPIKE": "斷線恢復脈衝尖峰",
    "FLATLINE": "凍結值",
    "OUT_OF_RANGE": "超過額定值",
    "EST_LINEAR": "線性內插",
    "EST_LIKE_DAY": "同類日平均",
    "EST_ALLOCATED": "依電錶總量分攤",
    "MANUAL_OVERRIDE": "手動覆寫",
    "MANUAL_ACCEPT": "人工核准原始值",
    "MANUAL_SCALED": "係數調整",
}


def decode(code: int) -> list[str]:
    return [f.name for f in ALL_FLAGS if code & f]


def anomaly_names(code: int) -> list[str]:
    return [f.name for f in ANOMALY_FLAGS if code & f]


class MetricType(str, Enum):
    KWH_IMPORT = "kWh_import"
    KW_DEMAND = "kW_demand"


class VeeStatus(str, Enum):
    RAW_VALID = "RAW_VALID"
    ESTIMATED = "ESTIMATED"
    EDITED = "EDITED"
    FAILED_UNRESOLVED = "FAILED_UNRESOLVED"


class AuditAction(str, Enum):
    ESTIMATE_AUTO = "ESTIMATE_AUTO"
    MANUAL_EDIT = "MANUAL_EDIT"
    MANUAL_ACCEPT = "MANUAL_ACCEPT"
    BACKFILL = "BACKFILL"
    REVALIDATE = "REVALIDATE"  # thresholds of the meter changed


class ConflictStatus(str, Enum):
    OPEN = "OPEN"
    KEPT = "KEPT"              # a person kept the effective value
    ADOPTED = "ADOPTED"        # a person took the late reading
    EDITED = "EDITED"          # settled by an ordinary edit of the interval
    SUPERSEDED = "SUPERSEDED"  # a later import changed the reading again


class ClosingStatus(str, Enum):
    SUBMITTED = "SUBMITTED"  # waiting for a second person; data frozen
    LOCKED = "LOCKED"        # approved; data frozen
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"
    REOPENED = "REOPENED"    # was locked, then unlocked by an admin


class AlertKind(str, Enum):
    IMPORT_FAILED = "IMPORT_FAILED"  # a file in the watched folder could not be used
    ANOMALY = "ANOMALY"              # an automatic import brought new exceptions
    OUTAGE = "OUTAGE"                # a series stopped arriving; open until `ended_at`
    RECOVERED = "RECOVERED"          # an outage people were told about is over


class BalanceDecision(str, Enum):
    EXPLAINED = "EXPLAINED"        # these days are known and understood
    NEW_BASELINE = "NEW_BASELINE"  # the level from this day on is the usual one


ACTIVE_CLOSINGS = (ClosingStatus.SUBMITTED.value, ClosingStatus.LOCKED.value)


class EditAction(str, Enum):
    ACCEPT_RAW = "ACCEPT_RAW"
    ESTIMATE_LINEAR = "ESTIMATE_LINEAR"
    ESTIMATE_LIKE_DAY = "ESTIMATE_LIKE_DAY"
    ESTIMATE_ALLOCATE = "ESTIMATE_ALLOCATE"
    MANUAL_OVERRIDE = "MANUAL_OVERRIDE"


# Reason codes a human may pick. System-only codes are listed separately so the
# UI cannot submit them.
REASON_CODES = {
    "METER_EXCHANGE": "換表 / 電度歸零",
    "COMM_FAILURE": "通訊中斷",
    "DEVICE_MALFUNCTION": "設備故障 / 數值凍結",
    "CT_RATIO_ERROR": "比流器 (CT) 倍率錯誤",
    "VERIFIED_FIELD_CHECK": "現場確認為真實值",
    "INRUSH_EVENT": "啟動湧流（真實事件）",
    "BILLING_ADJUSTMENT": "計費調整",
    "OTHER": "其他",
}
SYSTEM_REASON_CODES = {
    "AUTO_LINEAR": "系統自動：線性內插",
    "AUTO_LIKE_DAY": "系統自動：同類日平均",
    "AUTO_ALLOCATED": "系統自動：依電錶總量分攤",
    "AUTO_BACKFILL": "系統自動：補傳資料重新驗證",
    "RULES_CHANGED": "電錶規則變更後重新驗證",
    "BACKFILL_ADOPTED": "比對後採用補傳資料",
}
