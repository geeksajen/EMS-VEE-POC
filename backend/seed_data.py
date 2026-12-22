"""Mock data generator for the EMS VEE POC.

Generates 3 meters (1 main + 2 sub-meters) x 7 days x 15-min intervals for two
metrics, then deliberately injects the anomalies a real EMS sees:

  1. Meter exchange / register rollover  -> HVAC kWh register drops to ~0
  2. Comm outage (2h) + restore spike     -> Main meter, both metrics
  3. Flatline / frozen value (6h)         -> Lighting kW stuck at a non-zero value
  4. Out of range (> max_rated_kw)        -> HVAC kW above its 250 kW rating
  5. Short comm gap (30 min)              -> Lighting, both metrics (linear-interp case)

Usage (from backend/):
    python seed_data.py              # wipe DB, seed, run validation
    python seed_data.py --estimate   # ... and run automatic estimation too
"""
from __future__ import annotations

import argparse
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import INTERVAL, INTERVALS_PER_DAY, SEED_DAYS, SITE_UTC_OFFSET
from app.models import Meter, TelemetryRaw
from app.quality import MetricType

KWH = MetricType.KWH_IMPORT.value
KW = MetricType.KW_DEMAND.value

MAIN, HVAC, LIGHT = "MTR-MAIN-01", "MTR-HVAC-02", "MTR-LIGHT-03"

METERS = [
    dict(meter_id=MAIN, name="總錶 Main Incomer", max_rated_kw=500.0, is_main_meter=True,
         parent_meter_id=None, ct_ratio=800 / 5),
    dict(meter_id=HVAC, name="分錶 空調 HVAC Chiller", max_rated_kw=250.0, is_main_meter=False,
         parent_meter_id=MAIN, ct_ratio=400 / 5),
    dict(meter_id=LIGHT, name="分錶 照明插座 Lighting & Plug", max_rated_kw=120.0,
         is_main_meter=False, parent_meter_id=MAIN, ct_ratio=200 / 5),
]

START_REGISTER = {MAIN: 1_284_530.0, HVAC: 482_117.0, LIGHT: 96_402.0}


# ---------------------------------------------------------------------------
# Load shapes (local time)
# ---------------------------------------------------------------------------
def _occ(h: float, start: float, end: float, ramp: float = 0.6) -> float:
    """Smooth 0..1 occupancy window."""
    up = 1 / (1 + math.exp(-(h - start) / (ramp / 4)))
    down = 1 / (1 + math.exp((h - end) / (ramp / 4)))
    return up * down


def _bell(h: float, centre: float, width: float) -> float:
    return math.exp(-(((h - centre) / width) ** 2))


def hvac_kw(h: float, weekday: bool) -> float:
    if weekday:
        return 38 + 60 * _occ(h, 7.0, 19.0) + 110 * _bell(h, 14.5, 3.2)
    return 38 + 45 * _bell(h, 14.5, 3.5)


def lighting_kw(h: float, weekday: bool) -> float:
    if weekday:
        return 14 + 58 * _occ(h, 7.5, 19.5, ramp=0.8)
    return 14 + 12 * _occ(h, 9.0, 17.0)


def other_kw(h: float, weekday: bool) -> float:
    return 32 + (28 if weekday else 8) * _occ(h, 8.0, 18.0)


# ---------------------------------------------------------------------------
@dataclass
class Injection:
    meter_id: str
    metric_type: str
    kind: str
    start_local: str
    intervals: int
    note: str


@dataclass
class SeedResult:
    start_utc: datetime
    end_utc: datetime
    raw_rows: int = 0
    injections: list[Injection] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "start_utc": self.start_utc.isoformat(),
            "end_utc": self.end_utc.isoformat(),
            "raw_rows": self.raw_rows,
            "injections": [i.__dict__ for i in self.injections],
        }


