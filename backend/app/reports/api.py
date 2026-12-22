"""Taking results out: monthly report (JSON, Excel) and the cleaned data (CSV)."""
from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import SessionLocal, get_db
from ..models import Meter, MonthClosing, TelemetryEffective
from ..quality import ACTIVE_CLOSINGS, MetricType, decode
from .excel import workbook
from .closing import report_with_closing
from .monthly import SITE_TZ, available_months, day_start

router = APIRouter(prefix="/api", tags=["reports"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# "kWh_interval", not "kWh_import": these are amounts per interval, so the file must
# not pass for register readings if somebody uploads it to the health check.
EXPORT_METRIC = {MetricType.KWH_IMPORT.value: ("kWh_interval", "kWh"), MetricType.KW_DEMAND.value: ("kW_demand", "kW")}


def _month(month: str = Query(..., pattern=r"^20\d\d-(0[1-9]|1[0-2])$")) -> date:
    return date.fromisoformat(f"{month}-01")


@router.get("/reports/months")
def months(db: Session = Depends(get_db)) -> list[dict]:
    """Months with data, latest first; `closing` is SUBMITTED, LOCKED or null."""
    C = MonthClosing
    closing = dict(db.execute(select(C.month, C.status).where(C.status.in_(ACTIVE_CLOSINGS))).all())
    return [{"month": m, "closing": closing.get(m)} for m in available_months(db)]


@router.get("/reports/monthly")
def monthly(first: date = Depends(_month), db: Session = Depends(get_db)):
    return report_with_closing(db, first)


@router.get("/reports/monthly.xlsx")
def monthly_xlsx(first: date = Depends(_month), closing_id: int | None = None, db: Session = Depends(get_db)):
    """`closing_id` asks for an earlier approved version instead of the current figures."""
    r = report_with_closing(db, first, closing_id)
    version = f"-v{r['closing']['revision']}" if r["closing"] and r["closing"]["revision"] else ""
    return Response(workbook(r), media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="ems-report-{first:%Y-%m}{version}.xlsx"'})


def _text(s: str) -> str:
    """Excel runs CSV cells that start like a formula; meter names come from uploads."""
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


@router.get("/export/telemetry.csv")
def export_csv(
    start: date = Query(..., description="first local day"), end: date = Query(..., description="last local day"),
    meter_id: str | None = None, metric_type: MetricType | None = None, db: Session = Depends(get_db),
):
    """The golden record, one row per interval. Unresolved intervals are listed with an empty value."""
    if end < start:
        raise HTTPException(422, "結束日期不能早於開始日期")
    if meter_id and db.get(Meter, meter_id) is None:
        raise HTTPException(404, "找不到這顆電錶")
    if end.year > 2100 or start.year < 2000:
        raise HTTPException(422, "日期超出範圍")
    E = TelemetryEffective
    stmt = (
        select(E.time, E.meter_id, Meter.name, E.metric_type, E.value, E.vee_status, E.quality_code, E.version)
        .join(Meter, Meter.meter_id == E.meter_id)
        .where(E.time > day_start(start), E.time <= day_start(end + timedelta(days=1)))
        .order_by(E.meter_id, E.metric_type, E.time).execution_options(yield_per=5000)
    )
    if meter_id:
        stmt = stmt.where(E.meter_id == meter_id)
    if metric_type:
        stmt = stmt.where(E.metric_type == metric_type.value)

    def lines() -> Iterator[str]:
        buf = io.StringIO()
        out = csv.writer(buf)
        buf.write("\ufeff")  # so Excel reads the Chinese names correctly
        out.writerow(["interval_end", "meter_id", "meter_name", "metric", "value", "unit", "status", "flags", "version"])
        with SessionLocal() as own:  # the request's session may be closed before streaming ends
            for part in own.execute(stmt).partitions(5000):
                for t, mid, name, metric, value, status, code, version in part:
                    label, unit = EXPORT_METRIC[metric]
                    out.writerow([t.astimezone(SITE_TZ).isoformat(sep=" "), _text(mid), _text(name), label,
                                  "" if value is None else value, unit, status, "|".join(decode(code)), version])
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
        yield buf.getvalue()

    return StreamingResponse(lines(), media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="ems-data-{start}-{end}.csv"'})
