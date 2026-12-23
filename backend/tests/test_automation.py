"""Automatic import from a folder, and the mail about it.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import test_import  # sets up the test database
from test_import import HEADER, KW, WINNIE, at, csv_of
from test_excel import saved

from fastapi import HTTPException
from openpyxl import Workbook
from pydantic import ValidationError
from sqlalchemy import func, select

from app import config
from app.automation import mail
from app.automation.alerts import settings
from app.automation.api import AutomationIn, save, status, test_mail as send_test_mail
from app.automation.watcher import Watcher
from app.healthcheck.api import ImportRequest, RunRequest, create_run, import_run
from app.healthcheck.columns import inspect_csv
from app.models import Alert, AutoImportFile, DataImport, Meter, TelemetryRaw, User

ADMIN = User(username="winnie", role="admin")
NOW = at(100) + timedelta(hours=1)  # soon after the last reading


class AutomationTest(unittest.TestCase):
    load = test_import.ImportTest.load
    check = test_import.ImportTest.check

    def setUp(self):
        test_import.ImportTest.setUp(self)
        self.folder = Path(tempfile.mkdtemp(prefix="ems-inbox-"))
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.sent: list[tuple[list[str], str, str]] = []
        for target, name, value in [
            (config, "IMPORT_DIR", self.folder), (config, "SMTP_HOST", "smtp.test"), (config, "MAIL_FROM", "ems@example.com"),
            (mail, "send", lambda to, subject, body: self.sent.append((to, subject, body))),
        ]:
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.watcher = Watcher()
        self.configure()

    def configure(self, **kw):
        base = dict(enabled=True, outage_hours=36, mail_every_hours=0, recipients=["ops@example.com"], site_url="https://ems.example.com")
        save(AutomationIn(**{**base, **kw}), ADMIN, self.db)

    def drop(self, name: str, content: str | bytes) -> Path:
        path = self.folder / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        return path

    def ticks(self, now: datetime = NOW, n: int = 2):
        for _ in range(n):
            self.watcher.tick(now)
        self.db.rollback()
        self.db.expire_all()

    def files(self) -> list[tuple[str, bool, str]]:
        return [(f.name, f.ok, f.message) for f in self.db.scalars(select(AutoImportFile).order_by(AutoImportFile.file_id))]

    def names(self, sub: str) -> list[str]:
        return sorted(p.name.split("_", 1)[1] for p in (self.folder / sub).iterdir())

    def raw(self) -> int:
        return self.db.scalar(select(func.count()).select_from(TelemetryRaw))

    def first_import(self):
        self.load(csv_of({i: 100.0 + i for i in range(50)}))

    def test_new_file_is_imported_and_moved(self):
        self.first_import()
        self.drop("b.csv", HEADER + csv_of({i: 100.0 + i for i in range(50, 101)}))
        self.ticks(n=1)
        self.assertEqual(self.files(), [])  # may still be being copied
        self.ticks(n=1)
        self.assertEqual([(n, ok) for n, ok, _ in self.files()], [("b.csv", True)])
        self.assertEqual((self.raw(), self.names("done"), self.names("failed")), (101, ["b.csv"], []))
        last = self.db.scalars(select(DataImport).order_by(DataImport.created_at.desc())).first()
        self.assertEqual((last.actor_id, last.source_name), ("system:auto-import", "b.csv"))
        self.assertEqual(self.sent, [])  # nothing is wrong

        self.drop("b.csv", HEADER + csv_of({i: 100.0 + i for i in range(50, 101)}))
        self.ticks()
        self.assertEqual((self.raw(), self.names("done")), (101, ["b.csv", "b.csv"]))
        self.assertIn("沒有新的讀值", self.files()[-1][2])

    def test_growing_file_waits(self):
        self.first_import()
        path = self.drop("a.csv", HEADER)
        for i in range(50, 53):
            path.write_text(path.read_text() + csv_of({i: 100.0 + i}))
            self.ticks(n=1)
            self.assertEqual(self.files(), [])
        self.ticks(n=1)
        self.assertEqual(self.raw(), 53)

    def test_nothing_happens_while_switched_off(self):
        self.first_import()
        self.configure(enabled=False)
        self.drop("a.csv", HEADER + csv_of({60: 160.0}))
        self.ticks(NOW + timedelta(days=30))
        self.assertEqual((self.files(), self.sent, list(self.db.scalars(select(Alert)))), ([], [], []))

    def test_demo_data_is_never_replaced_unattended(self):
        test_import.seed(self.db)
        self.db.commit()
        self.drop("a.csv", HEADER + csv_of({1: 101.0}))
        self.ticks()
        self.assertIn("模擬資料", self.files()[0][2])
        self.assertEqual((self.names("failed"), self.db.scalar(select(func.count()).select_from(Meter))), (["a.csv"], 3))

    def test_unknown_columns_are_refused_until_a_person_imported_them(self):
        self.first_import()

        def wide(first: int, last: int) -> str:
            # local time without an offset, in UTC+9
            return "時間,M7\n" + "".join(f"{at(i) + timedelta(hours=9):%Y/%m/%d %H:%M},{(i * 7) % 11}\n" for i in range(first, last))

        self.drop("w.csv", wide(0, 20))
        self.ticks()
        self.assertEqual([(ok, "欄位" in m) for _, ok, m in self.files()], [(False, True)])
        self.assertIn("w.csv", self.sent[0][2])

        mapping = inspect_csv(wide(0, 20))["mapping"]
        mapping.columns[1].use = "kw"
        run = create_run(RunRequest(readings_csv=wide(0, 20), mapping=mapping, tz_offset_minutes=540), self.db)
        import_run(run["run_id"], ImportRequest(), WINNIE, self.db)
        self.drop("w2.csv", wide(20, 40).encode("cp950"))
        self.ticks()
        self.assertTrue(self.files()[-1][1], self.files())
        times = list(self.db.scalars(select(TelemetryRaw.time).where(TelemetryRaw.meter_id == "M7").order_by(TelemetryRaw.time)))
        self.assertEqual(times, [at(i) for i in range(40)])  # the time zone chosen then is used again

        self.drop("bare.csv", "\n".join(wide(40, 45).split("\n")[1:]))
        self.ticks()
        self.assertIn("沒有欄位名稱", self.files()[-1][2])

    def test_every_sheet_or_none(self):
        self.first_import()

        def book(*sheets: list[list]) -> bytes:
            b = Workbook()
            b.active.append(["說明"])
            for rows in sheets:
                ws = b.create_sheet()
                for r in rows:
                    ws.append(r)
            return saved(b)

        def rows(first: int, last: int, header=("timestamp", "meter_id", "metric_type", "value")):
            return [list(header)] + [[(at(i) + timedelta(hours=8)).replace(tzinfo=None), "M1", "kWh", 100.0 + i] for i in range(first, last)]

        self.drop("x.xlsx", book(rows(50, 60), rows(60, 70, ("時間", "電錶", "種類", "數"))))
        self.ticks()
        self.assertEqual((self.files()[-1][1], self.raw()), (False, 50))
        self.drop("y.xlsx", book(rows(50, 60), rows(60, 70)))
        self.ticks()
        self.assertEqual((self.files()[-1][1], self.raw()), (True, 70))

    def test_mail_about_new_anomalies(self):
        self.first_import()
        body = csv_of({i: 100.0 + i for i in range(50, 101) if not 60 <= i < 70}) + csv_of({80: 1.0}, "NEW") + f"{at(90).isoformat()},M1,kWh,壞\n"
        self.drop("late.csv", HEADER + body)
        self.ticks()
        self.assertEqual(len(self.sent), 1)
        to, subject, text = self.sent[0]
        self.assertEqual((to, subject), (["ops@example.com"], "[EMS] 1 次匯入有新異常"))
        for part in ("late.csv", "M1：kWh 斷線恢復脈衝尖峰 1 個區間、kWh 缺值 / 通訊中斷 10 個區間", "數值不是數字：1 筆", "新增了 1 顆電錶", "https://ems.example.com"):
            self.assertIn(part, text)
        self.ticks()
        self.assertEqual(len(self.sent), 1)  # told once

    def test_mails_are_bundled(self):
        self.first_import()
        self.configure(mail_every_hours=4)
        for k in range(3):
            self.drop(f"{k}.csv", "nothing")
            self.ticks(NOW + timedelta(minutes=10 * k))
        self.assertEqual([s for _, s, _ in self.sent], ["[EMS] 1 個檔案無法匯入"])
        self.ticks(NOW + timedelta(hours=5))
        self.assertEqual([s for _, s, _ in self.sent][1:], ["[EMS] 2 個檔案無法匯入"])

    def test_outage_is_told_once_and_so_is_its_end(self):
        self.load(csv_of({i: 100.0 + i for i in range(50)}) + csv_of({i: 5.0 + i % 3 for i in range(50)}, "M2", "kW"))
        self.ticks(at(49) + timedelta(hours=35))
        self.assertEqual(self.sent, [])
        late = at(49) + timedelta(hours=37)
        self.ticks(late)
        self.ticks(late + timedelta(hours=1))
        self.assertEqual([s for _, s, _ in self.sent], ["[EMS] 2 顆電錶沒有新資料"])
        self.assertIn("所有電錶都沒有新資料", self.sent[0][2])
        self.assertIn("M2 kW：最後一筆是 2026-01-05 20:15", self.sent[0][2])

        self.drop("m1.csv", HEADER + csv_of({i: 100.0 + i for i in range(50, 200)}))
        self.ticks(late + timedelta(hours=2))
        self.assertEqual(self.sent[-1][1], "[EMS] 1 顆電錶已恢復")
        still_open = list(self.db.scalars(select(Alert.subject).where(Alert.kind == "OUTAGE", Alert.ended_at.is_(None))))
        self.assertEqual(still_open, ["M2|" + KW])

    def test_short_outage_nobody_heard_of(self):
        self.first_import()
        self.configure(recipients=[])
        self.ticks(at(49) + timedelta(hours=40))
        self.drop("a.csv", HEADER + csv_of({i: 100.0 + i for i in range(50, 200)}))
        self.ticks(at(49) + timedelta(hours=41))
        self.configure()
        self.ticks(at(49) + timedelta(hours=42))
        self.assertEqual([(a.kind, a.ended_at is None) for a in self.db.scalars(select(Alert))], [("OUTAGE", False)])
        self.assertEqual(self.sent, [])

    def test_failed_mail_is_kept_and_tried_again_later(self):
        self.first_import()
        self.drop("bad.csv", "nothing")
        with mock.patch.object(mail, "send", side_effect=mail.MailError("連不上")) as send:
            self.ticks(n=5)
            self.assertEqual(send.call_count, 1)
        self.assertEqual(status(ADMIN, self.db)["mail_error"], "連不上")
        self.ticks(NOW + timedelta(minutes=16))
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(status(ADMIN, self.db)["mail_error"])

    def test_file_that_cannot_be_moved_is_not_repeated(self):
        self.first_import()
        self.drop("a.csv", HEADER + csv_of({50: 150.0}))
        with mock.patch("app.automation.watcher.shutil.move", side_effect=PermissionError("in use")):
            self.ticks(n=5)
        self.assertEqual(len(self.files()), 1)

    def test_locked_file_gets_several_chances(self):
        self.first_import()
        self.drop("a.csv", HEADER + csv_of({50: 150.0}))
        real = Path.read_bytes
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("in use")):
            self.ticks(n=3)
        self.assertEqual(self.files(), [])
        self.assertIs(Path.read_bytes, real)
        self.ticks(n=1)
        self.assertEqual(self.raw(), 51)

    def test_other_files_are_left_alone(self):
        self.first_import()
        for name in ("readme.pdf", ".hidden.csv", "~$open.xlsx"):
            self.drop(name, "x")
        outside = self.drop("notes.md", "x")
        os.symlink(outside, self.folder / "link.csv")
        self.ticks()
        s = status(ADMIN, self.db)
        self.assertEqual((s["files"], s["waiting"], s["ignored"]), ([], [], ["notes.md", "readme.pdf"]))

    def test_settings(self):
        for bad in ({"recipients": ["no address"]}, {"recipients": ["a@b.c\nBcc: x@y.z"]}, {"outage_hours": 0}, {"site_url": "javascript:x"}):
            with self.assertRaises(ValidationError):
                self.configure(**bad)
        viewer = status(User(username="v", role="viewer"), self.db)
        self.assertEqual((viewer["recipients"], viewer["recipient_count"]), ([], 1))
        with mock.patch.object(config, "IMPORT_DIR", Path("/proc/nowhere")), self.assertRaises(HTTPException) as e:
            self.configure()
        self.assertEqual(e.exception.status_code, 422)
        self.assertEqual(send_test_mail(ADMIN, self.db)["sent"], ["ops@example.com"])
        self.assertEqual(settings(self.db).outage_hours, 36)


class MailTest(unittest.TestCase):
    def test_modes(self):
        def run(security: str, user: str = "u"):
            with mock.patch.multiple(config, SMTP_HOST="h", SMTP_PORT=1, SMTP_SECURITY=security, SMTP_USER=user, SMTP_PASSWORD="p", MAIL_FROM="f@x.y"), \
                    mock.patch("smtplib.SMTP") as plain, mock.patch("smtplib.SMTP_SSL") as over_tls:
                for c in (plain, over_tls):
                    c.return_value.__enter__.return_value.send_message.return_value = {}
                self.assertIsNone(mail.send(["a@x.y", "b@x.y"], "主旨", "內容"))
                used = over_tls if over_tls.called else plain
                calls = [c[0] for c in used.return_value.__enter__.return_value.method_calls]
                return used is over_tls, calls

        self.assertEqual(run("starttls"), (False, ["starttls", "login", "send_message"]))
        self.assertEqual(run("ssl"), (True, ["login", "send_message"]))
        self.assertEqual(run("none", ""), (False, ["send_message"]))

    def test_unreachable_server(self):
        with mock.patch.multiple(config, SMTP_HOST="127.0.0.1", SMTP_PORT=1, MAIL_FROM="f@x.y"), self.assertRaises(mail.MailError):
            mail.send(["a@x.y"], "s", "b")
        with mock.patch.object(config, "SMTP_HOST", ""), self.assertRaises(mail.MailError):
            mail.send(["a@x.y"], "s", "b")


if __name__ == "__main__":
    unittest.main()
