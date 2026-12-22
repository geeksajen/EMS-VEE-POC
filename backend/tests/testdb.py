"""Chooses the test database; import this before anything from `app`.

A temporary SQLite file, not ":memory:": that would force all threads onto one
connection, where the end of one request can roll back another one's work.
EMS_TEST_DATABASE_URL overrides it (that database gets wiped).
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_dir = tempfile.mkdtemp(prefix="ems-vee-test-")
os.environ["EMS_DATABASE_URL"] = os.getenv("EMS_TEST_DATABASE_URL") or f"sqlite:///{Path(_dir, 'test.db').as_posix()}"


def _cleanup() -> None:
    from app.database import engine

    engine.dispose()  # Windows cannot delete an open file
    shutil.rmtree(_dir, ignore_errors=True)


atexit.register(_cleanup)
