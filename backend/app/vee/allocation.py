"""Spreading the energy of an outage over its intervals.

A kWh register keeps counting while communication is down. The first reading
afterwards minus the last one before is therefore the true energy of the whole
outage; only its distribution over time is unknown. The estimate gives the
shape, the register gives the total, so the estimated intervals add up to what
the meter really counted.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from ..config import KWH_RANGE_TOLERANCE, MAX_LINEAR_INTERVALS
from ..models import TelemetryEffective
from .estimation import like_day_value, linear_values

DECIMALS = 4  # as stored by ledger.apply_change


@dataclass(frozen=True)
class Outage:
    times: tuple[datetime, ...]  # the missing intervals and the first one after them
    total: float                 # kWh the register counted over all of them


@dataclass
class Allocation:
    values: dict[datetime, float]
    note: str


class CannotAllocate(Exception):
    """The message says why, for the user."""


def find_outages(series: Iterable[tuple[datetime, float | None]]) -> list[Outage]:
    """`series` is interval energy in time order, None = no reading."""
    out, gap = [], []
    for t, v in series:
        if v is None:
            gap.append(t)
            continue
        if gap:
            out.append(Outage((*gap, t), v))
        gap = []
    return out


def interval_limit(rated_kw: float) -> float:
    return rated_kw * 0.25 * KWH_RANGE_TOLERANCE


def allocate(
    outage: Outage, free: set[datetime], rows: list[TelemetryEffective], index: dict[datetime, int], rated_kw: float
) -> Allocation:
    """Values for the `free` intervals of the outage; the others keep theirs and count towards the total."""
    limit = interval_limit(rated_kw)
    if any(t not in index for t in outage.times):
        raise CannotAllocate("斷線期間有部分區間還沒有驗證")
    if outage.total < 0:
        raise CannotAllocate("斷線期間電度倒退（可能換表），讀數差不能當作總量")
    if outage.total > limit * len(outage.times):
        raise CannotAllocate("斷線前後的讀數差超過電錶額定，不能當作總量")
    todo = [t for t in outage.times if t in free]
    kept = [rows[index[t]].value for t in outage.times if t not in free]
    if any(v is None for v in kept):
        raise CannotAllocate("這段斷線還有其他未處理的區間，請選取整段斷線")
    rest = round(outage.total - sum(kept), DECIMALS)
    if rest < 0 or rest > limit * len(todo):
        raise CannotAllocate("斷線期間已有的數值和電錶總量對不上，無法分攤剩下的電量")

    shape, name = _shape(todo, rows, index)
    weight = sum(shape.values())
    values = {t: v * rest / weight for t, v in shape.items()} if weight > 0 else {}
    if not values or max(values.values()) > limit:
        values, name = {t: rest / len(todo) for t in todo}, "平均分攤"
    values = {t: round(v, DECIMALS) for t, v in values.items()}
    largest = max(values, key=values.get)
    values[largest] = round(values[largest] + rest - sum(values.values()), DECIMALS)

    note = f"電錶在這段斷線共計 {outage.total:g} kWh"
    if kept:
        note += f"，扣除既有數值後為 {rest:g} kWh"
    note += f"，依{name}分到 {len(todo)} 個區間"
    if name != "平均分攤":
        note += f"（推估總和 {weight:.4g} kWh，×{rest / weight:.3f}）"
    return Allocation(values, note)


def _shape(todo: list[datetime], rows: list[TelemetryEffective], index: dict[datetime, int]) -> tuple[dict, str]:
    """The same methods as without a known total: linear for short outages, like-day for longer ones."""
    linear = linear_values(rows, index[todo[0]], index[todo[-1]])
    by_line = {t: max(linear[0][index[t]], 0.0) for t in todo} if linear else {}
    if by_line and len(todo) <= MAX_LINEAR_INTERVALS:
        return by_line, "線性內插的形狀"
    by_time = {r.time: r for r in rows}
    like = {t: like_day_value(by_time, t) for t in todo}
    if all(like.values()):
        return {t: max(v.value, 0.0) for t, v in like.items()}, "同類日的形狀"
    return by_line, "線性內插的形狀"
