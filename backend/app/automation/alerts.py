"""What people should hear about, and the mail that tells them.

Alerts are written first and mailed later, several in one mail, so a series of
small files does not become a series of mails.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..config import SITE_UTC_OFFSET
from ..models import Alert, AutomationSettings, DataImport, Meter, TelemetryEffective, TelemetryRaw, utcnow
from ..quality import FLAG_LABELS, AlertKind, VeeStatus, anomaly_names
from . import mail

METRIC_LABEL = {"kWh_import": "kWh", "kW_demand": "kW"}
MAX_LINES = 30  # per section of a mail
MAX_AGE = timedelta(days=3)  # older alerts are not mailed once a mail server is finally set up

SECTIONS = [
    (AlertKind.IMPORT_FAILED, "無法匯入的檔案"),
    (AlertKind.OUTAGE, "沒有收到新資料的電錶"),
    (AlertKind.ANOMALY, "新的資料異常"),
    (AlertKind.RECOVERED, "已恢復的電錶"),
]


def settings(db: Session) -> AutomationSettings:
    row = db.get(AutomationSettings, 1)
    if row is None:
        row = AutomationSettings(id=1, enabled=False, outage_hours=36, mail_every_hours=4, recipients=[], site_url="")
        db.add(row)
        db.flush()
    return row


def site_time(t: datetime) -> str:
    return (t + SITE_UTC_OFFSET).strftime("%Y-%m-%d %H:%M")


def add(db: Session, kind: AlertKind, subject: str, message: str) -> Alert:
    row = Alert(kind=kind.value, subject=subject[:255], message=message, created_at=utcnow())
    db.add(row)
    return row


def new_exceptions(db: Session, since: datetime) -> list[str]:
    """One line per meter: what the import that began at `since` left to be handled."""
    found: dict[str, dict[str, int]] = {}
    rows = db.execute(
        select(TelemetryEffective.meter_id, TelemetryEffective.metric_type, TelemetryEffective.quality_code, func.count())
        .where(TelemetryEffective.vee_status == VeeStatus.FAILED_UNRESOLVED.value, TelemetryEffective.updated_at >= since)
        .group_by(TelemetryEffective.meter_id, TelemetryEffective.metric_type, TelemetryEffective.quality_code)
    )
    for meter_id, metric, code, n in rows:
        counts = found.setdefault(meter_id, {})
        for name in anomaly_names(code):
            label = f"{METRIC_LABEL.get(metric, metric)} {FLAG_LABELS[name]}"
            counts[label] = counts.get(label, 0) + n
    names = dict(db.execute(select(Meter.meter_id, Meter.name)).tuples().all())
    return [f"{_title(m, names)}：{'、'.join(f'{k} {n} 個區間' for k, n in sorted(c.items()))}" for m, c in sorted(found.items())]


def _title(meter_id: str, names: dict[str, str]) -> str:
    name = names.get(meter_id, meter_id)
    return name if name == meter_id else f"{name}（{meter_id}）"


def check_outages(db: Session, hours: int, now: datetime | None = None) -> None:
    """Open an alert for every series that stopped arriving, close those that are back."""
    now = now or utcnow()
    opened = {a.subject: a for a in db.scalars(select(Alert).where(Alert.kind == AlertKind.OUTAGE.value, Alert.ended_at.is_(None)))}
    names = dict(db.execute(select(Meter.meter_id, Meter.name)).tuples().all())
    last: dict[str, datetime] = {}
    if db.scalar(select(DataImport.import_id).limit(1)):  # demo data does not go on
        for meter_id in names:
            for metric in METRIC_LABEL:
                # one indexed lookup per series; grouping would read the whole table
                t = db.scalar(select(func.max(TelemetryRaw.time)).where(
                    TelemetryRaw.meter_id == meter_id, TelemetryRaw.metric_type == metric))
                if t is not None:
                    last[f"{meter_id}|{metric}"] = t
    for key, t in last.items():
        meter_id, metric = key.rsplit("|", 1)
        title = f"{_title(meter_id, names)} {METRIC_LABEL[metric]}"
        late = now - t > timedelta(hours=hours)
        if late and key not in opened:
            add(db, AlertKind.OUTAGE, key, f"{title}：最後一筆是 {site_time(t)}")
        elif not late and key in opened:
            alert = opened.pop(key)
            alert.ended_at = now
            if alert.mailed_at:  # nobody needs to hear the end of something they never heard of
                add(db, AlertKind.RECOVERED, key, f"{title}：已收到新資料，最後一筆是 {site_time(t)}")
    for key, alert in opened.items():
        if key not in last:  # the data was reset
            alert.ended_at = now
    db.flush()


def waiting(db: Session, now: datetime) -> list[Alert]:
    return list(db.scalars(
        select(Alert).where(Alert.mailed_at.is_(None), Alert.created_at >= now - MAX_AGE,
                            # over before it was mailed
                            (Alert.kind != AlertKind.OUTAGE.value) | Alert.ended_at.is_(None))
        .order_by(Alert.alert_id)
    ))


def compose(alerts: list[Alert], site_url: str, series: int) -> tuple[str, str]:
    by_kind = {k: [a for a in alerts if a.kind == k.value] for k, _ in SECTIONS}
    outages = by_kind[AlertKind.OUTAGE]
    count = {
        "個檔案無法匯入": len(by_kind[AlertKind.IMPORT_FAILED]),
        "顆電錶沒有新資料": len({a.subject.rsplit("|", 1)[0] for a in outages}),
        "次匯入有新異常": len(by_kind[AlertKind.ANOMALY]),
        "顆電錶已恢復": len({a.subject.rsplit("|", 1)[0] for a in by_kind[AlertKind.RECOVERED]}),
    }
    subject = "[EMS] " + "、".join(f"{n} {what}" for what, n in count.items() if n)
    parts = []
    for kind, title in SECTIONS:
        items = by_kind[kind]
        if not items:
            continue
        lines = [f"■ {title}"]
        if kind is AlertKind.OUTAGE and len(items) > 1 and len(items) == series:
            lines.append("所有電錶都沒有新資料，可能是檔案沒有送到匯入資料夾。")
        lines += [f"- {line}" if not i else f"  {line}" for a in items[:MAX_LINES] for i, line in enumerate(a.message.split("\n"))]
        if len(items) > MAX_LINES:
            lines.append(f"…另外還有 {len(items) - MAX_LINES} 項，請到系統查看。")
        parts.append("\n".join(lines))
    if site_url:
        parts.append(f"到系統處理：{site_url}")
    parts.append("這封信由 EMS 資料品質覆核後台自動寄出，收件人與頻率可以在「設定」修改。")
    return subject, "\n\n".join(parts) + "\n"


def mail_waiting(db: Session, now: datetime | None = None) -> bool:
    """Mail what is waiting, unless the last mail is too recent. Raises nothing: the
    settings page shows `mail_error`. Returns False when an attempt failed."""
    now = now or utcnow()
    s = settings(db)
    if not s.recipients or not mail.configured():
        return True
    if s.mailed_at and now - s.mailed_at < timedelta(hours=s.mail_every_hours):
        return True
    alerts = waiting(db, now)
    if not alerts:
        return True
    pairs = db.scalar(select(func.count()).select_from(
        select(TelemetryEffective.meter_id, TelemetryEffective.metric_type).distinct().subquery())) or 0
    subject, body = compose(alerts, s.site_url, pairs)
    recipients, ids = list(s.recipients), [a.alert_id for a in alerts]
    db.commit()  # do not hold the database while a mail server takes its time
    try:
        warning = mail.send(recipients, subject, body)
    except mail.MailError as e:
        settings(db).mail_error = str(e)
        db.commit()
        return False
    db.execute(update(Alert).where(Alert.alert_id.in_(ids)).values(mailed_at=now))
    s = settings(db)
    s.mailed_at, s.mail_error = now, warning
    db.commit()
    return True
