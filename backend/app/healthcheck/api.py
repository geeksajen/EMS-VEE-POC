from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import HealthCheckRun, utcnow
from .analyze import analyze
from .parser import parse_meters, parse_readings
from .sample import generate

router = APIRouter(prefix="/api/healthcheck", tags=["healthcheck"])

MAX_CSV_CHARS = 60_000_000  # ~ 90 days x 300 meters; plenty for a POC


class RunRequest(BaseModel):
    source_name: str = Field("uploaded.csv", max_length=255)
    readings_csv: str = Field(..., max_length=MAX_CSV_CHARS)
    meters_csv: str | None = Field(None, max_length=5_000_000)
    tz_offset_minutes: int = Field(480, ge=-720, le=840)


def _run(db: Session, source: str, readings: str, meters_csv: str | None, tz: int, extra: dict | None = None) -> dict:
    parsed = parse_readings(readings, tz)
    meters = parse_meters(meters_csv, parsed.issues)
    result = analyze(parsed, meters, tz)
    run_id = str(uuid.uuid4())
    params = {"tz_offset_minutes": tz, "has_meters_csv": bool(meters_csv and meters_csv.strip()), **(extra or {})}
    run = HealthCheckRun(
        run_id=run_id, created_at=utcnow(), source_name=source, params=params,
        summary=result.get("summary", {}), result=result,
    )
    db.add(run)
    db.commit()
    return _full(run)


def _full(run: HealthCheckRun) -> dict:
    return {"run_id": run.run_id, "created_at": run.created_at, "source_name": run.source_name,
            "params": run.params, **run.result}


@router.post("/runs")
def create_run(req: RunRequest, db: Session = Depends(get_db)):
    return _run(db, req.source_name, req.readings_csv, req.meters_csv, req.tz_offset_minutes)


@router.post("/runs/sample")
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
    return _full(run)


@router.delete("/runs/{run_id}")
def delete_run(run_id: str, db: Session = Depends(get_db)):
    run = db.get(HealthCheckRun, run_id)
    if run is None:
        raise HTTPException(404, "health check run not found")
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
