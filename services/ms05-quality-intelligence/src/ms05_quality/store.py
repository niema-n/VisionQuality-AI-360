# ruff: noqa: E501
"""Persistent inspection facts, reports, alerts and run history in SQLite."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY, product TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL, revision INTEGER NOT NULL, verdict TEXT, defect_type TEXT, reviewed_at TEXT,
    model TEXT NOT NULL, model_version TEXT NOT NULL, registry_version INTEGER, qualification TEXT NOT NULL,
    decision TEXT NOT NULL, above_threshold INTEGER NOT NULL, raw_score REAL NOT NULL, image_threshold REAL NOT NULL,
    inference_ms REAL NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, brightness REAL NOT NULL,
    contrast REAL NOT NULL, red INTEGER NOT NULL, green INTEGER NOT NULL, blue INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS records_scope ON records(product,source,created_at,id);
CREATE TABLE IF NOT EXISTS sync_state (
    name TEXT PRIMARY KEY, after_time TEXT NOT NULL, after_id TEXT NOT NULL, last_success_at TEXT,
    last_error TEXT, last_error_at TEXT
);
CREATE TABLE IF NOT EXISTS baselines (
    id TEXT PRIMARY KEY, product TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL,
    created_by TEXT NOT NULL, note TEXT, record_ids TEXT NOT NULL, first_created_at TEXT NOT NULL,
    last_created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, trigger TEXT NOT NULL, status TEXT NOT NULL, requested_by TEXT, created_at TEXT NOT NULL,
    started_at TEXT, finished_at TEXT, prefect_flow_run_id TEXT, summary TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL, kind TEXT NOT NULL, product TEXT NOT NULL, source TEXT NOT NULL,
    created_at TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_scope ON reports(kind,product,source,created_at);
CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY, dedup_key TEXT NOT NULL, kind TEXT NOT NULL, severity TEXT NOT NULL, product TEXT NOT NULL,
    source TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('open','acknowledged','resolved')), title TEXT NOT NULL,
    detail TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, occurrences INTEGER NOT NULL,
    acknowledged_by TEXT, acknowledged_at TEXT, note TEXT, resolved_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS alerts_active ON alerts(dedup_key) WHERE status IN ('open','acknowledged');
CREATE TABLE IF NOT EXISTS video_events (
    origin TEXT NOT NULL CHECK(origin IN ('simulation','physical_unverified')), session_id TEXT NOT NULL, seq INTEGER NOT NULL,
    type TEXT NOT NULL, track_id INTEGER, label TEXT, frame INTEGER, detail TEXT NOT NULL, persisted_at TEXT NOT NULL,
    ingested_at TEXT NOT NULL, PRIMARY KEY(origin,session_id,seq)
);
CREATE TABLE IF NOT EXISTS video_cursors (
    origin TEXT PRIMARY KEY CHECK(origin IN ('simulation','physical_unverified')), after_time TEXT NOT NULL, after_id TEXT NOT NULL,
    after_seq INTEGER NOT NULL, last_success_at TEXT, last_error TEXT, last_error_at TEXT
);
"""
COLUMNS = ("id", "product", "source", "created_at", "updated_at", "revision", "verdict", "defect_type", "reviewed_at",
           "model", "model_version", "registry_version", "qualification", "decision", "above_threshold", "raw_score",
           "image_threshold", "inference_ms", "width", "height", "brightness", "contrast", "red", "green", "blue")
STALE_RUN = timedelta(minutes=30)


