from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from .api import router
from .database import Base, SessionLocal, engine
from .healthcheck.api import router as healthcheck_router
from .models import Meter

log = logging.getLogger("ems-vee")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        empty = db.scalar(select(Meter).limit(1)) is None
    if empty:
        # First launch: generate mock data + run validation so the UI has something to review.
        from seed_data import seed
        from .vee.validation import run_validation

        with SessionLocal() as db:
            res = seed(db)
            db.commit()
            v = run_validation(db)
            db.commit()
        log.warning("Empty database – seeded %s raw rows; validation %s", res.raw_rows, v)
    yield


app = FastAPI(
    title="EMS VEE POC",
    description="ETL / Validation-Estimation-Editing engine for 15-min meter telemetry.",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
app.include_router(healthcheck_router)
