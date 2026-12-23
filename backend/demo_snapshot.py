"""Data of the online demo (website/demo/): the real API's answers, saved as files.

GitHub Pages cannot run the backend. This script fills a temporary database with
simulated data, works through a month-end close the way users would, and stores
what the API answers. frontend/src/demo.ts reads those files instead of the API.

The clock is set to fixed dates, so every build shows the same days and figures.

Usage (from backend/):
    pip install -r requirements-demo.txt
    python demo_snapshot.py ../website/demo/data
"""
from __future__ import annotations

import csv
import io
import os
import re
import secrets
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

WORK_DIR = tempfile.mkdtemp(prefix="ems-vee-demo-")
ONE_TIME, PASSWORD = secrets.token_urlsafe(16), secrets.token_urlsafe(16)  # gone with the database
os.environ["EMS_DATABASE_URL"] = f"sqlite:///{Path(WORK_DIR, 'demo.db').as_posix()}"
os.environ["EMS_IMPORT_DIR"] = "/data/inbox"  # only shown on the settings page; the import stays off
os.environ["EMS_ADMIN_PASSWORD"] = ONE_TIME

import time_machine  # noqa: E402  (the settings above must come first)
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from app.database import engine  # noqa: E402
from app.healthcheck.sample import generate  # noqa: E402
from app.main import app  # noqa: E402

TZ = timezone(timedelta(hours=8))
MONTH_CLOSE = datetime(2026, 12, 1, 9, 30, tzinfo=TZ)  # November is closed
TODAY = datetime(2026, 12, 15, 9, 30, tzinfo=TZ)       # what the visitor sees
DAYS = 44                                              # 1 November to 14 December
SAMPLE_DAYS = (14, 30, 60, 90)                         # DAY_OPTIONS in HealthCheckPage.tsx
KW, KWH = "kW_demand", "kWh_import"


def at(month: int, day: int, hour: int = 0, minute: int = 0) -> str:
    return datetime(2026, month, day, hour, minute, tzinfo=TZ).isoformat()


class Api:
    """A signed-in user."""

    def __init__(self, username: str, password: str):
        self.http = TestClient(app)
        self.post("/api/auth/login", {"username": username, "password": password})

    def call(self, method: str, path: str, body: object = None):
        r = self.http.request(method, path, json=body)
        if r.is_error:
            raise SystemExit(f"{method} {path}: {r.status_code} {r.text[:500]}")
        return r

    def get(self, path: str):
        return self.call("GET", path).json()

    def post(self, path: str, body: object = None, method: str = "POST"):
        return self.call(method, path, body).json()

    def edit(self, meter_id: str, metric: str, start: str, end: str, reason: str, comment: str, **action) -> None:
        r = self.post("/api/edits", {"meter_id": meter_id, "metric_type": metric, "start_time": start, "end_time": end,
                                     "reason_code": reason, "comment": comment, **action})
        if not r["updated"]:
            raise SystemExit(f"nothing was edited: {meter_id} {metric} {start}: {r}")

    def load(self, name: str, readings: str, meters: str | None = None) -> None:
        run = self.post("/api/healthcheck/runs", {"source_name": name, "readings_csv": readings, "meters_csv": meters})
        self.post(f"/api/healthcheck/runs/{run['run_id']}/import", {"replace_demo": True})


def first_sign_in(username: str) -> Api:
    """Everybody replaces the one-time password."""
    api = Api(username, ONE_TIME)
    api.post("/api/auth/password", {"current_password": ONE_TIME, "new_password": PASSWORD})
    return api