class Conflict(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def now():
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path, timeout=8)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=8, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db

    # Source synchronisation -------------------------------------------------------------------------------------
    def cursor(self):
        with self.connect() as db:
            row = db.execute("SELECT * FROM sync_state WHERE name='ms01'").fetchone()
        return (row["after_time"], row["after_id"]) if row else ("", "")

    def upsert_records(self, records, after_time, after_id):
        marks = ",".join("?" * len(COLUMNS))
        with self.connect(write=True) as db:
            db.executemany(f"INSERT OR REPLACE INTO records({','.join(COLUMNS)}) VALUES ({marks})",
                           [tuple(int(item[c]) if c == "above_threshold" else item[c] for c in COLUMNS)
                            for item in records])
            db.execute("""
                INSERT INTO sync_state(name,after_time,after_id,last_success_at,last_error,last_error_at)
                VALUES ('ms01',?,?,?,NULL,NULL)
                ON CONFLICT(name) DO UPDATE SET after_time=excluded.after_time, after_id=excluded.after_id,
                    last_success_at=excluded.last_success_at, last_error=NULL, last_error_at=NULL
                """, (after_time, after_id, now()))

    def sync_failed(self, code):
        with self.connect(write=True) as db:
            db.execute("""
                INSERT INTO sync_state(name,after_time,after_id,last_error,last_error_at) VALUES ('ms01','','',?,?)
                ON CONFLICT(name) DO UPDATE SET last_error=excluded.last_error, last_error_at=excluded.last_error_at
                """, (code, now()))

    def sync_state(self):
        with self.connect() as db:
            row = db.execute("SELECT * FROM sync_state WHERE name='ms01'").fetchone()
            counts = db.execute("SELECT product,source,COUNT(*) AS n FROM records GROUP BY product,source")
            return {"last_success_at": row and row["last_success_at"], "last_error": row and row["last_error"],
                    "last_error_at": row and row["last_error_at"],
                    "records": [dict(item) for item in counts]}

    # Video events (L15C.4C): one cursor and one stream PER ORIGIN, never merged ------------------------------------
    def video_cursor(self, origin):
        with self.connect() as db:
            row = db.execute("SELECT * FROM video_cursors WHERE origin=?", (origin,)).fetchone()
        return (row["after_time"], row["after_id"], row["after_seq"]) if row else ("", "", 0)

    def upsert_video_events(self, origin, events, cursor):
        """Events and the cursor that covers them commit together: a crash can only replay a page (INSERT OR IGNORE makes that idempotent), never skip one."""
        if any(item["origin"] != origin for item in events):
            raise Conflict("video_origin_mismatch")
        stamp = now()
        with self.connect(write=True) as db:
            inserted = 0
            for item in events:
                inserted += db.execute("""INSERT OR IGNORE INTO video_events(origin,session_id,seq,type,track_id,label,frame,detail,persisted_at,ingested_at)
                                          VALUES (?,?,?,?,?,?,?,?,?,?)""", (origin, item["session_id"], item["seq"], item["type"], item["track_id"], item["label"], item["frame"],
                                                                           json.dumps(item["detail"], sort_keys=True), item["persisted_at"], stamp)).rowcount
            db.execute("""INSERT INTO video_cursors(origin,after_time,after_id,after_seq,last_success_at,last_error,last_error_at) VALUES (?,?,?,?,?,NULL,NULL)
                          ON CONFLICT(origin) DO UPDATE SET after_time=excluded.after_time, after_id=excluded.after_id, after_seq=excluded.after_seq,
                          last_success_at=excluded.last_success_at, last_error=NULL, last_error_at=NULL""", (origin, *cursor, stamp))
        return inserted

    def video_sync_failed(self, origin, code):
        with self.connect(write=True) as db:
            db.execute("""INSERT INTO video_cursors(origin,after_time,after_id,after_seq,last_error,last_error_at) VALUES (?,?,?,?,?,?)
                          ON CONFLICT(origin) DO UPDATE SET last_error=excluded.last_error, last_error_at=excluded.last_error_at""", (origin, "", "", 0, code, now()))

    def video_summary(self):
        out = {}
        with self.connect() as db:
            for origin in ("simulation", "physical_unverified"):
                kinds = {r["type"]: r["n"] for r in db.execute("SELECT type,COUNT(*) AS n FROM video_events WHERE origin=? GROUP BY type", (origin,))}
                sessions = db.execute("SELECT COUNT(DISTINCT session_id) FROM video_events WHERE origin=?", (origin,)).fetchone()[0]
                cur = db.execute("SELECT * FROM video_cursors WHERE origin=?", (origin,)).fetchone()
                out[origin] = {"events": sum(kinds.values()), "sessions": sessions, "by_type": kinds, "last_success_at": cur and cur["last_success_at"],
                               "last_error": cur and cur["last_error"], "cursor": cur and {"after_time": cur["after_time"], "after_id": cur["after_id"], "after_seq": cur["after_seq"]}}
        return out

    # Records ----------------------------------------------------------------------------------------------------
    def scopes(self):
        with self.connect() as db:
            return [(row[0], row[1]) for row in db.execute(
                "SELECT DISTINCT product,source FROM records ORDER BY product,source")]

    def records(self, product, source, *, since=None, after=None, newest=None):
        query, args = "SELECT * FROM records WHERE product=? AND source=?", [product, source]
        if since is not None:
            query += " AND created_at>=?"
            args.append(since)
        if after is not None:
            query += " AND created_at>?"
            args.append(after)
        query += " ORDER BY created_at DESC,id DESC" if newest else " ORDER BY created_at,id"
        if newest:
            query += " LIMIT ?"
            args.append(newest)
        with self.connect() as db:
            rows = [dict(row) for row in db.execute(query, args)]
        return rows[::-1] if newest else rows

    def records_by_id(self, ids):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                f"SELECT * FROM records WHERE id IN ({','.join('?' * len(ids))}) ORDER BY created_at,id", ids)]

    # Baselines --------------------------------------------------------------------------------------------------
    def create_baseline(self, product, source, limit, created_after, minimum, actor, note, *, authorize=None):
        with self.connect(write=True) as db:
            if authorize is not None:
                authorize()
            rows = db.execute("""
                SELECT id,created_at FROM records WHERE product=? AND source=? AND created_at>?
                ORDER BY created_at DESC,id DESC LIMIT ?
                """, (product, source, created_after, limit)).fetchall()
            if len(rows) < minimum:
                raise Conflict("insufficient_baseline_records")
            baseline = {"id": str(uuid4()), "product": product, "source": source, "created_at": now(),
                        "created_by": actor, "note": note, "record_ids": json.dumps([row["id"] for row in rows]),
                        "first_created_at": rows[-1]["created_at"], "last_created_at": rows[0]["created_at"]}
            db.execute("""
                INSERT INTO baselines VALUES (:id,:product,:source,:created_at,:created_by,:note,:record_ids,
                                              :first_created_at,:last_created_at)
                """, baseline)
        return self._baseline(baseline)

    @staticmethod
    def _baseline(row):
        data = dict(row)
        data["record_ids"] = json.loads(data["record_ids"])
        data["size"] = len(data["record_ids"])
        return data

    def baselines(self, product=None, source=None, *, latest=False):
        with self.connect() as db:
            rows = db.execute("""
                SELECT * FROM baselines WHERE (? IS NULL OR product=?) AND (? IS NULL OR source=?)
                ORDER BY created_at DESC
                """, (product, product, source, source)).fetchall()
        items, seen = [], set()
        for row in rows:
            if latest and (row["product"], row["source"]) in seen:
                continue
            seen.add((row["product"], row["source"]))
            items.append(self._baseline(row))
        return items

    # Runs -------------------------------------------------------------------------------------------------------
    def enqueue_run(self, trigger, actor, *, authorize=None):
        with self.connect(write=True) as db:
            if authorize is not None:
                authorize()
            stale = (datetime.now(UTC) - STALE_RUN).isoformat()
            db.execute("UPDATE runs SET status='failed', error='stale_run', finished_at=? "
                       "WHERE status='running' AND started_at<?", (now(), stale))
            if db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running')").fetchone():
                raise Conflict("run_in_progress")
            run = {"id": str(uuid4()), "trigger": trigger, "status": "queued", "requested_by": actor,
                   "created_at": now()}
            db.execute("INSERT INTO runs(id,trigger,status,requested_by,created_at) "
                       "VALUES (:id,:trigger,:status,:requested_by,:created_at)", run)
            return self._run(db.execute("SELECT * FROM runs WHERE id=?", (run["id"],)).fetchone())

    def claim_run(self):
        with self.connect(write=True) as db:
            row = db.execute("SELECT * FROM runs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE runs SET status='running', started_at=? WHERE id=?", (now(), row["id"]))
            return row["id"]

    def finish_run(self, run_id, status, summary=None, error=None, flow_run=None):
        with self.connect(write=True) as db:
            db.execute("""
                UPDATE runs SET status=?, finished_at=?, summary=?, error=?,
                    prefect_flow_run_id=COALESCE(?,prefect_flow_run_id)
                WHERE id=?
                """, (status, now(), json.dumps(summary) if summary is not None else None, error, flow_run, run_id))

    def set_flow_run(self, run_id, flow_run):
        with self.connect(write=True) as db:
            db.execute("UPDATE runs SET prefect_flow_run_id=? WHERE id=?", (flow_run, run_id))

    def last_scheduled(self):
        with self.connect() as db:
            row = db.execute("SELECT MAX(created_at) FROM runs WHERE trigger='scheduled'").fetchone()
        return row[0]

    @staticmethod
    def _run(row):
        data = dict(row)
        data["summary"] = json.loads(data["summary"]) if data["summary"] else None
        return data

    def run(self, run_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return self._run(row) if row else None

    def runs(self, limit):
        with self.connect() as db:
            return [self._run(row) for row in db.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT ?",
                                                         (limit,))]

    # Reports ----------------------------------------------------------------------------------------------------
    def add_report(self, run_id, kind, product, source, status, payload):
        with self.connect(write=True) as db:
            db.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?)",
                       (str(uuid4()), run_id, kind, product, source, now(), status, json.dumps(payload)))

    def has_report(self, run_id, kind, product, source):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM reports WHERE run_id=? AND kind=? AND product=? AND source=?",
                              (run_id, kind, product, source)).fetchone() is not None

    def reports(self, kind, product, source, limit):
        with self.connect() as db:
            rows = db.execute("""
                SELECT * FROM reports WHERE kind=? AND (? IS NULL OR product=?) AND (? IS NULL OR source=?)
                ORDER BY created_at DESC,id LIMIT ?
                """, (kind, product, product, source, source, limit)).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    def reports_for_run(self, run_id):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM reports WHERE run_id=? ORDER BY created_at,id", (run_id,)).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    # Alerts -----------------------------------------------------------------------------------------------------
    def raise_alert(self, key, kind, severity, product, source, title, detail):
        """Open or refresh an active alert so a persistent condition keeps one record."""
        with self.connect(write=True) as db:
            row = db.execute("SELECT * FROM alerts WHERE dedup_key=? AND status IN ('open','acknowledged')",
                             (key,)).fetchone()
            stamp = now()
            if row is None:
                db.execute("""
                    INSERT INTO alerts(id,dedup_key,kind,severity,product,source,status,title,detail,first_seen,
                                       last_seen,occurrences) VALUES (?,?,?,?,?,?,'open',?,?,?,?,1)
                    """, (str(uuid4()), key, kind, severity, product, source, title, json.dumps(detail), stamp, stamp))
                return "opened"
            db.execute("UPDATE alerts SET severity=?,title=?,detail=?,last_seen=?,occurrences=occurrences+1 WHERE id=?",
                       (severity, title, json.dumps(detail), stamp, row["id"]))
            return "refreshed"

    def resolve_alerts(self, keys):
        if not keys:
            return 0
        with self.connect(write=True) as db:
            cursor = db.execute(
                f"UPDATE alerts SET status='resolved', resolved_at=? WHERE status IN ('open','acknowledged') "
                f"AND dedup_key IN ({','.join('?' * len(keys))})", (now(), *keys))
            return cursor.rowcount

    def acknowledge(self, alert_id, actor, note, *, authorize=None):
        with self.connect(write=True) as db:
            if authorize is not None:
                authorize()
            row = db.execute("SELECT status FROM alerts WHERE id=?", (alert_id,)).fetchone()
            if row is None:
                raise Conflict("alert_not_found")
            if row["status"] != "open":
                raise Conflict("alert_not_open")
            db.execute("UPDATE alerts SET status='acknowledged',acknowledged_by=?,acknowledged_at=?,note=? WHERE id=?",
                       (actor, now(), note, alert_id))
        return self.alert(alert_id)

    @staticmethod
    def _alert(row):
        data = dict(row)
        data["detail"] = json.loads(data["detail"])
        data["automatic_action"] = "none"
        return data

    def alert(self, alert_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
        return self._alert(row) if row else None

    def alerts(self, status, product, limit):
        with self.connect() as db:
            rows = db.execute("""
                SELECT * FROM alerts WHERE (? IS NULL OR status=?) AND (? IS NULL OR product=?)
                ORDER BY last_seen DESC,id LIMIT ?
                """, (status, status, product, product, limit)).fetchall()
        return [self._alert(row) for row in rows]

    def active_alert_keys(self):
        with self.connect() as db:
            return {row[0] for row in db.execute(
                "SELECT dedup_key FROM alerts WHERE status IN ('open','acknowledged')")}
