"""Bring the database to the schema this version of the code expects.

Runs at every start:
  new database                     -> all migrations
  database with a recorded version -> the migrations it is missing
  database from before versioning  -> the same as a new one; the baseline only
                                      creates the tables that are missing
"""
from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, text

from .models import append_only_ddl

log = logging.getLogger("ems-vee")

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"
LOCK_ID = 7_316_042  # arbitrary; only has to be the same in every process


class DatabaseTooNew(RuntimeError):
    pass


def migrate(engine: Engine) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    script = ScriptDirectory.from_config(cfg)
    known, head = {r.revision for r in script.walk_revisions()}, script.get_current_head()

    sqlite = engine.dialect.name == "sqlite"
    with engine.connect() as conn:
        if sqlite:
            # SQLite changes a table by copying and dropping it. With foreign keys
            # on, that drop would fail or cascade into the rows referring to it.
            conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
            conn.commit()
        try:
            with conn.begin():
                if not sqlite:  # one process migrates, the others wait
                    conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})
                current = MigrationContext.configure(conn).get_current_revision()
                if current is not None and current not in known:
                    raise DatabaseTooNew(
                        f"The database is at version {current}, which this code does not know. "
                        "Run the newer version of the code, or restore a backup made with this one."
                    )
                if current != head:
                    log.warning("Upgrading database schema: %s -> %s", current or "unversioned", head)
                    cfg.attributes["connection"] = conn
                    command.upgrade(cfg, "head")
                    if sqlite:  # copying a table also loses its append-only triggers
                        for ddl in append_only_ddl("sqlite"):
                            conn.execute(ddl)
        finally:
            if sqlite:
                conn.exec_driver_sql("PRAGMA foreign_keys=ON")
                conn.commit()
