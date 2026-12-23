"""Estimate of a month's electricity bill from the golden record.

An estimate, not Taipower's bill: the calendar month stands in for the billing
period, and a month with both seasons is split by days.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import INTERVAL, INTERVALS_PER_DAY, SITE_UTC_OFFSET
from ..models import BillingContract, Meter, TelemetryEffective
from ..quality import MetricType
from .tariffs import (
    BAND_LABELS, BANDS, HV2, HV3, OFF, OFF_PEAK_DAYS, PEAK, PLAN_LABELS, SAT, SEMI, Tariff, band, is_summer, tariff_for,
)

KWH, KW = MetricType.KWH_IMPORT.value, MetricType.KW_DEMAND.value
EPS = 1e-9


@dataclass(frozen=True)
class Contract:
    plan: str = HV3
    regular_kw: float = 0.0
    semi_kw: float = 0.0        # HV2: 非夏月契約, HV3: 半尖峰契約
    sat_kw: float = 0.0
    offpeak_kw: float = 0.0
    power_factor: float | None = None  # %, unknown = no adjustment
    coefficient: float = 1.0    # 電價調整係數 of some industries

    def capacity(self, b: str, summer: bool) -> float:
        """Demand allowed in a band: a contract also covers all cheaper bands."""
        if b == PEAK:
            return self.regular_kw + (self.semi_kw if self.plan == HV2 and not summer else 0.0)
        kw = self.regular_kw + self.semi_kw
        return kw + (self.sat_kw if b in (SAT, OFF) else 0.0) + (self.offpeak_kw if b == OFF else 0.0)


@dataclass
class Usage:
    """Consumption in one season of the month."""
    summer: bool
    share: float = 1.0  # of the month's days
    kwh: Counter = field(default_factory=Counter)
    kw: dict[str, float] = field(default_factory=dict)  # highest 15-min demand per band


def price(c: Contract, usage: list[Usage], tariff: Tariff) -> dict:
    lines: list[dict] = []

    def add(kind: str, label: str, u: Usage, quantity: float, unit: str, rate: float) -> None:
        if quantity > EPS:
            lines.append({"kind": kind, "label": label, "season": "夏月" if u.summer else "非夏月",
                          "share": round(u.share, 4), "quantity": round(quantity, 3), "unit": unit,
                          "rate": round(rate, 4), "amount": round(quantity * rate * (u.share if unit == "kW" else 1), 1)})

    for u in usage:
        prices = tariff.summer if u.summer else tariff.winter
        second = c.semi_kw if not (c.plan == HV2 and u.summer) else 0.0
        add("BASIC", "經常契約", u, c.regular_kw, "kW", prices.basic[PEAK])
        add("BASIC", "非夏月契約" if c.plan == HV2 else "半尖峰契約", u, second, "kW", prices.basic[SEMI])
        # only the part above half of the other contracts is charged
        add("BASIC", "週六半尖峰與離峰契約", u, c.sat_kw + c.offpeak_kw - (c.regular_kw + c.semi_kw) * 0.5, "kW",
            prices.basic[OFF])
        for b in BANDS:
            if b in prices.energy[c.plan]:
                add("ENERGY", BAND_LABELS[b], u, u.kwh[b], "kWh", prices.energy[c.plan][b] * c.coefficient)
        # The same kW over the contract counts once, in the most expensive band where
        # it occurs: twice the basic charge up to 10 % of the contract, then three times.
        counted = 0.0
        for b in BANDS:
            allowed = c.capacity(b, u.summer)
            over = u.kw.get(b, 0.0) - allowed
            if allowed <= 0 or over <= counted:
                continue
            limit = max(counted, min(over, 0.1 * allowed))
            add("OVER", f"{BAND_LABELS[b]}超約 10% 以內 × 2", u, limit - counted, "kW", 2 * prices.basic[b])
            add("OVER", f"{BAND_LABELS[b]}超約逾 10% × 3", u, over - limit, "kW", 3 * prices.basic[b])
            counted = over

    sums = Counter()
    for line in lines:
        sums[line["kind"]] += line["amount"]
    factor = 0.0 if c.power_factor is None else -(min(c.power_factor, 95.0) - 80.0) / 1000
    adjustment = (sums["BASIC"] + sums["ENERGY"]) * factor  # over-contract charges get no discount
    return {
        "lines": lines,
        "basic": round(sums["BASIC"], 1), "energy": round(sums["ENERGY"], 1), "over": round(sums["OVER"], 1),
        "power_factor_amount": round(adjustment, 1) + 0.0,
        "total": round(sums.total() + adjustment),
    }


def bills(db: Session, first: date, end_day: date) -> list[dict]:
    """One estimate per main meter, for the days [first, end_day)."""
    contracts = {c.meter_id: c for c in db.scalars(select(BillingContract))}
    top = [m for m in db.scalars(select(Meter).order_by(Meter.meter_id))
           if m.parent_meter_id is None and (m.is_main_meter or m.meter_id in contracts)]
    out = []
    for m in top:
        found = _usage(db, m.meter_id, first, end_day)
        if found is not None:
            out.append(_bill(m, contracts.get(m.meter_id), *found, first))
    return out


def _usage(db: Session, meter_id: str, first: date, end_day: date) -> tuple[dict[str, list[Usage]], float] | None:
    """Usage per plan and the share of the month that has values; None without any energy."""
    E = TelemetryEffective
    start, end = (datetime(d.year, d.month, d.day) - SITE_UTC_OFFSET for d in (first, end_day))  # naive UTC
    rows = db.execute(
        select(E.time, E.metric_type, E.value)
        .where(E.meter_id == meter_id, E.time > start, E.time <= end, E.value.is_not(None))
        .execution_options(yield_per=5000))
    values: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    for t, metric, v in rows:
        values[metric].append(((t - INTERVAL + SITE_UTC_OFFSET), v))  # local time at which the interval starts
    if not values[KWH]:
        return None
    demand = values[KW] or [(t, 4 * v) for t, v in values[KWH]]
    n = (end_day - first).days
    summer_days = sum(is_summer(first + timedelta(days=i)) for i in range(n))
    out = {}
    for plan in PLAN_LABELS:
        seasons = {s: Usage(s, k / n) for s, k in ((True, summer_days), (False, n - summer_days)) if k}
        for t, v in values[KWH]:
            seasons[is_summer(t.date())].kwh[band(plan, t.date(), t.hour)] += v
        for t, v in demand:
            u, b = seasons[is_summer(t.date())], band(plan, t.date(), t.hour)
            u.kw[b] = max(v, u.kw.get(b, 0.0))
        out[plan] = list(seasons.values())
    return out, len(values[KWH]) / (n * INTERVALS_PER_DAY)


def _bill(meter: Meter, row: BillingContract | None, usage: dict[str, list[Usage]], covered: float, first: date) -> dict:
    tariff = tariff_for(first)
    peak = max(max(u.kw.values(), default=0.0) for u in usage[HV3])
    notes = []
    if row:
        c = Contract(row.plan, row.regular_kw, row.semi_kw, row.sat_kw, row.offpeak_kw, row.power_factor, row.coefficient)
    else:
        c = Contract(regular_kw=float(math.ceil(peak)))
        notes.append("還沒設定契約，先假設為高壓三段式、契約容量等於本月最高需量，所以沒有超約附加費")
    if covered < 1:
        notes.append(f"只有 {math.floor(1000 * covered) / 10:g}% 的時段有用電量，沒有數值的時段未計入；基本電費仍以整個月計算")
    if c.power_factor is None:
        notes.append("沒有設定功率因數，未計入功率因數調整")
    if first < tariff.valid_from:
        notes.append(f"這個月早於 {tariff.valid_from:%Y-%m-%d}，仍以目前的電價計算")
    if first.year not in OFF_PEAK_DAYS:
        notes.append(f"系統沒有 {first.year} 年的台電離峰日，除了週日以外都當成一般日")
    if len(usage[c.plan]) > 1:
        notes.append("這個月跨夏月與非夏月，基本電費與超約附加費依天數比例估算")
    result = price(c, usage[c.plan], tariff)
    kwh = sum(u.kwh.total() for u in usage[c.plan])
    other = HV2 if c.plan == HV3 else HV3
    return {
        "meter_id": meter.meter_id, "name": meter.name, "plan": c.plan, "plan_label": PLAN_LABELS[c.plan],
        "assumed": row is None, "regular_kw": c.regular_kw, "coefficient": c.coefficient, "power_factor_pct": c.power_factor,
        "tariff": tariff.name, "peak_kw": round(peak, 2), "kwh": round(kwh, 1), **result,
        "average": round(result["total"] / kwh, 2) if kwh else None,
        "other_plan": PLAN_LABELS[other],
        "other_total": price(replace(c, plan=other), usage[other], tariff)["total"],
        "notes": notes,
    }