def default_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    """7 full local days ending at today's local midnight."""
    now = now or datetime.now(timezone.utc)
    local_now = now + SITE_UTC_OFFSET
    local_midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_utc = local_midnight - SITE_UTC_OFFSET
    return end_utc - timedelta(days=SEED_DAYS), end_utc


def seed(db: Session, *, rng_seed: int = 42, now: datetime | None = None) -> SeedResult:
    rng = random.Random(rng_seed)
    start, end = default_window(now)
    n = SEED_DAYS * INTERVALS_PER_DAY
    times = [start + i * INTERVAL for i in range(n)]
    res = SeedResult(start_utc=start, end_utc=end)

    def local(i: int) -> datetime:
        return times[i] + SITE_UTC_OFFSET

    def idx(day: int, hh: int, mm: int) -> int:
        return day * INTERVALS_PER_DAY + hh * 4 + mm // 15

    for m in METERS:
        db.add(Meter(**m))
    db.flush()

    # ---- 1. clean "true" demand profile per meter -------------------------
    true_kw: dict[str, list[float]] = {MAIN: [], HVAC: [], LIGHT: []}
    for i in range(n):
        lt = local(i)
        h = lt.hour + lt.minute / 60
        wd = lt.weekday() < 5
        hv = hvac_kw(h, wd) * (1 + rng.gauss(0, 0.04))
        li = lighting_kw(h, wd) * (1 + rng.gauss(0, 0.03))
        ot = other_kw(h, wd) * (1 + rng.gauss(0, 0.05))
        true_kw[HVAC].append(hv)
        true_kw[LIGHT].append(li)
        true_kw[MAIN].append(hv + li + ot)

    # ---- 2. cumulative kWh registers (reading at t_i includes interval i) --
    # One extra baseline reading at t_-1 so the first interval has a delta.
    registers: dict[str, list[float]] = {}
    for mid, kw in true_kw.items():
        reg = [START_REGISTER[mid]]
        for v in kw:
            reg.append(reg[-1] + v * 0.25)
        registers[mid] = reg  # len n+1, reg[k+1] <-> times[k]

    # observed series (None == never arrived)
    obs_kw: dict[str, list[float | None]] = {k: [round(v, 3) for v in vals] for k, vals in true_kw.items()}
    obs_reg: dict[str, list[float | None]] = {k: [round(v, 3) for v in vals] for k, vals in registers.items()}

    def fmt(i: int) -> str:
        return local(i).strftime("%Y-%m-%d %H:%M (+08)")

    # ---- 3. inject anomalies ----------------------------------------------
    # (A) HVAC meter exchange on day 1 10:30 – new meter starts at 0 kWh.
    k = idx(1, 10, 30)
    offset = registers[HVAC][k]  # register at the start of interval k
    for j in range(k, n):
        obs_reg[HVAC][j + 1] = round(registers[HVAC][j + 1] - offset, 3)
    res.injections.append(Injection(HVAC, KWH, "NEGATIVE_DELTA", fmt(k), 1,
                                    f"換表：累積電度由 {offset:,.1f} 歸零重新起算"))

    # (B) Main meter comm outage day 3 13:00-14:45 (8 intervals), restore spike at 15:00.
    k0, k1 = idx(3, 13, 0), idx(3, 15, 0)
    for j in range(k0, k1):
        obs_kw[MAIN][j] = None
        obs_reg[MAIN][j + 1] = None
    obs_kw[MAIN][k1] = round(true_kw[MAIN][k1] * 4.0, 3)  # pulse burst on restore
    res.injections.append(Injection(MAIN, KW, "MISSING+SPIKE", fmt(k0), k1 - k0 + 1,
                                    "通訊中斷 2 小時，恢復當下 kW 脈衝暴衝 4 倍"))
    res.injections.append(Injection(MAIN, KWH, "MISSING+SPIKE", fmt(k0), k1 - k0 + 1,
                                    "通訊中斷 2 小時，恢復後首筆差分累積 9 個區間的電量"))

    # (C) Lighting kW flatline day 2 08:00-13:45 (24 intervals = 6h) at a non-zero value.
    k0 = idx(2, 8, 0)
    frozen = obs_kw[LIGHT][k0]
    for j in range(k0, k0 + 24):
        obs_kw[LIGHT][j] = frozen
    res.injections.append(Injection(LIGHT, KW, "FLATLINE", fmt(k0), 24,
                                    f"kW 連續 6 小時凍結於 {frozen}"))

    # (D) HVAC kW out of range day 4 14:00-14:45 (rated 250 kW).
    k0 = idx(4, 14, 0)
    for j, v in zip(range(k0, k0 + 4), (305.2, 338.7, 322.4, 296.1)):
        obs_kw[HVAC][j] = v
    res.injections.append(Injection(HVAC, KW, "OUT_OF_RANGE", fmt(k0), 4,
                                    "kW 超過額定 250 kW（可能為湧流或 CT 錯誤）"))

    # (E) Lighting short comm gap day 5 18:30-18:45 (2 intervals), both metrics.
    k0 = idx(5, 18, 30)
    for j in range(k0, k0 + 2):
        obs_kw[LIGHT][j] = None
        obs_reg[LIGHT][j + 1] = None
    res.injections.append(Injection(LIGHT, KW, "MISSING", fmt(k0), 2, "短暫斷線 30 分鐘（線性內插案例）"))
    res.injections.append(Injection(LIGHT, KWH, "MISSING+SPIKE", fmt(k0), 3,
                                    "短暫斷線 30 分鐘，恢復後首筆差分為累積值"))

    # ---- 4. write raw (append-only) ----------------------------------------
    rows: list[TelemetryRaw] = []

    def ingest(t: datetime) -> datetime:
        return t + INTERVAL + timedelta(seconds=rng.randint(20, 240))

    for mid in (MAIN, HVAC, LIGHT):
        for i, t in enumerate(times):
            if obs_kw[mid][i] is not None:
                rows.append(TelemetryRaw(time=t, meter_id=mid, metric_type=KW,
                                         raw_value=obs_kw[mid][i], ingested_at=ingest(t)))
        for k, v in enumerate(obs_reg[mid]):
            if v is None:
                continue
            t = start + (k - 1) * INTERVAL
            rows.append(TelemetryRaw(time=t, meter_id=mid, metric_type=KWH,
                                     raw_value=v, ingested_at=ingest(t)))
    db.add_all(rows)
    db.flush()
    res.raw_rows = len(rows)
    return res


