"""Late data that disagrees with existing values: found, listed, decided once.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest

import test_import  # sets up the test database
from test_import import KW, KWH, WINNIE, at, csv_of

from fastapi import HTTPException
from sqlalchemy import select

from app.api import workspace
from app.conflicts import ResolveRequest, list_conflicts, resolve
from app.models import BackfillConflict, TelemetryAuditLog
from app.quality import EditAction, MetricType, Quality, VeeStatus
from app.schemas import EditRequest
from app.vee.editing import apply_edit


class ConflictTest(unittest.TestCase):
    # as attributes, so that ImportTest is not collected a second time here
    setUp, check = test_import.ImportTest.setUp, test_import.ImportTest.check
    load, row = test_import.ImportTest.load, test_import.ImportTest.row

    def open(self):
        return list_conflicts(resolved=False, limit=5000, db=self.db).items

    def decide(self, decision: str, items=None):
        ids = [c.conflict_id for c in (items or self.open())]
        return resolve(ResolveRequest(conflict_ids=ids, decision=decision, comment="checked"), WINNIE, self.db)

    def kw(self, points: dict[int, float]) -> dict:
        return self.load(csv_of(points, metric="kW"))

    def setup_kw_conflict(self):
        self.kw({i: 50.0 + i for i in range(10)})
        self.assertEqual(self.kw({4: 99.0})["conflicts"], 1)

    def test_both_values_are_listed(self):
        self.setup_kw_conflict()
        (c,) = self.open()
        self.assertEqual((c.time, c.current_value, c.incoming_value, c.source_name), (at(4), 54.0, 99.0, "t.csv"))
        self.assertEqual(workspace(self.db)["open_conflicts"], 1)

    def test_adopt_writes_the_value_with_audit(self):
        self.setup_kw_conflict()
        self.decide("ADOPT")
        r = self.row(4, metric=KW)
        self.assertEqual((r.value, r.vee_status, r.version), (99.0, VeeStatus.RAW_VALID.value, 2))
        a = self.db.scalars(select(TelemetryAuditLog)).one()
        self.assertEqual((a.actor_id, a.old_value, a.new_value, a.reason_code), ("winnie", 54.0, 99.0, "BACKFILL_ADOPTED"))
        self.assertEqual(self.open(), [])

    def test_keep_changes_nothing_and_is_not_asked_again(self):
        self.setup_kw_conflict()
        self.decide("KEEP")
        self.assertEqual(self.row(4, metric=KW).value, 54.0)
        self.assertEqual(self.kw({4: 99.0})["conflicts"], 0)
        self.assertEqual(self.kw({i: 50.0 + i for i in range(10, 15)})["conflicts"], 0)
        (done,) = list_conflicts(resolved=True, limit=10, db=self.db).items
        self.assertEqual((done.status.value, done.resolved_by, done.comment), ("KEPT", "winnie", "checked"))
        self.assertEqual(self.kw({4: 77.0})["conflicts"], 1)  # a different reading is a new question

    def test_newer_reading_supersedes_an_open_conflict(self):
        self.setup_kw_conflict()
        stale = self.open()
        self.kw({4: 77.0})
        self.assertEqual([c.incoming_value for c in self.open()], [77.0])
        with self.assertRaises(HTTPException) as e:
            self.decide("ADOPT", stale)
        self.assertEqual(e.exception.status_code, 409)
        self.kw({4: 54.0})  # the source took its correction back
        self.assertEqual(self.open(), [])

    def test_register_correction_raises_both_neighbouring_deltas(self):
        self.load(csv_of({i: 100.0 + i for i in range(10)}))
        self.assertEqual(self.load(csv_of({4: 104.4}))["conflicts"], 2)
        self.assertEqual([(c.time, c.incoming_value) for c in self.open()], [(at(4), 1.4), (at(5), 0.6)])
        self.decide("ADOPT")
        self.assertAlmostEqual(sum(self.row(i, metric=KWH).value for i in range(1, 10)), 9.0)

    def edit(self, value: float):
        apply_edit(self.db, EditRequest(
            meter_id="M1", metric_type=MetricType.KW_DEMAND, start_time=at(4), action=EditAction.MANUAL_OVERRIDE,
            value=value, reason_code="OTHER", comment="by hand"), "alice")
        self.db.commit()

    def test_edited_value_is_only_questioned_when_raw_changes(self):
        self.kw({i: 50.0 + i for i in range(10)})
        self.edit(7.0)
        self.assertEqual(self.kw({i: 50.0 + i for i in range(12)})["conflicts"], 0)
        self.assertEqual(self.kw({4: 60.0})["conflicts"], 1)
        self.assertEqual(self.open()[0].current_status, VeeStatus.EDITED.value)

    def test_late_reading_that_confirms_an_edit_is_no_conflict(self):
        self.kw({i: 50.0 + i for i in range(10) if i != 4})
        self.edit(54.0)
        self.assertEqual(self.kw({4: 54.0})["conflicts"], 0)

    def test_editing_settles_the_conflict(self):
        self.setup_kw_conflict()
        self.edit(70.0)
        self.assertEqual(self.open(), [])
        c = self.db.scalars(select(BackfillConflict)).one()
        self.assertEqual((c.status, c.resolved_by), ("EDITED", "alice"))

    def test_adopting_a_suspicious_reading_keeps_its_flags(self):
        master = "meter_id,name,max_rated_kw\nM1,A,80\n"
        self.load(csv_of({i: 50.0 + i for i in range(10)}, metric="kW"), master)
        self.kw({4: 99.0})
        self.assertEqual(self.open()[0].incoming_flags, ["OUT_OF_RANGE"])
        self.decide("ADOPT")
        self.assertEqual(self.row(4, metric=KW).quality_code, Quality.OUT_OF_RANGE | Quality.MANUAL_ACCEPT)


if __name__ == "__main__":
    unittest.main()
