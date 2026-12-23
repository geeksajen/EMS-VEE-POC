"""Monthly report on the golden record.

Time convention: a reading stamped 00:15 describes 00:00-00:15, because interval
energy is "this register reading minus the previous one". A month (or a day)
therefore owns the stamps in (start, end]: the reading at 00:00 on the 1st closes
the previous month. That makes a month's kWh equal to the difference of the
register readings at its two boundaries, which the report also shows as a check.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..billing.bill import bills
from ..config import INTERVAL, INTERVALS_PER_DAY, SITE_UTC_OFFSET
from ..models import BackfillConflict, Meter, TelemetryAuditLog, TelemetryEffective, TelemetryRaw, User, utcnow
from ..quality import ANOMALY_FLAGS, FLAG_LABELS, AuditAction, ConflictStatus, MetricType, Quality, VeeStatus
from ..vee.balance import open_days

KWH, KW = MetricType.KWH_IMPORT.value, MetricType.KW_DEMAND.value
SITE_TZ = timezone(SITE_UTC_OFFSET)
MANUAL = [AuditAction.MANUAL_EDIT.value, AuditAction.MANUAL_ACCEPT.value]
SOURCES = {VeeStatus.RAW_VALID.value: "measured", VeeStatus.ESTIMATED.value: "estimated", VeeStatus.EDITED.value: "edited"}


def day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=SITE_TZ).astimezone(timezone.utc)


def owning_day(stamp: datetime) -> date:
    return (stamp - INTERVAL).astimezone(SITE_TZ).date()


def next_month(first: date) -> date:
    return (first + timedelta(days=32)).replace(day=1)


def available_months(db: Session) -> list[str]:
    """Months with data, latest first."""
    lo, hi = db.execute(select(func.min(TelemetryEffective.time), func.max(TelemetryEffective.time))).one()
    if lo is None:
        return []
    first, last = owning_day(lo).replace(day=1), owning_day(hi).replace(day=1)
    out = []
    while first <= last:
        out.append(f"{first:%Y-%m}")
        first = next_month(first)
    return out[::-1]


@dataclass
class _Meter:
    kwh: dict[str, float] = field(default_factory=lambda: dict.fromkeys(SOURCES.values(), 0.0))
    daily: dict[date, dict[str, float]] = field(
        default_factory=lambda: defaultdict(lambda: dict.fromkeys(SOURCES.values(), 0.0)))
    unresolved_by_day: Counter = field(default_factory=Counter)
    usable: Counter = field(default_factory=Counter)       # metric -> intervals with a value
    unresolved: Counter = field(default_factory=Counter)   # metric -> intervals without one
    estimated: int = 0
    edited: int = 0
    register_note: str | None = None  # why the register readings cannot be subtracted
    first: dict[str, datetime] = field(default_factory=dict)  # metric -> earliest interval
    last: dict[str, datetime] = field(default_factory=dict)   # metric -> latest interval
    peak: tuple[float, datetime, str] | None = None


def monthly_report(db: Session, first: date) -> dict:
    end_day = next_month(first)
    start, end = day_start(first), day_start(end_day)
    n_days = (end_day - first).days
    expected = n_days * INTERVALS_PER_DAY
    days = [first + timedelta(days=i) for i in range(n_days)]

    E = TelemetryEffective
    acc: dict[str, _Meter] = defaultdict(_Meter)
    anomalies: Counter = Counter()
    rows = db.execute(
        select(E.time, E.meter_id, E.metric_type, E.value, E.vee_status, E.quality_code)
        .where(E.time > start, E.time <= end).execution_options(yield_per=5000)
    )
    for t, mid, metric, value, status, code in rows:
        m = acc[mid]
        m.first[metric] = min(t, m.first.get(metric, t))
        m.last[metric] = max(t, m.last.get(metric, t))
        for flag in ANOMALY_FLAGS:
            if code & flag:
                anomalies[(mid, metric, flag.name)] += 1
        if metric == KWH:
            m.register_note = _register_problem(code) or m.register_note
        if value is None:
            m.unresolved[metric] += 1
            if metric == KWH:
                m.unresolved_by_day[owning_day(t)] += 1
            continue
        m.usable[metric] += 1
        m.estimated += status == VeeStatus.ESTIMATED.value
        m.edited += status == VeeStatus.EDITED.value
        if metric == KWH:
            source = SOURCES[status]
            m.kwh[source] += value
            m.daily[owning_day(t)][source] += value
        elif m.peak is None or value > m.peak[0]:
            m.peak = (value, t, status)

    meters = {m.meter_id: m for m in db.scalars(select(Meter))}
    reg_start, reg_end = _registers(db, start, end)
    out = []
    for mid in _tree_order(meters):
        if mid not in acc:
            continue
        a, meter = acc[mid], meters[mid]
        has_kwh = bool(a.usable[KWH] or a.unresolved[KWH])
        total = sum(a.kwh.values())
        r0, r1 = reg_start.get(mid), reg_end.get(mid)
        diff = r1 - r0 if r0 is not None and r1 is not None and not a.register_note else None
        parent = meter.parent_meter_id if meter.parent_meter_id in acc else None
        out.append({
            "meter_id": mid, "name": meter.name, "parent_meter_id": parent,
            "kwh": round(total, 3) if has_kwh else None,
            "kwh_by_source": {k: round(v, 3) for k, v in a.kwh.items()},
            "register_start": r0, "register_end": r1, "register_kwh": _r(diff),
            "register_gap_kwh": _r(total - diff) if diff is not None and has_kwh else None,
            "register_note": a.register_note if a.register_note
                             else None if diff is not None or not has_kwh else "月初或月底剛好缺讀數，無法核對",
            "peak_kw": _r(a.peak[0]) if a.peak else None,
            "peak_at": a.peak[1] if a.peak else None,
            "peak_status": a.peak[2] if a.peak else None,
            "coverage_pct": round(100 * a.usable[KWH if has_kwh else KW] / expected, 2),
            "partial": max(a.first.values()) > start + INTERVAL or min(a.last.values()) < end,
            "unresolved_points": a.unresolved.total(),
            "estimated_points": a.estimated, "edited_points": a.edited,
            "daily": [
                {"date": d, **{k: round(v, 3) for k, v in a.daily[d].items()}, "unresolved_points": a.unresolved_by_day[d]}
                for d in days
            ] if has_kwh else [],
        })

    top = [m for m in out if m["parent_meter_id"] is None and m["kwh"] is not None]
    C = BackfillConflict
    open_conflicts = db.scalar(select(func.count()).select_from(C).where(
        C.status == ConflictStatus.OPEN.value, C.time > start, C.time <= end))
    unresolved = sum(m["unresolved_points"] for m in out)
    ended = utcnow() >= end
    partial = sum(m["partial"] for m in out)
    return {
        "month": f"{first:%Y-%m}", "generated_at": utcnow(), "timezone": "UTC+8", "expected_points": expected,
        # final = nothing in this month is still waiting for somebody
        "final": bool(out) and ended and not partial and not unresolved and not open_conflicts,
        "month_ended": ended, "meters_partial": partial, "unresolved_points": unresolved, "open_conflicts": open_conflicts,
        "imbalanced_days": open_days(db, first, end_day),  # a hint, does not keep the month from being final
        "top_level": {
            "meters": [m["name"] for m in top],
            "kwh": round(sum(m["kwh"] for m in top), 3) if top else None,
            "kwh_not_measured": round(
                sum(m["kwh_by_source"]["estimated"] + m["kwh_by_source"]["edited"] for m in top), 3),
        },
        "meters": out,
        "anomalies": [
            {"meter_id": mid, "name": meters[mid].name, "metric_type": metric, "flag": flag,
             "label": FLAG_LABELS[flag], "points": n}
            for (mid, metric, flag), n in sorted(anomalies.items())
        ],
        "changes": _changes(db, start, end, meters),
        "bills": bills(db, first, end_day),
    }


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 3) + 0.0  # turns -0.0 into 0.0


def _register_problem(code: int) -> str | None:
    """A break in the register itself makes "last minus first reading" meaningless."""
    if code & Quality.NEGATIVE_DELTA:
        return "本月有換表或電度倒退，無法直接用讀數差核對"
    # After an outage (SPIKE) a large step is real energy, and an accepted reading was judged correct.
    if code & Quality.OUT_OF_RANGE and not code & (Quality.SPIKE | Quality.MANUAL_ACCEPT):
        return "本月讀數有不合理的跳升（例如單位或倍率改變），無法直接用讀數差核對"
    return None


def _registers(db: Session, start: datetime, end: datetime) -> tuple[dict[str, float], dict[str, float]]:
    """Register readings that enclose exactly the intervals the month counts.

    Normally the readings at the two boundaries. For a meter whose data begins or
    ends inside the month, its first or last reading. A boundary reading that is
    merely missing has no substitute, so that meter cannot be checked.
    """
    R = TelemetryRaw
    kwh = R.metric_type == KWH
    span = {mid: (lo, hi) for mid, lo, hi in db.execute(
        select(R.meter_id, func.min(R.time), func.max(R.time)).where(kwh).group_by(R.meter_id))}

    def at(times: dict[str, datetime]) -> dict[str, float]:
        rows = db.execute(
            select(R.meter_id, R.time, R.raw_value).where(kwh, R.time.in_(set(times.values()))).order_by(R.ingested_at))
        return {mid: v for mid, t, v in rows if v is not None and times.get(mid) == t}  # latest delivery wins

    inside = {mid: s for mid, s in span.items() if s[0] < end and s[1] > start}
    return (at({mid: max(lo, start) for mid, (lo, _) in inside.items()}),
            at({mid: min(hi, end) for mid, (_, hi) in inside.items()}))


def _tree_order(meters: dict[str, Meter]) -> list[str]:
    """Parents directly followed by their sub-meters."""
    children = defaultdict(list)
    for m in sorted(meters.values(), key=lambda m: (not m.is_main_meter, m.meter_id)):
        children[m.parent_meter_id].append(m.meter_id)
    out: list[str] = []
    seen: set[str] = set()

    def visit(mid: str) -> None:
        if mid not in seen:
            seen.add(mid)
            out.append(mid)
            for c in children[mid]:
                visit(c)

    for mid in [*children[None], *sorted(meters)]:  # the second part catches cycles
        visit(mid)
    return out


def _changes(db: Session, start: datetime, end: datetime, meters: dict[str, Meter]) -> list[dict]:
    """What people changed in this month, one row per operation and series."""
    A = TelemetryAuditLog
    names = dict(db.execute(select(User.username, User.display_name)).all())
    groups: dict[tuple, dict] = {}
    rows = db.scalars(
        select(A).where(A.target_time > start, A.target_time <= end, A.action_type.in_(MANUAL))
        .order_by(A.created_at, A.audit_id))
    for a in rows:
        key = (a.batch_id or a.audit_id, a.meter_id, a.metric_type)
        g = groups.setdefault(key, {
            "changed_at": a.created_at, "actor_id": a.actor_id, "actor_name": names.get(a.actor_id, a.actor_id),
            "meter_id": a.meter_id, "name": meters[a.meter_id].name, "metric_type": a.metric_type,
            "start": a.target_time, "end": a.target_time, "points": 0, "old_sum": 0.0, "new_sum": 0.0,
            "reason_code": a.reason_code, "comment": a.comment,
        })
        g["start"], g["end"] = min(g["start"], a.target_time), max(g["end"], a.target_time)
        g["points"] += 1
        g["old_sum"] += a.old_value or 0.0
        g["new_sum"] += a.new_value or 0.0
    for g in groups.values():
        old, new = g.pop("old_sum"), g.pop("new_sum")
        g["kwh_change"] = round(new - old, 3) if g["metric_type"] == KWH else None
    return list(groups.values())