def to_csv(rows: list[list[str]]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([["timestamp", "meter_id", "metric_type", "value"], *rows])
    return out.getvalue()


def scenario() -> None:
    """November: imported, corrected, closed. December: imported, partly handled."""
    readings, meters, _ = generate(days=DAYS, now=TODAY)
    rows = list(csv.reader(io.StringIO(readings)))[1:]
    november = [r for r in rows if r[0] <= "2026-12-01 00:01"]
    december = [r for r in rows if r[0] >= "2026-12-01 00:00"]

    with time_machine.travel(MONTH_CLOSE):
        admin = first_sign_in("admin")
        for name, display, role in (("operator", "示範操作員", "operator"), ("viewer", "示範檢視者", "viewer")):
            admin.post("/api/users", {"username": name, "display_name": display, "role": role, "password": ONE_TIME})
        operator = first_sign_in("operator")
        operator.load("模擬資料 2026-11.csv", to_csv(november), meters)
        admin.post("/api/contracts/MAIN-A", {"plan": "HV3", "regular_kw": 480, "power_factor": 95}, "PUT")
        admin.post("/api/calendar", {"day": "2026-12-25", "day_off": True, "name": "行憲紀念日"}, "PUT")

        operator.edit("HVAC-1", KW, at(11, 30, 14), at(11, 30, 14, 30), "INRUSH_EVENT",
                      "冰水主機重新啟動，現場紀錄相符", action="ACCEPT_RAW")
        operator.post("/api/vee/estimate", {})
        for metric in (KWH, KW):
            operator.edit("HVAC-2", metric, at(11, 27, 9), at(12, 1), "CT_RATIO_ERROR",
                          "CT 倍率設成 2 倍，依現場確認修正", action="MANUAL_OVERRIDE", scale_factor=0.5)
        closing = operator.post("/api/closings", {"month": "2026-11", "comment": "異常已處理，請審核"})
        admin.post(f"/api/closings/{closing['closing_id']}/approve", {"comment": "與電錶讀數核對無誤"})

    with time_machine.travel(TODAY - timedelta(hours=1)):
        operator = Api("operator", PASSWORD)
        operator.load("模擬資料 2026-12.csv", to_csv(december), meters)
        # the pump's register switched from kWh to Wh on 7 December
        operator.edit("PUMP-1", KWH, at(12, 7, 2, 15), at(12, 15), "DEVICE_MALFUNCTION",
                      "韌體更新後改送 Wh，除以 1000 換回 kWh", action="MANUAL_OVERRIDE", scale_factor=0.001)
        operator.post("/api/vee/estimate", {"meter_id": "MAIN-A"})
        operator.post("/api/vee/estimate", {"meter_id": "PUMP-1"})
        # late readings that differ from the ones already there
        late = [[t, m, k, f"{float(v) * 1.08:.3f}"] for t, m, k, v in december
                if m == "FAN-1" and k == KW and "2026-12-09 10:00" <= t <= "2026-12-09 13:00:00"]
        operator.load("模擬補傳 2026-12-09.csv", to_csv(late))


def file_name(path: str) -> str:
    """The same rule as fileName() in frontend/src/demo.ts."""
    kind = "xlsx" if ".xlsx?" in path else "json"
    return re.sub(r"[^A-Za-z0-9-]+", "_", path.removeprefix("/api/")) + f".{kind}"


def mark_as_demo(workbook: bytes) -> bytes:
    """A downloaded report must not pass for a real one."""
    wb = load_workbook(io.BytesIO(workbook))
    sheet = wb.create_sheet("示範說明", 0)
    sheet["A1"] = "這是線上示範的月報，全部是模擬資料，不是真實客戶資料。"
    sheet["A2"] = "電費單價尚未與台電公告原文核對。"
    wb.active = 0
    for other in wb.worksheets[1:]:
        other.sheet_view.tabSelected = False
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def snapshot(out: Path) -> None:
    api = Api("admin", PASSWORD)

    def save(path: str) -> bytes:
        body = api.call("GET", path).content
        if ".xlsx?" in path:
            body = mark_as_demo(body)
        (out / file_name(path)).write_bytes(body)
        return body

    for path in ("auth/me", "meta", "setup", "workspace", "balance", "rules", "contracts", "calendar", "automation",
                 "users", "security-log", "reports/months", "kpi", "conflicts?resolved=false", "conflicts?resolved=true"):
        save(f"/api/{path}")
    meters = api.get("/api/meters")
    save("/api/meters")
    # demo.ts filters this list the way the API does
    save("/api/exceptions?" + "&".join(f"status={s}" for s in api.get("/api/meta")["vee_statuses"]))
    for meter_id in (m["meter_id"] for m in meters):
        save(f"/api/kpi?meter_id={meter_id}")
        save(f"/api/audit?meter_id={meter_id}")
        for metric in (KW, KWH):
            save(f"/api/telemetry?meter_id={meter_id}&metric_type={metric}")
    for m in api.get("/api/reports/months"):
        save(f"/api/reports/monthly?month={m['month']}")
        save(f"/api/reports/monthly.xlsx?month={m['month']}")
    for run in api.get("/api/healthcheck/runs"):
        save(f"/api/healthcheck/runs/{run['run_id']}")
    save("/api/healthcheck/runs")  # before the samples, which a visitor creates with the button
    for days in SAMPLE_DAYS:
        body = api.call("POST", f"/api/healthcheck/runs/sample?days={days}").content
        (out / file_name(f"/api/healthcheck/runs/sample?days={days}")).write_bytes(body)
        save(f"/api/healthcheck/sample/manifest?days={days}")

    check(api)


def check(api: Api) -> None:
    """A change of the rules must not leave the demo without anything to show."""
    months = {m["month"]: m["closing"] for m in api.get("/api/reports/months")}
    problems = [name for name, ok in {
        "November is locked, December is open": months == {"2026-11": "LOCKED", "2026-12": None},
        "unresolved exceptions": api.get("/api/kpi")["unresolved_events"] > 0,
        "a main meter that does not balance": any(e["status"] == "OPEN" for g in api.get("/api/balance") for e in g["events"]),
        "late readings to compare": api.get("/api/conflicts?resolved=false")["total"] > 0,
        "a bill": bool(api.get("/api/reports/monthly?month=2026-11")["bills"]),
    }.items() if not ok]
    if problems:
        raise SystemExit(f"the demo data lacks: {'; '.join(problems)}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    out = Path(sys.argv[1]).resolve()
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    try:
        with time_machine.travel(MONTH_CLOSE), TestClient(app):  # starts the application once
            scenario()
        with time_machine.travel(TODAY):
            snapshot(out)
    finally:
        engine.dispose()
        shutil.rmtree(WORK_DIR, ignore_errors=True)
    files = list(out.iterdir())
    print(f"{len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB in {out}")


if __name__ == "__main__":
    main()
