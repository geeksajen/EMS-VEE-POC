"""Schema upgrades: the migrations must lead to exactly what app.models says,
and must not touch data in databases that already exist.

Run from backend/:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import unittest

import testdb  # noqa: F401 - must come before app

from alembic import command  # noqa: E402
from alembic.autogenerate import compare_metadata  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.runtime.migration import MigrationContext  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DatabaseError  # noqa: E402

from app.database import Base, engine  # noqa: E402
from app.migrate import MIGRATIONS, DatabaseTooNew, migrate  # noqa: E402
from app.models import User  # noqa: E402


def empty() -> None:
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))


def triggers() -> set[str]:
    sql = ("SELECT name FROM sqlite_master WHERE type = 'trigger'" if engine.dialect.name == "sqlite"
           else "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
    with engine.connect() as conn:
        return set(conn.scalars(text(sql)))


class MigrationTest(unittest.TestCase):
    def setUp(self):
        empty()
        self.addCleanup(empty)

    def assert_current(self):
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": True})
            self.assertEqual(compare_metadata(ctx, Base.metadata), [],
                             "models changed: create a migration, see README")

    def test_new_database_matches_the_models(self):
        Base.metadata.create_all(engine)
        expected = triggers()
        empty()
        migrate(engine)
        self.assert_current()
        self.assertEqual(triggers(), expected)
        self.assertGreaterEqual(len(expected), 3)
        migrate(engine)  # nothing left to do

    def test_unversioned_database_is_adopted_with_its_data(self):
        with engine.begin() as conn:  # the baseline schema, minus a table and the version
            cfg = Config()
            cfg.set_main_option("script_location", str(MIGRATIONS))
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "0001")
            conn.execute(text("DROP TABLE alembic_version"))
        expected = triggers()
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE security_log"))
            conn.execute(User.__table__.insert().values(
                username="winnie", display_name="Winnie", role="admin", password_hash="h"))
            conn.execute(text("INSERT INTO meters (meter_id, name, site, is_main_meter, ct_ratio, created_at) "
                              "VALUES ('M1', 'M1', 'HQ', FALSE, 1, '2026-01-01 00:00:00')"))
            conn.execute(text("INSERT INTO telemetry_raw (time, meter_id, metric_type, ingested_at, raw_value) VALUES "
                              "('2026-01-01 00:00:00', 'M1', 'kW_demand', '2026-01-01 00:00:00', 5)"))
        migrate(engine)
        self.assert_current()
        self.assertEqual(triggers(), expected)
        with engine.begin() as conn:
            self.assertEqual(conn.scalar(text("SELECT raw_value FROM telemetry_raw")), 5)
            self.assertEqual(conn.scalar(text("SELECT username FROM users")), "winnie")
        with self.assertRaises(DatabaseError), engine.begin() as conn:
            conn.execute(text("DELETE FROM telemetry_raw"))

    def test_foreign_keys_are_enforced_again_afterwards(self):
        migrate(engine)
        with self.assertRaises(DatabaseError), engine.begin() as conn:
            conn.execute(text("INSERT INTO auth_sessions VALUES ('t', 'nobody', '2026-01-01', '2026-01-01')"))

    def test_database_from_a_newer_release_is_refused(self):
        migrate(engine)
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = '9999'"))
        with self.assertRaises(DatabaseTooNew):
            migrate(engine)


if __name__ == "__main__":
    unittest.main()
