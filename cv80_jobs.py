"""Local print receipts. Each physical submission has a separate durable record."""

import fcntl
import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from cv80_protocol import PrinterError


STAGES = ("queued", "uploading", "uploaded", "verified", "submitting", "confirmed", "unknown", "failed")
FINAL = ("confirmed", "unknown", "failed")


class JournalError(Exception):
    """The local print receipt could not be read or saved."""


def _directory():
    override = os.environ.get("CV80_HISTORY_DIR")
    return Path(override).expanduser() if override else Path.home() / "Library/Application Support/cv80"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def _database(directory):
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / "history.sqlite3"
        # Precreate with owner-only permissions before SQLite creates its journal.
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        db = sqlite3.connect(str(path), timeout=10)
    except (OSError, sqlite3.Error) as exc:
        raise JournalError(f"Could not access the local CV80 history: {exc}") from exc
    try:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            preset TEXT NOT NULL, profile TEXT, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
            outcome TEXT NOT NULL, timeline TEXT NOT NULL, telemetry TEXT NOT NULL, reason TEXT
        )""")
        yield db
    except sqlite3.Error as exc:
        raise JournalError(f"Could not access the local CV80 history: {exc}") from exc
    finally:
        db.close()


def _update(db, job_id, previous, stage, timeline, telemetry, reason=None):
    at = _now()
    if stage != previous:
        timeline = [*timeline, {"stage": stage, "at": at}]
    with db:
        changed = db.execute("""UPDATE jobs SET updated_at=?, outcome=?, timeline=?, telemetry=?, reason=?
                                WHERE id=? AND outcome=?""",
                             (at, stage, json.dumps(timeline), json.dumps(telemetry), reason, job_id, previous))
        if changed.rowcount != 1:
            raise JournalError("Concurrent change to a CV80 receipt")
    return timeline


class _Job:
    def __init__(self, db, job_id, timeline, telemetry):
        self.id = job_id
        self.db = db
        self.stage = "queued"
        self.timeline = timeline
        self.telemetry = telemetry

    def event(self, stage, **fields):
        if stage == "status":
            stage = "queued"
        expected = {"queued": "queued", "uploading": "queued", "uploaded": "uploading",
                    "verified": "uploaded", "submitting": "verified", "confirmed": "submitting"}
        if expected.get(stage) != self.stage:
            raise JournalError(f"Cannot move receipt from {self.stage} to {stage}")
        self.telemetry.update({k: v for k, v in fields.items() if k in
                               ("mcu", "device", "print", "charging", "battery", "image_index")})
        self.update(stage)

    def update(self, stage, reason=None):
        try:
            self.timeline = _update(self.db, self.id, self.stage, stage, self.timeline, self.telemetry, reason)
        except sqlite3.Error as exc:
            if stage == "confirmed":
                raise JournalError("CV80 confirmed printing, but the receipt could not be saved") from exc
            raise JournalError(f"Could not save the CV80 receipt at stage {stage}") from exc
        self.stage = stage

    def save_measurement(self, details):
        if self.stage != "confirmed":
            raise JournalError("Measurements belong to a confirmed print.")
        self.telemetry["after_print"] = {key: details.get(key) for key in
                                         ("temperature_c", "total_printed", "paper_type_code", "unavailable")
                                         if key in details}
        self.update("confirmed")


@contextmanager
def record_job(jpeg, *, preset, profile=None, profile_settings=None):
    """Start before connection. Pass job.event to print_photo as on_event."""
    directory = _directory()
    job_id = uuid.uuid4().hex
    with _database(directory) as db:
        lease = directory / (job_id + ".lock")
        with os.fdopen(os.open(lease, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600), "wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                now = _now()
                timeline = [{"stage": "queued", "at": now}]
                telemetry = json.dumps({"paper_profile": profile_settings} if profile_settings is not None else {})
                with db:
                    db.execute("""INSERT INTO jobs
                                (id, created_at, updated_at, preset, profile, sha256, size, outcome, timeline, telemetry)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                               (job_id, now, now, preset, profile, hashlib.sha256(jpeg).hexdigest(),
                                len(jpeg), "queued", json.dumps(timeline), telemetry))
                job = _Job(db, job_id, timeline, json.loads(telemetry))
                try:
                    yield job
                except BaseException as exc:
                    if job.stage not in FINAL:
                        ambiguous = job.stage == "submitting" and not isinstance(exc, PrinterError)
                        # Exceptions from file/transport libraries can include personal paths
                        # or a Bluetooth address. Keep those only in interactive diagnostics.
                        reason = str(exc) if isinstance(exc, PrinterError) else type(exc).__name__
                        job.update("unknown" if ambiguous else "failed", reason)
                    raise
                else:
                    if job.stage not in FINAL:
                        job.update("unknown" if job.stage == "submitting" else "failed", "missing completion")
            finally:
                lease.unlink(missing_ok=True)


def _recover(db, directory):
    # OS file locks are released even on SIGKILL. The conditional update covers a
    # writer that completes between the query and the lease check in this process.
    pending = db.execute("SELECT * FROM jobs WHERE outcome NOT IN (?, ?, ?)", FINAL).fetchall()
    for row in pending:
        lease = directory / (row["id"] + ".lock")
        try:
            lock = lease.open("rb")
        except FileNotFoundError:
            lock = None
        try:
            if lock is not None:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
            with db:
                # Recheck under a write transaction so concurrent readers may recover together.
                db.execute("BEGIN IMMEDIATE")
                current = db.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
                if current["outcome"] == row["outcome"]:
                    terminal = "unknown" if row["outcome"] == "submitting" else "failed"
                    _update(db, row["id"], row["outcome"], terminal, json.loads(current["timeline"]),
                            json.loads(current["telemetry"]), "process interrupted")
            lease.unlink(missing_ok=True)
        finally:
            if lock is not None:
                lock.close()


def read_history(limit=20, *, outcome=None):
    """Return the newest local attempts first, recovering receipts after an abrupt exit."""
    if type(limit) is not int or limit <= 0:
        raise JournalError("History limit must be a positive integer")
    if outcome is not None and outcome not in STAGES:
        raise JournalError("Unknown job outcome: " + str(outcome))
    directory = _directory()
    if not (directory / "history.sqlite3").exists():
        return []
    with _database(directory) as db:
        _recover(db, directory)
        query, params = "SELECT * FROM jobs", []
        if outcome is not None:
            query += " WHERE outcome=?"
            params.append(outcome)
        # Python integers can exceed SQLite's signed 64-bit LIMIT.
        rows = db.execute(query + " ORDER BY created_at DESC, rowid DESC LIMIT ?", [*params, min(limit, 2**63 - 1)])
        return [{**dict(row), "timeline": json.loads(row["timeline"]), "telemetry": json.loads(row["telemetry"])}
                for row in rows]
