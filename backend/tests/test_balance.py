"""Main meter against its sub-meters on the golden record.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

import test_import  # sets up the test database
from test_import import WINNIE

from fastapi import HTTPException

from app.balance import NoteIn, add_note, revoke_note
from app.healthcheck.api import ImportRequest, create_sample_run, import_run
from app.models import Meter, TelemetryEffective, utcnow
from app.quality import MetricType, VeeStatus
from app.reports.monthly import monthly_report
from app.vee.balance import balance
from app.vee.estimation import run_auto_estimation

KWH = MetricType.KWH_IMPORT.value
FIRST = date(2026, 6, 1)  # a Monday
START = datetime(2026, 5, 31, 16, tzinfo=timezone.utc)  # its local midnight


def day(n: int) -> date:
    return FIRST + timedelta(days=n)


class BalanceTest(unittest.TestCase):
    setUp = test_import.ImportTest.setUp

    def load(self, days: int, change=lambda n, meter: 1.0, base: float = 0.05, weekend_base: float | None = None):
        """MAIN = (A + B) / (1 - base); `change` is what the meter wrongly makes of a day's consumption (None = no data)."""
        self.db.add(Meter(meter_id="MAIN", name="總錶", is_main_meter=True))
        self.db.flush()
        self.db.add_all([Meter(meter_id=m, name=m, parent_meter_id="MAIN") for m in "AB"])
        self.db.flush()
        long_ago = utcnow() - timedelta(hours=1)
        for n in range(days):
            off = day(n).weekday() >= 5
            true = {"A": 6.0 if off else 10.0 + n % 3, "B": 3.0 if off else 5.0}
            true["MAIN"] = sum(true.values()) / (1 - (weekend_base if off and weekend_base else base))
            for m, v in true.items():
                f = change(n, m)
                self.db.add_all([TelemetryEffective(
                    time=START + timedelta(days=n, minutes=15 * i), meter_id=m, metric_type=KWH,
                    value=None if f is None else v * f, updated_at=long_ago,
                    vee_status=(VeeStatus.FAILED_UNRESOLVED if f is None else VeeStatus.RAW_VALID).value,
                ) for i in range(1, 97)])
        self.db.commit()

    def group(self) -> dict:
        self.db.expire_all()
        (g,) = balance(self.db)
        return g

    def note(self, e: dict, decision: str) -> int:
        return add_note(NoteIn(parent_meter_id="MAIN", start_day=e["start_day"], end_day=e["end_day"],
                               decision=decision, comment="已現場確認"), WINNIE, self.db)["note_id"]

    def test_balanced_even_though_weekends_differ(self):
        self.load(28, weekend_base=0.15)
        g = self.group()
        self.assertEqual({d["status"] for d in g["days"]}, {"OK"})
        self.assertEqual((g["events"], g["baseline_pct"]), ([], 5.0))
        self.assertEqual(g["days"][5]["baseline_pct"], 15.0)
        self.assertEqual(len(g["days"]), 28)  # 00:00 belongs to the day before

    def test_doubled_sub_meter_is_named(self):
        self.load(30, lambda n, m: 2.0 if m == "B" and n >= 20 else 1.0)
        (e,) = self.group()["events"]
        self.assertEqual((e["start_day"], e["end_day"], e["days"], e["direction"]), (day(20), day(29), 10, "LOW"))
        self.assertEqual([(s["meter_id"], s["kind"]) for s in e["suspects"]], [("B", "FACTOR")])
        self.assertAlmostEqual(e["suspects"][0]["factor"], 2.0, 1)

    def test_error_over_half_of_the_weekends(self):
        """Few weekends at the start of the data: the working days tell which of them are sound."""
        self.load(28, lambda n, m: 2.0 if m == "B" and n >= 15 else 1.0, weekend_base=0.12)
        self.assertEqual([(e["start_day"], e["end_day"]) for e in self.group()["events"]], [(day(15), day(27))])

    def test_a_lasting_error_does_not_become_the_usual_level(self):
        self.load(90, lambda n, m: 2.0 if m == "B" and n >= 20 else 1.0)
        self.assertEqual(sum(d["status"] == "OPEN" for d in self.group()["days"]), 70)

    def test_stopped_sub_meter_and_wrong_main_meter(self):
        self.load(30, lambda n, m: 0.0 if m == "B" and n in (15, 16) else 0.5 if m == "MAIN" and n >= 22 else 1.0)
        stopped, main = self.group()["events"]
        self.assertEqual((stopped["direction"], stopped["suspects"][0]["meter_id"], stopped["suspects"][0]["kind"]), ("HIGH", "B", "STOPPED"))
        self.assertEqual((main["direction"], main["suspects"][0]["meter_id"]), ("LOW", "MAIN"))
        self.assertAlmostEqual(main["suspects"][0]["factor"], 0.5, 1)

    def test_main_meter_standing_still(self):
        self.load(20, lambda n, m: 0.0 if m == "MAIN" and n == 15 else 1.0)
        (e,) = self.group()["events"]
        self.assertIsNone(e["unmetered_pct"])
        self.assertEqual((e["suspects"][0]["meter_id"], e["suspects"][0]["kind"]), ("MAIN", "STOPPED"))

    def test_sub_meters_above_the_main_meter_from_the_start(self):
        self.load(20, base=-0.2)
        (e,) = self.group()["events"]
        self.assertEqual((e["days"], e["suspects"]), (20, []))
        self.note(e, "NEW_BASELINE")  # e.g. solar behind the main meter
        self.assertEqual(self.group()["events"], [])

    def test_outage_is_not_an_imbalance(self):
        self.load(20, lambda n, m: None if m == "B" and n in (10, 11) else 1.0)
        g = self.group()
        self.assertEqual(g["events"], [])
        self.assertEqual((g["days"][10]["status"], g["days"][10]["insufficient"]), ("INSUFFICIENT", ["B"]))

    def test_sub_meter_without_any_energy_is_reported(self):
        self.load(5, lambda n, m: None if m == "B" else 1.0)
        self.assertEqual(self.group()["no_data"], ["B"])

    def test_explained_until_the_data_changes(self):
        self.load(30, lambda n, m: 2.0 if m == "B" and n >= 25 else 1.0)
        (e,) = self.group()["events"]
        self.assertEqual(monthly_report(self.db, FIRST)["imbalanced_days"], 5)
        self.note(e, "EXPLAINED")
        (e,) = self.group()["events"]
        self.assertEqual(e["status"], "EXPLAINED")
        self.assertEqual(monthly_report(self.db, FIRST)["imbalanced_days"], 0)
        with self.assertRaises(HTTPException):  # nothing open any more
            self.note(e, "EXPLAINED")
        row = self.db.get(TelemetryEffective, (START + timedelta(days=27, hours=3), "A", KWH))
        row.value, row.updated_at = row.value + 1, utcnow()
        self.db.commit()
        self.assertEqual([(e["status"], e["days"]) for e in self.group()["events"]],
                         [("EXPLAINED", 2), ("OPEN", 1), ("EXPLAINED", 2)])

    def test_new_baseline_and_revoking_it(self):
        self.load(40, lambda n, m: 1.2 if m == "MAIN" and n >= 20 else 1.0)
        (e,) = self.group()["events"]
        note = self.note(e, "NEW_BASELINE")
        g = self.group()
        self.assertEqual(g["events"], [])
        self.assertAlmostEqual(g["baseline_pct"], 100 * (1 - 0.95 / 1.2), 1)
        revoke_note(note, WINNIE, self.db)
        g = self.group()
        self.assertEqual((len(g["events"]), g["notes"][0]["revoked_by"]), (1, "winnie"))
        with self.assertRaises(HTTPException):
            revoke_note(note, WINNIE, self.db)

    def test_comment_is_required(self):
        with self.assertRaises(ValueError):
            NoteIn(parent_meter_id="MAIN", start_day=FIRST, end_day=FIRST, decision="EXPLAINED", comment="  ok ")

    def test_sample_data_leads_to_the_wrong_ct_ratio(self):
        run = create_sample_run(days=30, seed=7, db=self.db)
        import_run(run["run_id"], ImportRequest(), WINNIE, self.db)
        events = [e for g in balance(self.db) for e in g["events"]]
        self.assertTrue(events)
        self.assertEqual({e["suspects"][0]["meter_id"] for e in events}, {"HVAC-2"})
        run_auto_estimation(self.db)  # more days can be compared, also weekends: still one single event
        (e,) = [e for g in balance(self.db) for e in g["events"]]
        self.assertEqual([s["meter_id"] for s in e["suspects"]], ["HVAC-2"])


if __name__ == "__main__":
    unittest.main()
