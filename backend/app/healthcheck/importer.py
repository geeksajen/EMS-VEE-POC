"""Import a health-checked CSV into the VEE tables.

The same parser as the health check is used, so what gets imported is exactly
what was diagnosed: rejected rows stay out, timestamps are snapped to the grid,
and of duplicate rows the last one wins.

* The first import replaces the generated demo data (the caller must agree).
  Later imports are added to what is already there.
* telemetry_raw stays append-only: a reading identical to the stored one is
  skipped, a different one becomes a new row with a later ingested_at.
* Each series in the file is then validated, see vee.validation.
"""
from __future__ import annotations

import threading
import uuid
from datetime import timedelta

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from ..config import SITE_UTC_OFFSET
from ..models import VEE_TABLES, DataImport, Meter, TelemetryRaw, utcnow
from ..vee.freeze import frozen_months
from ..vee.series import load_raw_latest
from ..vee.validation import judge_raw, validate_imported_series
from .columns import ColumnMapping
from .parser import MeterInfo, parse_meters, parse_readings


# an upload and the watched folder must not judge the same series at the same time
_ONE_AT_A_TIME = threading.Lock()


class DemoDataPresent(Exception):
    pass


class NothingToImport(Exception):
    pass


def import_readings(
    db: Session, *, run_id: str, source_name: str, actor_id: str, readings: str,
    meters_csv: str | None, tz_offset_minutes: int, replace_demo: bool,
    mapping: ColumnMapping | None = None,
) -> dict:
    with _ONE_AT_A_TIME:
        return _import(db, run_id, source_name, actor_id, readings, meters_csv, tz_offset_minutes, replace_demo, mapping)


def _import(
    db: Session, run_id: str, source_name: str, actor_id: str, readings: str,
    meters_csv: str | None, tz_offset_minutes: int, replace_demo: bool, mapping: ColumnMapping | None,
) -> dict:
    parsed = parse_readings(readings, tz_offset_minutes, mapping=mapping)
    if not parsed.series:
        raise NothingToImport("CSV 中沒有可用的讀值")
    master = parse_meters(meters_csv, parsed.issues)

    has_imports = db.scalar(select(DataImport).limit(1)) is not None
    has_meters = db.scalar(select(Meter).limit(1)) is not None
    demo_replaced = has_meters and not has_imports
    if demo_replaced:
        if not replace_demo:
            raise DemoDataPresent("VEE 目前是模擬資料，匯入會先清除模擬資料與其稽核紀錄；確定要匯入請帶 replace_demo=true")
        _clear_workspace(db)

    warnings: list[str] = []
    if timedelta(minutes=tz_offset_minutes) != SITE_UTC_OFFSET:
        warnings.append("資料時區不是 UTC+8：同類日推估仍以 UTC+8 判斷平日與假日")
    new_meters = _upsert_meters(db, sorted({m for m, _ in parsed.series}), master, warnings)

    frozen = frozen_months(db)  # before `now`: readings that miss a closing must be stamped after it
    now, import_id = utcnow(), str(uuid.uuid4())
    file_end = max(t for s in parsed.series.values() for t in s)
    stats = {"raw_added": 0, "raw_unchanged": 0, "inserted": 0, "flagged": 0, "backfilled": 0, "conflicts": 0, "reopened": 0}
    in_frozen = 0
    for (meter_id, metric), series in sorted(parsed.series.items()):
        stored = load_raw_latest(db, meter_id, metric)
        before = judge_raw(db, meter_id, metric)
        rows = [
            dict(time=t, meter_id=meter_id, metric_type=metric, raw_value=v, ingested_at=now)
            for t, v in sorted(series.items())
            if t not in stored or stored[t] != v
        ]
        if rows:
            db.execute(insert(TelemetryRaw), rows)
        stats["raw_added"] += len(rows)
        in_frozen += sum(frozen.covers(r["time"]) for r in rows)
        stats["raw_unchanged"] += len(series) - len(rows)
        for k, n in validate_imported_series(
            db, meter_id, metric, before=before, file_end=file_end, source=source_name, import_id=import_id,
        ).items():
            stats[k] += n

    if stats["conflicts"]:
        warnings.append(f"{stats['conflicts']} 個既有區間與新資料不一致，已先保留原本的值，請到「補傳比對」決定")
    if stats["reopened"]:
        warnings.append(f"{stats['reopened']} 個分攤過的區間因斷線範圍改變而重新開放，請再執行一次自動推估")
    if in_frozen:
        warnings.append(f"{in_frozen:,} 筆新讀值屬於已月結或審核中的月份：已保存，但不會改變月結的數字；解鎖後請重新執行驗證")
    result = {
        "meters": len({m for m, _ in parsed.series}), "new_meters": new_meters,
        **stats, "demo_replaced": demo_replaced, "warnings": warnings,
        "issues": [{"label": c["label"], "count": c["count"]} for c in parsed.issues.as_dict()["counts"]
                   if c["severity"] == "rejected" or c["code"] == "WRONG_STEP"],
    }
    record = DataImport(
        import_id=import_id, created_at=now, run_id=run_id,
        source_name=source_name, actor_id=actor_id, result=result,
    )
    db.add(record)
    db.commit()
    return {"import_id": record.import_id, "created_at": record.created_at, **result}


