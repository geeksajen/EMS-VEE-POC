from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from .api import public_router, router
from .auth.api import router as auth_router
from .auth.deps import current_user
from .auth.service import bootstrap_admin
from .automation.api import router as automation_router
from .automation.watcher import Watcher
from .balance import router as balance_router
from .billing.api import router as billing_router
from .conflicts import router as conflicts_router
from .config import INITIAL_ADMIN_PASSWORD
from .database import SessionLocal, engine
from .healthcheck.api import router as healthcheck_router
from .migrate import migrate
from .models import Meter
from .reports.api import router as reports_router
from .reports.closing import router as closing_router
from .settings import router as settings_router
from .setup import router as setup_router

log = logging.getLogger("ems-vee")


@asynccontextmanager
async def lifespan(_: FastAPI):
    migrate(engine)
    with SessionLocal() as db:
        password = bootstrap_admin(db, INITIAL_ADMIN_PASSWORD)
        if password:
            shown = "the value of EMS_ADMIN_PASSWORD" if INITIAL_ADMIN_PASSWORD else password
            log.warning("First start - sign in as 'admin' with one-time password: %s", shown)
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
    watcher = Watcher()
    watcher.start()
    yield
    watcher.stop()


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
app.include_router(public_router)
app.include_router(auth_router)
# everything else needs a signed-in user; writing endpoints also check the role
app.include_router(router, dependencies=[Depends(current_user)])
app.include_router(conflicts_router, dependencies=[Depends(current_user)])
app.include_router(balance_router, dependencies=[Depends(current_user)])
app.include_router(billing_router, dependencies=[Depends(current_user)])
app.include_router(reports_router, dependencies=[Depends(current_user)])
app.include_router(closing_router, dependencies=[Depends(current_user)])
app.include_router(settings_router, dependencies=[Depends(current_user)])
app.include_router(setup_router, dependencies=[Depends(current_user)])
app.include_router(automation_router, dependencies=[Depends(current_user)])
app.include_router(healthcheck_router, dependencies=[Depends(current_user)])
