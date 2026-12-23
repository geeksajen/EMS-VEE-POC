"""Guided setup and editing the meter master data.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest
from datetime import date

import test_import  # sets up the test database
from test_import import WINNIE, csv_of

from fastapi import HTTPException

from app.billing.api import ContractIn, save_contract
from app.models import Meter
from app.settings import DayIn, save_day
from app.setup import MeterIn, MetersIn, save_meters, setup_status, skip_step, unskip_step


class SetupTest(unittest.TestCase):
    setUp = test_import.ImportTest.setUp
    check = test_import.ImportTest.check
    load = test_import.ImportTest.load
    row = test_import.ImportTest.row

    def steps(self) -> dict[str, str]:
        self.db.expire_all()
        return {s["step"]: "done" if s["done"] else "skipped" if s["skipped"] else "open" for s in setup_status(self.db)["steps"]}

    def save(self, *rows: tuple) -> dict:
        """rows: meter_id, name, is_main, parent, rated"""
        keys = ("meter_id", "name", "is_main_meter", "parent_meter_id", "max_rated_kw")
        return save_meters(MetersIn(meters=[MeterIn(**dict(zip(keys, r))) for r in rows]), WINNIE, self.db)

    def two_meters(self, master: str | None = None):
        body = csv_of({i: 1000 + 10.0 * i for i in range(97)}, "A") + csv_of({i: 500 + 9.0 * i for i in range(97)}, "B")
        self.load(body, master)

    def test_demo_data_does_not_count(self):
        test_import.seed(self.db)
        self.db.commit()
        test_import.run_validation(self.db)
        self.db.commit()
        self.assertEqual(set(self.steps().values()), {"open"})

    def test_all_steps(self):
        self.two_meters()
        self.assertEqual(self.steps(), {"import": "done", "meters": "open", "contracts": "open", "calendar": "open"})
        s = setup_status(self.db)
        self.assertEqual((s["unplaced"], s["unrated"], s["missing_calendar_years"]), (["A", "B"], ["A", "B"], [2026]))

        r = self.save(("A", " 總錶 ", True, None, 100), ("B", "分錶", False, "A", 100))
        self.assertEqual((r["changed"], r["flagged"]), (2, 0))
        self.assertEqual((r["balance"][0]["parent_name"], r["balance"][0]["children"]), ("總錶", 1))
        self.assertEqual(self.steps()["meters"], "done")

        save_contract("A", ContractIn(plan="HV3", regular_kw=100), WINNIE, self.db)
        save_day(DayIn(day=date(2026, 1, 1), day_off=True), WINNIE, self.db)
        self.assertEqual((set(self.steps().values()), setup_status(self.db)["remaining"]), ({"done"}, 0))

    def test_skipping(self):
        self.two_meters()
        skip_step("contracts", WINNIE, self.db)
        self.assertEqual((self.steps()["contracts"], setup_status(self.db)["remaining"]), ("skipped", 2))
        unskip_step("contracts", WINNIE, self.db)
        self.assertEqual(self.steps()["contracts"], "open")
        with self.assertRaises(HTTPException):
            skip_step("import", WINNIE, self.db)

    def test_new_rating_judges_the_data_again(self):
        self.two_meters()
        r = self.save(("A", "A", True, None, 20))  # 10 kWh in 15 min = 40 kW
        self.assertEqual(r["flagged"], 96)
        self.assertIsNone(self.row(1, "A").value)
        r = self.save(("A", "A", True, None, 100))
        self.assertEqual(r["cleared"], 96)
        self.assertEqual(self.row(1, "A").value, 10)

    def test_hierarchy_is_checked_and_nothing_is_saved_halfway(self):
        self.two_meters()
        for rows in ([("A", "x", False, "B", None), ("B", "y", False, "A", None)], [("A", "x", False, "A", None)],
                     [("A", "x", False, "NOPE", None)], [("A", "x", True, None, None), ("NOPE", "y", False, None, None)]):
            with self.assertRaises(HTTPException):
                self.save(*rows)
            self.db.expire_all()
            self.assertEqual(self.db.get(Meter, "A").name, "A")
        for bad in (("A", "  ", True, None, None), ("A", "a", True, None, 0), ("A", "a", True, None, float("nan"))):
            with self.assertRaises(ValueError):
                self.save(bad)

    def test_master_file_without_a_main_meter_column(self):
        self.two_meters("meter_id,parent_meter_id,max_rated_kw\nB,A,60\nA,,100\n")
        self.assertEqual((self.db.get(Meter, "A").is_main_meter, self.db.get(Meter, "B").is_main_meter), (True, False))
        self.assertEqual(self.steps()["meters"], "done")

    def test_later_import_keeps_what_the_file_leaves_empty(self):
        self.two_meters()
        self.save(("A", "總錶", True, None, 100), ("B", "分錶", False, "A", 60))
        self.two_meters("meter_id,max_rated_kw\nA,120\nB,\n")
        a, b = self.db.get(Meter, "A"), self.db.get(Meter, "B")
        self.assertEqual((a.name, a.is_main_meter, a.max_rated_kw), ("總錶", True, 120))
        self.assertEqual((b.name, b.parent_meter_id, b.max_rated_kw), ("分錶", "A", 60))


if __name__ == "__main__":
    unittest.main()
