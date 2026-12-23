"""Imports the files that appear in the watched folder.

Nobody is there to answer questions, so a file is only imported when nothing has
to be guessed: its columns are the documented ones or those of an import a
person made. Everything else is moved to failed/ and reported.
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..database import SessionLocal
from ..healthcheck.api import MAX_CSV_CHARS, propose
from ..healthcheck.excel import MAX_FILE_BYTES, ExcelError, read_excel
from ..healthcheck.importer import DemoDataPresent, NothingToImport, import_readings
from ..models import AutoImportFile, DataImport, utcnow
from ..quality import AlertKind
from .alerts import add, check_outages, mail_waiting, new_exceptions, settings

log = logging.getLogger("ems-vee")

ACTOR = "system:auto-import"
TICK_S = 20
OUTAGE_EVERY_S = 600
MAIL_RETRY_S = 900
MAX_ATTEMPTS = 5  # for a file that is locked, or an error we did not foresee
SUFFIXES = {".csv", ".txt", ".xlsx", ".xls"}
DONE, FAILED = "done", "failed"
EXCEL_STARTS = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0")


class FileProblem(Exception):
    """This file cannot be imported; the message says what to do about it."""


def folder_problem(folder: Path) -> str | None:
    """Files that cannot be moved away would be imported again and again."""
    try:
        for d in (folder, folder / DONE, folder / FAILED):
            d.mkdir(parents=True, exist_ok=True)
            probe = d / f".ems-{uuid.uuid4().hex}"
            probe.touch()
            probe.unlink()
    except OSError as e:
        return f"無法讀寫匯入資料夾：{e.strerror or e}"
    return None


def candidates(folder: Path) -> tuple[list[Path], list[str]]:
    """(files to import, oldest first; names of files that are left alone)"""
    files, ignored = [], []
    for entry in os.scandir(folder):
        if entry.name.startswith((".", "~$")) or not entry.is_file(follow_symlinks=False):
            continue
        if Path(entry.name).suffix.lower() in SUFFIXES:
            files.append((entry.stat().st_mtime, entry.name))
        else:
            ignored.append(entry.name)
    return [folder / name for _, name in sorted(files)], sorted(ignored)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp950", errors="replace")


def _tables(data: bytes, name: str) -> list[tuple[str, str]]:
    """(name, CSV text) of every table in the file"""
    if data[:4] not in EXCEL_STARTS:
        return [(name, _decode(data))]
    first = read_excel(data, None, MAX_CSV_CHARS)
    if len(first["sheets"]) == 1:
        return [(name, first["csv"])]
    return [(f"{name}（{s}）", first["csv"] if s == first["sheet"] else read_excel(data, s, MAX_CSV_CHARS)["csv"])
            for s in first["sheets"]]


def import_file(db: Session, data: bytes, name: str) -> str:
    """Import every table of the file and note what is worth a mail. Returns a summary."""
    if len(data) > max(MAX_FILE_BYTES, MAX_CSV_CHARS):
        raise FileProblem("檔案太大，請分成幾個檔案")
    if db.scalar(select(DataImport.import_id).limit(1)) is None:
        raise FileProblem("目前還是模擬資料。請先在「開始使用」或「資料體檢」手動匯入一次，再把檔案放回資料夾")
    try:
        found = [(title, text, p) for title, text in _tables(data, name) if (p := propose(db, text)) is not None]
    except ExcelError as e:
        raise FileProblem(str(e)) from e
    if not found:
        raise FileProblem("找不到讀值：沒有任何一列同時有日期和數字")
    called = lambda title: "這個檔案" if title == name else f"「{title}」"  # noqa: E731
    for title, _, p in found:  # all or nothing, before the first one is stored
        if not p["has_header"]:
            raise FileProblem(f"{called(title)}沒有欄位名稱，無法確認每一欄是什麼。請在第一列加上欄位名稱，或改用手動匯入")
        if not p["ready"]:
            raise FileProblem(f"{called(title)}的欄位和之前匯入的不同。請先在「資料體檢」上傳並匯入一次，之後相同欄位的檔案就會自動匯入")

    raw_added, summaries = 0, []
    for title, text, p in found:
        try:
            result = import_readings(
                db, run_id=str(uuid.uuid4()), source_name=title[:255], actor_id=ACTOR, readings=text, meters_csv=None,
                tz_offset_minutes=480 if p["tz_offset_minutes"] is None else p["tz_offset_minutes"],
                replace_demo=False, mapping=p["mapping"],
            )
        except NothingToImport as e:
            raise FileProblem(f"{called(title)}沒有可用的讀值") from e
        except DemoDataPresent as e:
            raise FileProblem("目前還是模擬資料，請先手動匯入一次") from e
        raw_added += result["raw_added"]
        lines = new_exceptions(db, result["created_at"])
        lines += [f"{i['label']}：{i['count']:,} 筆" for i in result["issues"]]
        if result["new_meters"]:
            lines.append(f"新增了 {result['new_meters']} 顆電錶，請到「設定」填寫位置與額定功率")
        if result["conflicts"]:
            lines.append(f"{result['conflicts']:,} 個區間和原本的資料不一致，請到「補傳比對」決定")
        if lines:
            add(db, AlertKind.ANOMALY, title, "\n".join([title, *lines]))
        summaries.append(f"{result['meters']} 顆電錶，新增 {result['raw_added']:,} 筆讀值，{result['flagged']:,} 個區間有異常")
        db.commit()
    return "；".join(summaries) if raw_added else "資料都已經匯入過，沒有新的讀值"


def _move(path: Path, where: str) -> None:
    stamp = datetime.now(timezone(config.SITE_UTC_OFFSET)).strftime("%Y%m%d-%H%M%S")
    target = path.parent / where / f"{stamp}_{path.name}"
    n = 1
    while target.exists():
        n += 1
        target = path.parent / where / f"{stamp}-{n}_{path.name}"
    shutil.move(str(path), str(target))


class Watcher:
    """One background thread. `tick` does all the work and can be called directly."""

    def __init__(self, folder: Path | None = None) -> None:
        self.folder = folder or config.IMPORT_DIR
        self.seen: dict[str, tuple[int, int]] = {}      # size and time of a file at the last tick
        self.attempts: dict[str, int] = {}
        self.stuck: dict[str, tuple[int, int]] = {}     # handled, but could not be moved away
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._outages_at: datetime | None = None
        self._mail_failed_at: datetime | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="auto-import", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                self.tick()
            except Exception:  # the next tick tries again
                log.exception("automatic import failed")

    def tick(self, now: datetime | None = None) -> None:
        now = now or utcnow()
        with SessionLocal() as db:
            s = settings(db)
            enabled, hours = s.enabled, s.outage_hours
            db.commit()
            if not enabled:
                self.seen.clear()
                return
            imported = self._files(db) if folder_problem(self.folder) is None else 0
            if imported or self._outages_at is None or (now - self._outages_at).total_seconds() >= OUTAGE_EVERY_S:
                check_outages(db, hours, now)
                db.commit()
                self._outages_at = now
            if self._mail_failed_at is None or (now - self._mail_failed_at).total_seconds() >= MAIL_RETRY_S:
                self._mail_failed_at = None if mail_waiting(db, now) else now

    def _files(self, db: Session) -> int:
        files, _ = candidates(self.folder)
        state = {}
        for path in files:
            try:
                st = path.stat()
            except OSError:
                continue
            state[path.name] = (st.st_size, st.st_mtime_ns)
        # a file that still changes is still being copied
        ready = [p for p in files if p.name in state and self.seen.get(p.name) == state[p.name] != self.stuck.get(p.name)]
        self.seen = state
        self.attempts = {k: n for k, n in self.attempts.items() if k in state}
        done = 0
        for path in ready:
            if self._stop.is_set():
                break
            done += self._one(db, path, state[path.name])
        return done

    def _one(self, db: Session, path: Path, state: tuple[int, int]) -> bool:
        try:
            ok, message = True, import_file(db, path.read_bytes(), path.name)
        except FileProblem as e:
            db.rollback()
            ok, message = False, str(e)
        except Exception as e:
            db.rollback()
            self.attempts[path.name] = self.attempts.get(path.name, 0) + 1
            log.warning("could not import %s (attempt %s)", path.name, self.attempts[path.name], exc_info=True)
            if self.attempts[path.name] < MAX_ATTEMPTS:
                return False
            ok, message = False, ("檔案無法讀取，可能正被其他程式使用" if isinstance(e, OSError) else "匯入時發生系統錯誤，請查看後端的紀錄")
        self.attempts.pop(path.name, None)
        db.add(AutoImportFile(name=path.name[:255], ok=ok, message=message, created_at=utcnow()))
        if not ok:
            add(db, AlertKind.IMPORT_FAILED, path.name, f"{path.name}：{message}")
        db.commit()
        try:
            _move(path, DONE if ok else FAILED)
        except OSError:
            log.warning("could not move %s", path.name, exc_info=True)
            self.stuck[path.name] = state
        return ok
