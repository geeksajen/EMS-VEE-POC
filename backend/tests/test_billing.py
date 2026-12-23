"""Estimate of the electricity bill.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import io
import unittest
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import test_import  # sets up the test database
from test_import import WINNIE

from fastapi.encoders import jsonable_encoder
from openpyxl import load_workbook

from app.billing.api import ContractIn, delete_contract, list_contracts, save_contract
from app.billing.bill import Contract, Usage, bills, price
from app.billing.tariffs import HV2, HV3, OFF, PEAK, SAT, SEMI, TARIFFS, band
from app.models import Meter, TelemetryEffective
from app.quality import MetricType, VeeStatus
from app.reports.excel import workbook
from app.reports.monthly import monthly_report

T = TARIFFS[0]


class TariffTest(unittest.TestCase):
    def hours(self, plan: str, day: date) -> dict[str, int]:
        return dict(Counter(band(plan, day, h) for h in range(24)))

    def test_bands(self):
        summer, winter = date(2026, 7, 1), date(2026, 12, 1)  # Wednesday, Tuesday
        self.assertEqual(self.hours(HV3, summer), {OFF: 9, SEMI: 9, PEAK: 6})
        self.assertEqual(self.hours(HV3, winter), {OFF: 9, SEMI: 15})
        self.assertEqual(self.hours(HV2, summer), {OFF: 9, PEAK: 15})
        self.assertEqual(self.hours(HV2, winter), {OFF: 9, PEAK: 15})
        self.assertEqual([band(HV3, summer, h) for h in (8, 9, 15, 16, 21, 22, 23)], [OFF, SEMI, SEMI, PEAK, PEAK, SEMI, SEMI])
        self.assertEqual([band(HV3, winter, h) for h in (5, 6, 10, 11, 13, 14, 23)], [OFF, SEMI, SEMI, OFF, OFF, SEMI, SEMI])
        for plan in (HV2, HV3):
            self.assertEqual(self.hours(plan, date(2026, 7, 4)), {OFF: 9, SAT: 15})
            self.assertEqual(self.hours(plan, date(2026, 7, 5)), {OFF: 24})       # Sunday
            self.assertEqual(self.hours(plan, date(2026, 9, 25)), {OFF: 24})      # Mid-Autumn Festival
        self.assertNotEqual(self.hours(HV3, date(2026, 10, 9)), {OFF: 24})        # substitute holiday: no off-peak day

    def test_season_limits(self):
        self.assertEqual([band(HV3, d, 17) for d in (date(2026, 5, 15), date(2026, 5, 18), date(2026, 10, 15), date(2026, 10, 16))],
                         [SEMI, PEAK, PEAK, SEMI])

    def test_published_example(self):
        """300 kW plant in August, yenprotek.com/km-factory-electricity-bill: NT$ 441,828."""
        r = price(Contract(HV3, 300, power_factor=85),
                  [Usage(True, kwh=Counter({PEAK: 12_000, SEMI: 30_000, SAT: 6_000, OFF: 22_000}), kw={PEAK: 336})], T)
        self.assertEqual((r["basic"], r["energy"]), (67_080, 359_440))
        self.assertAlmostEqual(r["over"], 17_440.8, 1)  # 30 kW x 2 and 6 kW x 3
        self.assertAlmostEqual(r["power_factor_amount"], -2_132.6, 1)
        self.assertEqual(r["total"], 441_828)

    def over(self, c: Contract, kw: dict, summer: bool = True) -> list[tuple]:
        return [(x["quantity"], x["rate"]) for x in price(c, [Usage(summer, kw=kw)], T)["lines"] if x["kind"] == "OVER"]

    def test_demand_over_the_contract_counts_once(self):
        c = Contract(HV3, 100)
        self.assertEqual(self.over(c, {PEAK: 105, SEMI: 105, OFF: 104}), [(5, 447.2)])
        # 5 kW already counted in the peak band; of the other 10, 5 are still within 10 %
        self.assertEqual(self.over(c, {PEAK: 105, SEMI: 115}), [(5, 447.2), (5, 333.8), (5, 500.7)])
        self.assertEqual(self.over(c, {PEAK: 100, SEMI: 99}), [])

    def test_further_contracts_cover_the_cheaper_bands(self):
        c = Contract(HV3, 100, semi_kw=20, sat_kw=50, offpeak_kw=30)
        self.assertEqual(self.over(c, {PEAK: 100, SEMI: 120, SAT: 170, OFF: 200}), [])
        lines = {x["label"]: x["quantity"] for x in price(c, [Usage(True)], T)["lines"]}
        self.assertEqual(lines, {"經常契約": 100, "半尖峰契約": 20, "週六半尖峰與離峰契約": 20})  # 80 - 120 / 2
        two = Contract(HV2, 100, semi_kw=20)
        self.assertEqual(self.over(two, {PEAK: 120}, summer=False), [])
        self.assertEqual(self.over(two, {PEAK: 105}), [(5, 447.2)])  # that contract does not cover the summer peak

    def test_power_factor(self):
        def adjustment(pf):
            return price(Contract(HV3, 100, power_factor=pf), [Usage(True)], T)["power_factor_amount"]
        self.assertEqual([adjustment(pf) for pf in (None, 80, 70, 95, 100)], [0, 0, 223.6, -335.4, -335.4])


class BillTest(unittest.TestCase):
    setUp = test_import.ImportTest.setUp

    def load(self, first: date, days: int, kw: float = 100.0, with_kw: bool = True):
        self.db.add(Meter(meter_id="MAIN", name="總錶", is_main_meter=True))
        self.db.flush()
        self.db.add(Meter(meter_id="SUB", name="分錶", parent_meter_id="MAIN"))
        self.db.flush()
        start = datetime(first.year, first.month, first.day, tzinfo=timezone(timedelta(hours=8)))
        metrics = [(MetricType.KWH_IMPORT.value, kw / 4)] + [(MetricType.KW_DEMAND.value, kw)] * with_kw
        self.db.add_all([TelemetryEffective(time=start + timedelta(minutes=15 * i), meter_id=m, metric_type=k, value=v,
                                            vee_status=VeeStatus.RAW_VALID.value)
                         for m in ("MAIN", "SUB") for k, v in metrics for i in range(1, 96 * days + 1)])
        self.db.commit()

    def contract(self, **kw):
        save_contract("MAIN", ContractIn(**{"plan": "HV3", "regular_kw": 100, **kw}), WINNIE, self.db)

    def test_month_with_an_assumed_contract(self):
        self.load(date(2026, 12, 1), 31)
        (b,) = bills(self.db, date(2026, 12, 1), date(2027, 1, 1))
        self.assertTrue(b["assumed"])
        self.assertEqual((b["regular_kw"], b["peak_kw"], b["over"], b["kwh"]), (100, 100, 0, 74_400))
        got = {x["label"]: x["quantity"] for x in b["lines"]}
        # 22 working days (12/25 is off-peak), 4 Saturdays, 4 Sundays and 12/25
        self.assertEqual(got, {"經常契約": 100, "半尖峰": 22 * 1500, "週六半尖峰": 4 * 1500, "離峰": 26 * 900 + 5 * 2400})
        self.assertEqual(b["total"], round(16_690 + 33_000 * 5.47 + 6_000 * 2.41 + 35_400 * 2.32))
        self.assertGreater(b["other_total"], b["total"])

    def test_month_with_both_seasons(self):
        self.load(date(2026, 10, 1), 31, kw=120)
        self.contract()
        (b,) = bills(self.db, date(2026, 10, 1), date(2026, 11, 1))
        basic = {x["season"]: x["amount"] for x in b["lines"] if x["kind"] == "BASIC"}
        self.assertEqual(basic, {"夏月": round(22_360 * 15 / 31, 1), "非夏月": round(16_690 * 16 / 31, 1)})
        self.assertAlmostEqual(b["over"], 50 * 223.6 * 15 / 31 + 50 * 166.9 * 16 / 31, 0)  # 10 kW x 2 + 10 kW x 3
        self.assertEqual(b["kwh"], 31 * 24 * 120)

    def test_demand_falls_back_to_the_energy(self):
        self.load(date(2026, 12, 1), 2, kw=80, with_kw=False)
        (b,) = bills(self.db, date(2026, 12, 1), date(2027, 1, 1))
        self.assertEqual(b["peak_kw"], 80)
        self.assertTrue(any("6.4%" in n for n in b["notes"]))

    def test_coefficient_changes_only_the_energy(self):
        self.load(date(2026, 12, 1), 31)
        self.contract()
        (a,) = bills(self.db, date(2026, 12, 1), date(2027, 1, 1))
        self.contract(coefficient=0.9)
        (b,) = bills(self.db, date(2026, 12, 1), date(2027, 1, 1))
        self.assertEqual(a["basic"], b["basic"])
        self.assertAlmostEqual(b["energy"], 0.9 * a["energy"], 0)

    def test_report_and_excel(self):
        self.load(date(2026, 11, 1), 30)
        self.contract()
        r = monthly_report(self.db, date(2026, 11, 1))
        jsonable_encoder(r)  # has to fit into the snapshot of a closed month
        rows = [[c.value for c in row] for row in load_workbook(io.BytesIO(workbook(r)))["電費試算"]]
        self.assertIn(r["bills"][0]["total"], [row[5] for row in rows if row[0] == "合計"])

    def test_contract_settings(self):
        self.load(date(2026, 12, 1), 1)
        self.contract(power_factor=90)
        (m,) = list_contracts(self.db)["meters"]  # sub-meters have no Taipower contract
        self.assertEqual(m["contract"]["power_factor"], 90)
        delete_contract("MAIN", WINNIE, self.db)
        self.assertIsNone(list_contracts(self.db)["meters"][0]["contract"])
        for bad in ({"regular_kw": 0}, {"regular_kw": float("nan")}, {"power_factor": 0}, {"coefficient": 9}, {"semi_kw": -1}):
            with self.assertRaises(ValueError):
                ContractIn(**{"plan": "HV3", "regular_kw": 100, **bad})


if __name__ == "__main__":
    unittest.main()