def reset_database() -> None:
    from app.database import Base, engine
    from app.models import VEE_TABLES

    # only the VEE workspace – saved health checks survive a mock-data reset
    Base.metadata.drop_all(engine, tables=VEE_TABLES)
    Base.metadata.create_all(engine, tables=VEE_TABLES)


def main() -> None:
    from app.database import SessionLocal, engine
    from app.migrate import migrate
    from app.vee.estimation import run_auto_estimation
    from app.vee.validation import run_validation

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--estimate", action="store_true", help="also run automatic estimation")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    migrate(engine)
    reset_database()
    with SessionLocal() as db:
        res = seed(db, rng_seed=args.seed)
        db.commit()
        print(f"Seeded {res.raw_rows} raw rows, window {res.start_utc:%Y-%m-%d %H:%M}Z -> {res.end_utc:%Y-%m-%d %H:%M}Z")
        for inj in res.injections:
            print(f"  - [{inj.kind:<15}] {inj.meter_id:<13} {inj.metric_type:<10} {inj.start_local} x{inj.intervals}: {inj.note}")
        v = run_validation(db)
        db.commit()
        print(f"Validation: {v}")
        if args.estimate:
            e = run_auto_estimation(db)
            db.commit()
            print(f"Estimation: {e}")


if __name__ == "__main__":
    main()