def _clear_workspace(db: Session) -> None:
    """Drop and recreate the VEE tables (the append-only triggers rule out DELETE).
    Saved health checks are kept."""
    from ..database import Base

    db.commit()  # release the read snapshot before the schema change
    db.expunge_all()
    bind = db.get_bind()
    Base.metadata.drop_all(bind, tables=VEE_TABLES)
    Base.metadata.create_all(bind, tables=VEE_TABLES)


def _upsert_meters(db: Session, meter_ids: list[str], master: dict[str, MeterInfo], warnings: list[str]) -> int:
    """Create the meters found in the file; refresh known ones from the master CSV."""
    created, rerated = 0, []
    for mid in meter_ids:
        info = master.get(mid)
        rated = info.max_rated_kw if info and info.max_rated_kw and info.max_rated_kw > 0 else None
        meter = db.get(Meter, mid)
        if meter is None:
            db.add(Meter(meter_id=mid, name=info.name if info else mid, max_rated_kw=rated,
                         is_main_meter=bool(info and info.is_main_meter)))
            created += 1
        elif info:
            # an empty field in the file must not undo what was entered in the application
            meter.name = info.name if info.named else meter.name
            if info.is_main_meter is not None:
                meter.is_main_meter = info.is_main_meter
            if rated and meter.max_rated_kw and rated != meter.max_rated_kw:
                rerated.append(f"{mid} {meter.max_rated_kw:g} → {rated:g} kW")
            meter.max_rated_kw = rated or meter.max_rated_kw
    db.flush()  # parents must exist before the self-referencing key is set

    orphans = []
    for mid in meter_ids:
        parent = master[mid].parent_meter_id if mid in master else None
        if not parent or parent == mid:
            continue
        if db.get(Meter, parent) is None:
            orphans.append(mid)
            continue
        db.get(Meter, mid).parent_meter_id = parent
        db.get(Meter, mid).is_main_meter = False
        above = db.get(Meter, parent)
        if above.parent_meter_id is None and (parent not in master or master[parent].is_main_meter is None):
            above.is_main_meter = True  # not stated, but it has sub-meters and nothing above it
    db.flush()

    if rerated:
        warnings.append(f"依電錶主檔更新額定功率：{'、'.join(rerated)}；檔案以外的既有區間沒有重新判斷")
    if orphans:
        warnings.append(f"找不到上層電錶，已略過上下層關係：{'、'.join(orphans)}")
    unrated = [mid for mid in meter_ids if db.get(Meter, mid).max_rated_kw is None]
    if unrated:
        warnings.append(f"{len(unrated)} 顆電錶沒有額定功率，略過超過額定檢查")
    return created
