from __future__ import annotations

import gzip
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..auth.deps import require_admin, require_operator
from ..database import get_db
from ..models import DataImport, HealthCheckRun, HealthCheckSource, MeterRules, User, utcnow
from ..vee.rules import overrides
from .analyze import analyze
from .columns import ColumnMapping, inspect_csv, mapping_problem, reuse
from .excel import ExcelError, read_excel
from .importer import DemoDataPresent, NothingToImport, import_readings
from .parser import is_standard, parse_meters, parse_readings
from .sample import generate

router = APIRouter(prefix="/api/healthcheck", tags=["healthcheck"])

MAX_CSV_CHARS = 60_000_000  # ~ 90 days x 300 meters; plenty for a POC


class RunRequest(BaseModel):
    source_name: str = Field("uploaded.csv", max_length=255)
    readings_csv: str = Field(..., max_length=MAX_CSV_CHARS)
    meters_csv: str | None = Field(None, max_length=5_000_000)
    tz_offset_minutes: int = Field(480, ge=-720, le=840)
    mapping: ColumnMapping | None = Field(None, description="what the columns are; omit for the documented names")


@router.post("/excel", dependencies=[Depends(require_operator)])
def excel(
    data: bytes = Body(..., media_type="application/octet-stream"),
    sheet: str | None = Query(None, max_length=64),
):
    """One worksheet as CSV text, to be used wherever a CSV file is. Nothing is stored."""
    try:
        return read_excel(data, sheet, MAX_CSV_CHARS)
    except ExcelError as e:
        raise HTTPException(422, str(e)) from e


class InspectRequest(BaseModel):
    readings_csv: str = Field(..., max_length=MAX_CSV_CHARS)


@router.post("/inspect", dependencies=[Depends(require_operator)])
def inspect(req: InspectRequest, db: Session = Depends(get_db)):
    """Propose what each column of a file is. `ready` means nobody needs to look at it:
    the documented columns, or the columns of an earlier import."""
    found = propose(db, req.readings_csv)
    if found is None:
        raise HTTPException(422, "找不到讀值：沒有任何一列同時有日期和數字。請確認選對檔案；如果是從網頁或系統匯出的 .xls，請用 Excel 開啟後另存成 .xlsx")
    return found


def propose(db: Session, text: str) -> dict | None:
    """What `inspect_csv` finds, completed from earlier imports. `tz_offset_minutes`
    is the one used with these columns before, None if they are new."""
    found = inspect_csv(text)
    if found is None:
        return None
    guess: ColumnMapping = found["mapping"]
    ready = is_standard(guess) and not mapping_problem(guess) and "kwh_interval" not in guess.metrics.values()
    remembered, tz = False, None
    if found["has_header"]:
        # only the parameters: the results of a health check are large
        earlier = db.scalars(
            select(HealthCheckRun.params).join(DataImport, DataImport.run_id == HealthCheckRun.run_id)
            .order_by(DataImport.created_at.desc()).limit(50)
        )
        for params in earlier:
            if params.get("mapping") and (same := reuse(guess, ColumnMapping(**params["mapping"]))):
                tz = params["tz_offset_minutes"]
                if not ready:
                    guess, remembered, ready = same, True, mapping_problem(same) is None
                break
    return {**found, "mapping": guess, "ready": ready, "remembered": remembered, "tz_offset_minutes": tz}


def _run(db: Session, source: str, readings: str, meters_csv: str | None, tz: int, extra: dict | None = None,
         mapping: ColumnMapping | None = None) -> dict:
    parsed = parse_readings(readings, tz, mapping=mapping)
    meters = parse_meters(meters_csv, parsed.issues)
    known = {r.meter_id: overrides(r) for r in db.scalars(select(MeterRules))}
    result = analyze(parsed, meters, tz, known)
    run_id = str(uuid.uuid4())
    params = {"tz_offset_minutes": tz, "has_meters_csv": bool(meters_csv and meters_csv.strip()), **(extra or {})}
    if mapping:
        params["mapping"] = mapping.model_dump()
    run = HealthCheckRun(
        run_id=run_id, created_at=utcnow(), source_name=source, params=params,
        summary=result.get("summary", {}), result=result,
    )
    db.add(run)
    db.flush()
    db.add(HealthCheckSource(
        run_id=run_id,
        readings_gz=gzip.compress(readings.encode("utf-8"), compresslevel=5),
        meters_gz=gzip.compress(meters_csv.encode("utf-8")) if meters_csv and meters_csv.strip() else None,
    ))
    db.commit()
    return _full(db, run)


