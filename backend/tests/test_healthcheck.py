"""Health check: the sample generator's injected problems must all be found,
and the CSV parser must cope with common export variants.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.healthcheck.analyze import analyze  # noqa: E402
from app.healthcheck.parser import ImportIssues, parse_meters, parse_readings  # noqa: E402
from app.healthcheck.sample import generate  # noqa: E402


class SampleDetectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        readings, meters_csv, cls.injections = generate(days=30, seed=7)
        parsed = parse_readings(readings)
        cls.r = analyze(parsed, parse_meters(meters_csv, parsed.issues))
        cls.series = {(s["meter_id"], s["metric_type"]): s for s in cls.r["series"]}

    def events(self, meter, metric=None):
        return [e for e in self.r["events"] if e["meter_id"] == meter and (metric is None or e["metric_type"] == metric)]

    def test_grades(self):
        grade = {m["meter_id"]: m["grade"] for m in self.r["meters"]}
        self.assertEqual({k for k, v in grade.items() if v == "BAD"}, {"HVAC-2", "PLUG-1", "PUMP-1"})
        self.assertEqual({k for k, v in grade.items() if v == "GOOD"}, {"FAN-1", "EV-1"})

    def test_no_false_gap_at_period_start(self):
        for key in (("FAN-1", "kW_demand"), ("EV-1", "kWh_import"), ("ELEV-1", "kW_demand")):
            self.assertEqual(self.series[key]["received_pct"], 100.0, key)

    def test_register_overflow_vs_meter_exchange(self):
        (elev,) = [e for e in self.events("ELEV-1", "kWh_import") if "NEGATIVE_DELTA" in e["anomalies"]]
        self.assertIn("溢位", elev["hint"])
        (hvac,) = [e for e in self.events("HVAC-1", "kWh_import") if "NEGATIVE_DELTA" in e["anomalies"]]
        self.assertIn("換表", hvac["hint"])

    def test_ct_ratio_step_and_balance(self):
        steps = [s for s in self.r["step_changes"] if s["meter_id"] == "HVAC-2"]
        self.assertEqual(len(steps), 2)
        self.assertTrue(all(1.9 <= s["ratio"] <= 2.1 for s in steps))
        (bal,) = self.r["balance"]
        self.assertGreaterEqual(bal["flagged_days"], 4)
        flagged = [d["date"] for d in bal["days"] if d["flagged"]]
        self.assertTrue(all(d >= steps[0]["date"][:8] for d in flagged))  # only after the CT change

    def test_unit_error_hint(self):
        (ev,) = [e for e in self.events("PUMP-1", "kWh_import") if "OUT_OF_RANGE" in e["anomalies"]]
        self.assertIn("單位錯誤", ev["hint"])

    def test_flatlines_and_outage(self):
        self.assertEqual(len([e for e in self.events("LIGHT-1", "kW_demand") if "FLATLINE" in e["anomalies"]]), 2)
        outage = [e for e in self.events("MAIN-A") if "SPIKE" in e["anomalies"]]
        self.assertEqual(len(outage), 2)
        self.assertTrue(all("斷線 3 小時" in e["hint"] for e in outage))
        self.assertEqual(self.series[("PLUG-1", "kW_demand")]["longest_gap_intervals"], 240)

    def test_import_issues(self):
        counts = {c["code"]: c["count"] for c in self.r["import_issues"]["counts"]}
        self.assertEqual(counts["NOT_NUMERIC"], 6)
        self.assertEqual(counts["EMPTY_VALUE"], 4)
        self.assertEqual(counts["BAD_TIMESTAMP"], 2)
        self.assertEqual(counts["OFF_GRID"], 5)
        self.assertEqual(counts["DUPLICATE_CONFLICT"], 15)
        self.assertGreater(counts["DUPLICATE_SAME"], 0)
        self.assertGreater(counts["CLOCK_DRIFT_SNAPPED"], 0)
        rejected_hints = [e for e in self.events("MAIN-A", "kW_demand") if e["hint"] and "拒收" in e["hint"]]
        self.assertGreater(len(rejected_hints), 0)


class ParserVariantsTest(unittest.TestCase):
    def test_aliases_offsets_and_bad_rows(self):
        csv_text = (
            "﻿Time,Meter,Metric,Reading\n"
            "2026-01-01T00:00:00Z,M1,kWh,100.0\n"
            "2026/01/01 08:15,M1,kwh,101.5\n"          # naive -> +08:00 -> 00:15Z
            "2026-01-01T00:31:00Z,M1,kWh,102\n"        # 1 min drift -> snapped to 00:30
            "2026-01-01T00:45:00Z,M1,kWh,1,234.5\n"    # extra column from an unquoted thousands separator
            "2026-01-01T00:45:00Z,M1,gas,5\n"
        )
        p = parse_readings(csv_text)
        counts = dict(p.issues.counts)
        self.assertEqual(counts.get("UNKNOWN_METRIC"), 1)
        self.assertEqual(counts.get("CLOCK_DRIFT_SNAPPED"), 1)
        times = sorted(p.series[("M1", "kWh_import")])
        self.assertEqual([t.strftime("%H:%M") for t in times], ["00:00", "00:15", "00:30", "00:45"])

    def test_missing_header_reported(self):
        p = parse_readings("a,b,c\n1,2,3\n")
        self.assertIn("BAD_HEADER", p.issues.counts)
        self.assertTrue(analyze(p, {})["empty"])

    def test_meters_without_rating_skip_range_checks(self):
        issues = ImportIssues()
        meters = parse_meters("meter_id,name\nM1,Test\n", issues)
        self.assertIsNone(meters["M1"].max_rated_kw)


if __name__ == "__main__":
    unittest.main()
