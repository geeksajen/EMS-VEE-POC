"""Main meter against the sum of its sub-meters, day by day, on the golden record.

The share of the main meter that no sub-meter measures (losses, unmetered loads)
is fairly constant for a site. A day is flagged when that share leaves its usual
level, or when the sub-meters add up to more than the main meter. That finds
errors no single meter shows: a wrong CT ratio, a disconnected sub-meter, ...

Only intervals in which every meter involved has a value are compared, so an
outage of one meter cannot look like an imbalance. Days own their intervals as
in the monthly report: 00:00 closes the day before.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from itertools import groupby
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import BALANCE_BAND_PP, BALANCE_DAY_COVERAGE, INTERVAL, INTERVALS_PER_DAY, SITE_UTC_OFFSET
from ..models import BalanceNote, Meter, TelemetryEffective, User
from ..quality import BalanceDecision, MetricType, VeeStatus
from .day_types import DayTypes, load_day_types

NEGATIVE_LIMIT_PP = 2.0      # sub-meters may exceed the main meter by this much (meter accuracy)
REFERENCE_DAYS = 28          # comparable days that make up the usual level
MIN_REFERENCE_DAYS = 3
MATCH = math.log(1.25)       # how closely a suspect has to explain the imbalance
NOT_MEASURED_SHARE = 0.15    # from this share on, estimates are mentioned as a possible cause


@dataclass
class _Day:
    day: date
    off: bool
    matched: int = 0
    usable: Counter = field(default_factory=Counter)        # meter -> intervals with a value
    not_measured: Counter = field(default_factory=Counter)  # meter -> estimated or edited intervals
    kwh: Counter = field(default_factory=Counter)           # meter -> kWh in the matched intervals
    changed_at: datetime | None = None                      # latest change of any value
    pct: float | None = None
    base: float | None = None
    status: str = "INSUFFICIENT"
    high: bool = False          # unmetered share too high (otherwise too low)
    note: BalanceNote | None = None


def balance(db: Session) -> list[dict]:
    """One entry per meter that has sub-meters."""
    meters = {m.meter_id: m for m in db.scalars(select(Meter).order_by(Meter.is_main_meter.desc(), Meter.meter_id))}
    children: dict[str, list[str]] = defaultdict(list)
    for m in meters.values():
        if m.parent_meter_id and m.parent_meter_id != m.meter_id:
            children[m.parent_meter_id].append(m.meter_id)
    notes: dict[str, list[BalanceNote]] = defaultdict(list)
    for n in db.scalars(select(BalanceNote).order_by(BalanceNote.note_id)):
        notes[n.parent_meter_id].append(n)
    names = dict(db.execute(select(User.username, User.display_name)).all())
    types = load_day_types(db)
    return [_group(db, mid, children[mid], meters, notes[mid], names, types) for mid in meters if mid in children]


def open_days(db: Session, first: date, end: date) -> int:
    """Unexplained days in [first, end), over all main meters."""
    return sum(d["status"] == "OPEN" and first <= d["date"] < end for g in balance(db) for d in g["days"])


def _group(
    db: Session, parent: str, kids: list[str], meters: dict[str, Meter],
    notes: list[BalanceNote], names: dict[str, str], types: DayTypes,
) -> dict:
    days = _load(db, parent, kids, types)
    active = [n for n in notes if n.revoked_at is None]
    segments = _segments(days, [n.start_day for n in active if n.decision == BalanceDecision.NEW_BASELINE])
    for i, seg in enumerate(segments):
        _judge(seg, parent, accepted=i > 0 or any(
            n.decision == BalanceDecision.NEW_BASELINE and seg and n.start_day <= seg[0].day for n in active))
    for d in days:
        if d.status == "OPEN":
            d.note = next((n for n in reversed(active) if n.decision == BalanceDecision.EXPLAINED
                           and n.start_day <= d.day <= n.end_day and n.created_at >= d.changed_at), None)
            d.status = "EXPLAINED" if d.note else "OPEN"
    involved = [parent, *kids]
    recent = [d.base for d in days if d.base is not None and not d.off] or [d.base for d in days if d.base is not None]
    return {
        "parent_meter_id": parent,
        "parent_name": meters[parent].name,
        "children": [{"meter_id": k, "name": meters[k].name} for k in kids],
        "band_pp": BALANCE_BAND_PP,
        "baseline_pct": round(recent[-1], 2) if recent else None,  # latest, on working days
        "no_data": [m for m in involved if days and not any(d.usable[m] for d in days)],
        "days": [{
            "date": d.day, "day_off": d.off, "status": d.status,
            "main_kwh": round(d.kwh[parent], 1), "sub_kwh": round(sum(d.kwh[k] for k in kids), 1),
            "unmetered_pct": None if d.pct is None else round(d.pct, 2) + 0.0,
            "baseline_pct": None if d.base is None else round(d.base, 2) + 0.0,
            "insufficient": _missing(d, involved) if d.status == "INSUFFICIENT" else [],
        } for d in days],
        "events": [e for seg in segments for e in _events(seg, parent, kids, meters)],
        "notes": [{
            "note_id": n.note_id, "start_day": n.start_day, "end_day": n.end_day, "decision": n.decision,
            "comment": n.comment, "actor_name": names.get(n.actor_id, n.actor_id), "created_at": n.created_at,
            "revoked_by": n.revoked_by and names.get(n.revoked_by, n.revoked_by), "revoked_at": n.revoked_at,
        } for n in reversed(notes)],
    }


def _load(db: Session, parent: str, kids: list[str], types: DayTypes) -> list[_Day]:
    E = TelemetryEffective
    rows = db.execute(
        select(E.time, E.meter_id, E.value, E.vee_status, E.updated_at)
        .where(E.metric_type == MetricType.KWH_IMPORT.value, E.meter_id.in_([parent, *kids]))
        .order_by(E.time).execution_options(yield_per=5000))
    found: dict[date, _Day] = {}

    def at(day: date) -> _Day:
        if day not in found:
            midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - SITE_UTC_OFFSET
            found[day] = _Day(day, types.is_day_off(midnight))
        return found[day]

    for t, same_time in groupby(rows, key=lambda r: r[0]):
        d = at((t - INTERVAL + SITE_UTC_OFFSET).date())
        values = {}
        for _, mid, value, status, changed in same_time:
            d.changed_at = max(changed, d.changed_at or changed)
            if value is not None:
                values[mid] = value
                d.usable[mid] += 1
                d.not_measured[mid] += status != VeeStatus.RAW_VALID.value
        if len(values) == len(kids) + 1:
            d.matched += 1
            for mid, value in values.items():
                d.kwh[mid] += value
    if not found:
        return []
    first, last = min(found), max(found)
    return [at(first + timedelta(days=i)) for i in range((last - first).days + 1)]


def _missing(d: _Day, involved: list[str]) -> list[str]:
    need = BALANCE_DAY_COVERAGE * INTERVALS_PER_DAY
    # no meter is short on its own when many small gaps add up: name the largest
    return [m for m in involved if d.usable[m] < need] or sorted(involved, key=lambda m: d.usable[m])[:3]


def _segments(days: list[_Day], starts: list[date]) -> list[list[_Day]]:
    """A confirmed new level starts a segment with a baseline of its own."""
    cuts = sorted(set(starts))
    out: list[list[_Day]] = [[] for _ in range(len(cuts) + 1)]
    for d in days:
        out[sum(c <= d.day for c in cuts)].append(d)
    return out if out[0] else out[1:]


def _judge(days: list[_Day], parent: str, accepted: bool) -> None:
    """Set status and baseline. `accepted`: a person confirmed this level, so it may be negative."""
    usable = [d for d in days if d.matched >= BALANCE_DAY_COVERAGE * INTERVALS_PER_DAY]
    comparable = []
    for d in usable:
        main, subs = d.kwh[parent], sum(d.kwh.values()) - d.kwh[parent]
        if main > 0:
            d.pct = 100 * (main - subs) / main
            comparable.append(d)
        else:
            d.status = "OPEN" if subs > 0 else "OK"  # the main meter stands still
    # The start of the data has no past to compare with: take the usual level of the
    # first weeks. The median tolerates an error in up to half of those days.
    opening = comparable[:REFERENCE_DAYS]
    # Weekends have less load, so constant losses make up a larger share: each kind of
    # day has its own level. The more frequent kind goes first, it is the safer one.
    for off in sorted((False, True), key=lambda off: -sum(o.off == off for o in opening)):
        start = [o for o in opening if o.off == off]
        sound = [o for o in start if not _beside_flagged(o, comparable)]
        start = next((s for s in (sound, start) if len(s) >= MIN_REFERENCE_DAYS), opening)
        good: list[_Day] = []
        for d in comparable:
            if d.off != off:
                continue
            ref = good[-REFERENCE_DAYS:] if len(good) >= max(MIN_REFERENCE_DAYS, min(len(start), 5)) else start
            if len(ref) >= MIN_REFERENCE_DAYS:
                d.base = median(r.pct for r in ref)
            off_level = d.base is not None and abs(d.pct - d.base) > BALANCE_BAND_PP
            negative = d.pct < -NEGATIVE_LIMIT_PP and not accepted
            d.status = "OPEN" if off_level or negative else "OK"
            d.high = off_level and d.pct > d.base
            if d.status == "OK":
                good.append(d)


def _beside_flagged(day: _Day, comparable: list[_Day]) -> bool:
    """Is the nearest judged day before or after flagged? Then the error may well cover this day too."""
    judged = [d for d in comparable if d.status in ("OPEN", "OK")]
    before = [d for d in judged if d.day < day.day][-1:]
    after = [d for d in judged if d.day > day.day][:1]
    return any(d.status == "OPEN" for d in before + after)


def _events(days: list[_Day], parent: str, kids: list[str], meters: dict[str, Meter]) -> list[dict]:
    """Flagged days in a row; days that cannot be compared do not interrupt an event."""
    runs: list[list[_Day]] = []
    current: list[_Day] = []
    for d in days:
        if d.status == "INSUFFICIENT":
            continue
        if d.status == "OK":
            current = []
        elif current and (d.status, d.high, d.note) == (current[-1].status, current[-1].high, current[-1].note):
            current.append(d)
        else:
            current = [d]
            runs.append(current)
    return [_describe(run, days, parent, kids, meters) for run in runs]


def _describe(run: list[_Day], days: list[_Day], parent: str, kids: list[str], meters: dict[str, Meter]) -> dict:
    main = sum(d.kwh[parent] for d in run)
    subs = sum(d.kwh[k] for d in run for k in kids)
    # what the sub-meters would have added up to at the usual level
    expected = sum(d.kwh[parent] * (1 - (d.base or 0) / 100) for d in run)
    n = sum(d.matched for d in run)
    return {
        "event_id": f"{parent}|{run[0].day}",
        "status": run[0].status,
        "start_day": run[0].day, "end_day": run[-1].day, "days": len(run),
        "direction": "HIGH" if run[0].high else "LOW",
        "unmetered_pct": round(100 * (main - subs) / main, 2) if main > 0 else None,
        "baseline_pct": round(median(b), 2) if (b := [d.base for d in run if d.base is not None]) else None,
        "excess_kwh": round(subs - expected, 1),  # > 0: sub-meters add up to too much
        "suspects": _suspects(run, days, parent, kids, meters, subs - expected),
        "not_measured": [m for m in [parent, *kids] if sum(d.not_measured[m] for d in run) > NOT_MEASURED_SHARE * n],
        "note_id": run[0].note.note_id if run[0].note else None,
    }


def _suspects(
    run: list[_Day], days: list[_Day], parent: str, kids: list[str], meters: dict[str, Meter], excess: float,
) -> list[dict]:
    """Meters whose own change in consumption, taken back, would restore the balance.

    Two independent findings have to agree: how far a meter is from its own usual
    consumption, and how far it would have to be off to explain the imbalance.
    """
    good = [d for d in days if d.status == "OK" and d.kwh[parent] > 0]
    usual: Counter = Counter()
    for d in run:
        same = [g for g in good if g.off == d.off]
        ref = ([g for g in same if g.day < d.day] or same)[-REFERENCE_DAYS:]
        if len(ref) < MIN_REFERENCE_DAYS:
            return []
        for m in [parent, *kids]:
            usual[m] += median(g.kwh[m] / g.matched for g in ref) * d.matched
    now = {m: sum(d.kwh[m] for d in run) for m in usual}
    found: list[tuple[float, dict]] = []

    def suspect(mid: str, consistent: float) -> None:
        """`consistent`: the consumption at which the balance would be as usual."""
        if usual[mid] <= 0 or consistent <= 0:
            return
        if now[mid] < 0.1 * usual[mid]:  # stands still
            miss = abs(math.log(consistent / usual[mid]))
            if miss <= 2 * MATCH:
                found.append((miss, {"kind": "STOPPED", "factor": round(now[mid] / usual[mid], 2)}
                              | {"meter_id": mid, "name": meters[mid].name}))
            return
        factor = now[mid] / usual[mid]
        miss = abs(math.log(now[mid] / consistent / factor))
        if miss <= MATCH and abs(math.log(factor)) >= MATCH:
            found.append((miss, {"kind": "FACTOR", "factor": round(now[mid] / consistent, 3)}
                          | {"meter_id": mid, "name": meters[mid].name}))

    for k in kids:
        suspect(k, now[k] - excess)
    share = median(d.kwh[parent] / s for d in good if (s := sum(d.kwh[k] for k in kids)) > 0) if good else 0
    suspect(parent, share * sum(now[k] for k in kids))
    found.sort(key=lambda f: f[0])
    return [s for _, s in found[:2]]