def _full(db: Session, run: HealthCheckRun) -> dict:
    has_source = db.scalar(select(HealthCheckSource.run_id).where(HealthCheckSource.run_id == run.run_id)) is not None
    last_import = db.scalar(
        select(DataImport.created_at).where(DataImport.run_id == run.run_id)
        .order_by(DataImport.created_at.desc()).limit(1)
    )
    return {"importable": has_source and not run.result.get("empty", True), "imported_at": last_import,
            "run_id": run.run_id, "created_at": run.created_at, "source_name": run.source_name,
            "params": run.params, **run.result}


@router.post("/runs", dependencies=[Depends(require_operator)])
def create_run(req: RunRequest, db: Session = Depends(get_db)):
    if req.mapping and (problem := mapping_problem(req.mapping)):
        raise HTTPException(422, problem)
    return _run(db, req.source_name, req.readings_csv, req.meters_csv, req.tz_offset_minutes, mapping=req.mapping)


@router.post("/runs/sample", dependencies=[Depends(require_operator)])
def create_sample_run(days: int = Query(30, ge=14, le=90), seed: int = 7, db: Session = Depends(get_db)):
    readings, meters_csv, injections = generate(days=days, seed=seed)
    return _run(db, f"模擬資料（{days} 天，seed {seed}）", readings, meters_csv, 480,
                {"sample": {"days": days, "seed": seed, "injections": injections}})


@router.get("/runs")
def list_runs(limit: int = Query(30, le=200), db: Session = Depends(get_db)):
    runs = db.scalars(select(HealthCheckRun).order_by(HealthCheckRun.created_at.desc()).limit(limit))
    return [{"run_id": r.run_id, "created_at": r.created_at, "source_name": r.source_name, "summary": r.summary}
            for r in runs]


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(HealthCheckRun, run_id)
    if run is None:
        raise HTTPException(404, "health check run not found")
    return _full(db, run)


class ImportRequest(BaseModel):
    replace_demo: bool = Field(False, description="allow the generated demo data to be removed")


@router.post("/runs/{run_id}/import")
def import_run(
    run_id: str, req: ImportRequest, user: User = Depends(require_operator), db: Session = Depends(get_db)
):
    """Load the CSV of a health check into the VEE tables and validate it there."""
    run = db.get(HealthCheckRun, run_id)
    if run is None:
        raise HTTPException(404, "health check run not found")
    source = db.get(HealthCheckSource, run_id)
    if source is None:
        raise HTTPException(409, "這筆體檢是舊版建立的，沒有保存原始檔案；請重新上傳 CSV 體檢後再匯入")
    try:
        return import_readings(
            db, run_id=run_id, source_name=run.source_name, actor_id=user.username,
            readings=gzip.decompress(source.readings_gz).decode("utf-8"),
            meters_csv=gzip.decompress(source.meters_gz).decode("utf-8") if source.meters_gz else None,
            tz_offset_minutes=run.params["tz_offset_minutes"], replace_demo=req.replace_demo,
            mapping=ColumnMapping(**run.params["mapping"]) if run.params.get("mapping") else None,
        )
    except DemoDataPresent as e:
        raise HTTPException(409, str(e)) from e
    except NothingToImport as e:
        raise HTTPException(422, str(e)) from e
    except Exception:
        db.rollback()
        raise


@router.delete("/runs/{run_id}", dependencies=[Depends(require_admin)])
def delete_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(HealthCheckRun, run_id)
    if run is None:
        raise HTTPException(404, "health check run not found")
    db.execute(delete(HealthCheckSource).where(HealthCheckSource.run_id == run_id))
    db.delete(run)
    db.commit()
    return {"deleted": run_id}


def _csv(text: str, filename: str) -> Response:
    # UTF-8 BOM so Excel opens the Chinese meter names correctly
    return Response("﻿" + text, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/sample/readings.csv")
def sample_readings(days: int = Query(30, ge=14, le=90), seed: int = 7):
    readings, _, _ = generate(days=days, seed=seed)
    return _csv(readings, f"sample_readings_{days}d.csv")


@router.get("/sample/meters.csv")
def sample_meters(days: int = Query(30, ge=14, le=90), seed: int = 7):
    _, meters_csv, _ = generate(days=days, seed=seed)
    return _csv(meters_csv, "sample_meters.csv")


@router.get("/sample/manifest")
def sample_manifest(days: int = Query(30, ge=14, le=90), seed: int = 7):
    _, _, injections = generate(days=days, seed=seed)
    return {"days": days, "seed": seed, "injections": injections}
