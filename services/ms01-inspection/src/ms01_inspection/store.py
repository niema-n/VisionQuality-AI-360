# ruff: noqa: E501
"""Persistent inspections and append-only human review revisions."""

import base64
import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from .domain import WorkflowError
from .selection import POOL_SIZE, choose

SCHEMA = """
CREATE TABLE IF NOT EXISTS images (
    sha256 TEXT PRIMARY KEY, pixels_sha256 TEXT NOT NULL, descriptor BLOB NOT NULL, png BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS inspections (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_key TEXT NOT NULL,
    product TEXT NOT NULL CHECK(length(product) BETWEEN 1 AND 40),
    source TEXT NOT NULL CHECK(source IN ('operational','qualification')),
    sha256 TEXT NOT NULL REFERENCES images(sha256), result TEXT NOT NULL,
    margin REAL NOT NULL, created_at TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
    verdict TEXT, UNIQUE(owner,request_key)
);
CREATE INDEX IF NOT EXISTS inspection_queue ON inspections(product,source,verdict,margin);
CREATE INDEX IF NOT EXISTS inspection_history ON inspections(owner,created_at,id);
CREATE TABLE IF NOT EXISTS reviews (
    inspection_id TEXT NOT NULL REFERENCES inspections(id), revision INTEGER NOT NULL,
    reviewer TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(inspection_id,revision)
);
CREATE TABLE IF NOT EXISTS heatmaps (
    inspection_id TEXT PRIMARY KEY REFERENCES inspections(id), model_sha256 TEXT NOT NULL,
    registry_version INTEGER NOT NULL, image_sha256 TEXT NOT NULL, png BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS video_sessions (
    session_id TEXT NOT NULL CHECK(length(session_id)=16), owner TEXT NOT NULL,
    origin TEXT NOT NULL CHECK(origin IN ('simulation','physical_unverified')),
    source_declared TEXT NOT NULL, declared_product TEXT, started_at TEXT NOT NULL, ended_at TEXT NOT NULL,
    end_reason TEXT NOT NULL, frames_processed INTEGER NOT NULL, frames_dropped INTEGER NOT NULL,
    unique_tracks INTEGER NOT NULL, exits INTEGER NOT NULL, record_sha256 TEXT NOT NULL, chain_head TEXT NOT NULL,
    detector_sha256 TEXT NOT NULL, tracker TEXT NOT NULL, policy_version TEXT NOT NULL, record TEXT NOT NULL,
    persisted_at TEXT NOT NULL, fetched_from TEXT NOT NULL, PRIMARY KEY(owner,session_id)
);
CREATE INDEX IF NOT EXISTS video_history ON video_sessions(owner,persisted_at,session_id);
CREATE TABLE IF NOT EXISTS video_events (
    owner TEXT NOT NULL, session_id TEXT NOT NULL, seq INTEGER NOT NULL, type TEXT NOT NULL, track_id INTEGER,
    label TEXT, frame INTEGER, detail TEXT NOT NULL, origin TEXT NOT NULL, persisted_at TEXT NOT NULL,
    PRIMARY KEY(owner,session_id,seq), FOREIGN KEY(owner,session_id) REFERENCES video_sessions(owner,session_id)
);
CREATE INDEX IF NOT EXISTS video_events_feed ON video_events(persisted_at,session_id,seq);
"""


def migrate_product_constraint(db, *, downgrade=False):
    db.execute("PRAGMA legacy_alter_table=ON")
    db.execute("BEGIN IMMEDIATE")
    try:
        sql = db.execute("SELECT sql FROM sqlite_master WHERE name='inspections'").fetchone()[0]
        legacy_constraint = "product IN ('bottle','metal_nut','screw')"
        new_constraint = "length(product) BETWEEN 1 AND 40"
        constraints = (legacy_constraint, new_constraint)
        original, replacement = reversed(constraints) if downgrade else constraints
        if original in sql:
            db.execute("ALTER TABLE inspections RENAME TO inspections_previous")
            db.execute(sql.replace(original, replacement))
            db.execute("INSERT INTO inspections SELECT * FROM inspections_previous")
            db.execute("DROP TABLE inspections_previous")
            db.execute("CREATE INDEX inspection_queue ON inspections(product,source,verdict,margin)")
            db.execute("CREATE INDEX inspection_history ON inspections(owner,created_at,id)")
            if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("Inspection migration would lose relationships")
        db.commit()
    except BaseException:
        db.rollback()
        raise


def now():
    return datetime.now(UTC).isoformat()


def public(row):
    data = dict(row)
    data.pop("request_key", None)
    data.pop("margin", None)
    data["result"] = json.loads(data["result"])
    return data


class Store:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path, timeout=8)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            migrate_product_constraint(db)

    @contextmanager
    def connect(self, *, write=False):
        with closing(sqlite3.connect(self.path, timeout=8, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db

    @staticmethod
    def _existing(db, owner, key, product, source, digest):
        row = db.execute("SELECT * FROM inspections WHERE owner=? AND request_key=?", (owner, key)).fetchone()
        if row is not None and (row["product"], row["source"], row["sha256"]) != (product, source, digest):
            raise WorkflowError("idempotency_key_conflict")
        return public(row) if row is not None else None

    def existing(self, owner, key, product, source, digest):
        with self.connect() as db:
            return self._existing(db, owner, key, product, source, digest)

    def record(self, owner, key, product, source, info, image, result, authorize):
        with self.connect(write=True) as db:
            authorize()
            existing = self._existing(db, owner, key, product, source, info.sha256)
            if existing is not None:
                return existing, False
            db.execute("INSERT OR IGNORE INTO images VALUES (?,?,?,?)",
                       (info.sha256, info.pixels_sha256, info.descriptor, image))
            result = dict(result)
            heatmap = result.pop("heatmap_png_base64", None)
            record = {"id": str(uuid4()), "owner": owner, "request_key": key, "product": product, "source": source,
                      "sha256": info.sha256, "result": json.dumps(result, allow_nan=False), "created_at": now()}
            threshold = result["image_threshold"]
            record["margin"] = abs(result["raw_score"] - threshold) / max(abs(threshold), 1e-6)
            db.execute("""
                INSERT INTO inspections(id,owner,request_key,product,source,sha256,result,margin,created_at)
                VALUES (:id,:owner,:request_key,:product,:source,:sha256,:result,:margin,:created_at)
                """, record)
            if heatmap is not None:
                payload = base64.b64decode(heatmap, validate=True)
                db.execute("INSERT INTO heatmaps VALUES (?,?,?,?,?)",
                           (record["id"], result["model_version"], result["registry_version"],
                            hashlib.sha256(payload).hexdigest(), payload))
            return public({**record, "revision": 0, "verdict": None}), True

    @staticmethod
    def _visible(db, inspection_id, owner, can_review):
        row = db.execute("SELECT * FROM inspections WHERE id=?", (inspection_id,)).fetchone()
        if row is None or (row["owner"] != owner and not can_review):
            raise WorkflowError("inspection_not_found", 404)
        return row

    def history(self, owner, can_review, limit, offset):
        with self.connect() as db:
            return [public(row) for row in db.execute("""
                SELECT * FROM inspections WHERE owner=? OR ?
                ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?
                """, (owner, can_review, limit, offset))]

    def detail(self, inspection_id, owner, can_review):
        with self.connect() as db:
            row = self._visible(db, inspection_id, owner, can_review)
            revisions = db.execute("""
                SELECT revision,reviewer,payload,created_at FROM reviews WHERE inspection_id=? ORDER BY revision
                """, (inspection_id,))
            reviews = [{**value, "payload": json.loads(value["payload"])} for value in map(dict, revisions)]
            return {**public(row), "reviews": reviews}

    def image(self, inspection_id, owner, can_review):
        with self.connect() as db:
            row = self._visible(db, inspection_id, owner, can_review)
            return db.execute("SELECT png FROM images WHERE sha256=?", (row["sha256"],)).fetchone()[0]

    def heatmap(self, inspection_id, owner, can_review):
        with self.connect() as db:
            self._visible(db, inspection_id, owner, can_review)
            asset = db.execute("SELECT * FROM heatmaps WHERE inspection_id=?", (inspection_id,)).fetchone()
            if asset is None:
                raise WorkflowError("heatmap_not_found", 404)
            return dict(asset)

    def review(self, inspection_id, reviewer, feedback, authorize):
        with self.connect(write=True) as db:
            row = self._visible(db, inspection_id, reviewer, True)
            if row["owner"] == reviewer:
                raise WorkflowError("self_review_forbidden", 403)
            if row["revision"] != feedback.expected_revision:
                raise WorkflowError("revision_conflict")
            authorize()
            revision = row["revision"] + 1
            payload = feedback.model_dump(exclude={"expected_revision"}, mode="json")
            timestamp = now()
            db.execute("INSERT INTO reviews VALUES (?,?,?,?,?)",
                       (inspection_id, revision, reviewer, json.dumps(payload), timestamp))
            db.execute("UPDATE inspections SET revision=?,verdict=? WHERE id=?",
                       (revision, feedback.verdict, inspection_id))
            return {"revision": revision, "reviewer": reviewer, "payload": payload, "created_at": timestamp}

    def analytics(self, after_time, after_id, limit, product, source):
        """Page anonymous inspection facts by last human update for downstream analytics."""
        with self.connect() as db:
            rows = db.execute("""
                SELECT i.id,i.product,i.source,i.created_at,i.revision,i.verdict,i.result,img.descriptor,
                       r.payload,r.created_at AS reviewed_at,COALESCE(r.created_at,i.created_at) AS updated_at
                FROM inspections i JOIN images img ON img.sha256=i.sha256
                LEFT JOIN reviews r ON r.inspection_id=i.id AND r.revision=i.revision
                WHERE (COALESCE(r.created_at,i.created_at),i.id)>(?,?)
                  AND (? IS NULL OR i.product=?) AND (? IS NULL OR i.source=?)
                ORDER BY updated_at,i.id LIMIT ?
                """, (after_time, after_id, product, product, source, source, limit)).fetchall()
        records = []
        for row in rows:
            result, gray, mean = json.loads(row["result"]), row["descriptor"][:64], row["descriptor"][64:67]
            brightness = sum(gray) / len(gray)
            contrast = (sum((value - brightness) ** 2 for value in gray) / len(gray)) ** 0.5
            payload = json.loads(row["payload"]) if row["payload"] else {}
            records.append({
                "id": row["id"], "product": row["product"], "source": row["source"], "created_at": row["created_at"],
                "updated_at": row["updated_at"], "revision": row["revision"], "verdict": row["verdict"],
                "defect_type": payload.get("defect_type"), "reviewed_at": row["reviewed_at"],
                "model": result["model"], "model_version": result["model_version"],
                "registry_version": result["registry_version"], "qualification": result["qualification"],
                "decision": result["decision"], "above_threshold": result["above_threshold"],
                "raw_score": result["raw_score"], "image_threshold": result["image_threshold"],
                "inference_ms": result["inference_ms"], "width": result["width"], "height": result["height"],
                "brightness": brightness, "contrast": contrast,
                "red": mean[0], "green": mean[1], "blue": mean[2],
            })
        return records

    # ------------------------------------------------------------------ video sessions (L15C.4B)
    @staticmethod
    def _video_public(row, *, detail=False):
        data = dict(row)
        record = json.loads(data.pop("record"))
        data["counts"], data["abstentions"] = record["counts"], record["abstentions"]
        data["analyses"], data["provenance"] = record["analyses"], record["provenance"]
        data["conformity_claimed"], data["scope"] = False, record["scope"]
        if detail:
            data["tracks"], data["events"], data["events_truncated"] = record["tracks"], record["events"], record["events_truncated"]
        return data

    def record_video(self, owner, record, fetched_from, authorize):
        """Persist one closed session record, once: same record again is a replay (200), a different record under the same id is a conflict."""
        with self.connect(write=True) as db:
            authorize()
            row = db.execute("SELECT * FROM video_sessions WHERE owner=? AND session_id=?", (owner, record["session_id"])).fetchone()
            if row is not None:
                if row["record_sha256"] != record["record_sha256"]:
                    raise WorkflowError("video_session_conflict")
                return self._video_public(row, detail=True), False
            stamp = now()
            counts = record["counts"]
            db.execute("""INSERT INTO video_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (record["session_id"], owner, record["origin"], record["source_declared"], record["declared_product"], record["started_at"], record["ended_at"], record["end_reason"],
                        record["frames_processed"], record["frames_dropped"], counts["unique_tracks_confirmed"], counts["exits"], record["record_sha256"], record["chain_head"],
                        record["provenance"]["detector_sha256"], record["provenance"]["tracker"], record["provenance"]["policy_version"], json.dumps(record, allow_nan=False), stamp, fetched_from))
            seq = 0
            for event in record["events"]:
                seq += 1
                db.execute("INSERT INTO video_events VALUES (?,?,?,?,?,?,?,?,?,?)", (owner, record["session_id"], seq, event["type"], event.get("id"), event.get("label"), event.get("frame"),
                           json.dumps({k: v for k, v in event.items() if k not in ("type", "id", "label", "frame", "seq")}), record["origin"], stamp))
            for track in record["tracks"]:  # abstentions and analyses are events too: MS05 reads one feed
                kind = "abstention" if track["outcome"] == "abstained" else "analysis" if track["analysis"]["status"] in ("done", "failed") else "eligible"
                seq += 1
                db.execute("INSERT INTO video_events VALUES (?,?,?,?,?,?,?,?,?,?)", (owner, record["session_id"], seq, kind, track["id"], track["label_final"], track["last_frame"],
                           json.dumps({"reason": track["route_reason"], "outcome": track["outcome"], "analysis": track["analysis"]}), record["origin"], stamp))
            row = db.execute("SELECT * FROM video_sessions WHERE owner=? AND session_id=?", (owner, record["session_id"])).fetchone()
            return self._video_public(row, detail=True), True

    def video_existing(self, owner, session_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM video_sessions WHERE owner=? AND session_id=?", (owner, session_id)).fetchone()
            return self._video_public(row, detail=True) if row is not None else None

    def video_ids(self, owner):
        with self.connect() as db:
            return {row[0] for row in db.execute("SELECT session_id FROM video_sessions WHERE owner=?", (owner,))}

    def video_history(self, owner, can_review, limit, offset, origin):
        with self.connect() as db:
            return [self._video_public(row) for row in db.execute("""
                SELECT * FROM video_sessions WHERE (owner=? OR ?) AND (? IS NULL OR origin=?)
                ORDER BY persisted_at DESC,session_id DESC LIMIT ? OFFSET ?""", (owner, can_review, origin, origin, limit, offset))]

    def video_detail(self, session_id, owner, can_review):
        with self.connect() as db:
            row = db.execute("SELECT * FROM video_sessions WHERE session_id=? AND (owner=? OR ?)", (session_id, owner, can_review)).fetchone()
            if row is None:
                raise WorkflowError("video_session_not_found", 404)
            return self._video_public(row, detail=True)

    def video_events(self, after_time, after_id, after_seq, limit, origin):
        """Page video events (all owners, anonymous: no owner column) for downstream analytics; `origin` keeps simulation and physical apart."""
        with self.connect() as db:
            rows = db.execute("""
                SELECT session_id,seq,type,track_id,label,frame,detail,origin,persisted_at FROM video_events
                WHERE (persisted_at,session_id,seq)>(?,?,?) AND (? IS NULL OR origin=?)
                ORDER BY persisted_at,session_id,seq LIMIT ?""", (after_time, after_id, after_seq, origin, origin, limit)).fetchall()
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in rows]

    def queue(self, product, source, limit, blocked):
        query = """
            SELECT i.id,i.product,i.margin,i.sha256,img.pixels_sha256,img.descriptor,
                   json_extract(i.result,'$.decision') AS decision
            FROM inspections i JOIN images img ON i.sha256=img.sha256
            WHERE i.product=? AND i.source=? AND {}
            ORDER BY {} LIMIT ?
        """
        with self.connect() as db:
            options = db.execute(query.format("(i.verdict IS NULL OR i.verdict='unresolved')", "i.margin,i.id"),
                                 (product, source, POOL_SIZE))
            labelled = db.execute(query.format("i.verdict IN ('defect','normal')", "i.created_at DESC,i.id"),
                                  (product, source, POOL_SIZE))
            return choose([row for row in options if row["sha256"] not in blocked], list(labelled), limit)

    def export(self, product, source, limit, blocked, authorize):
        authorize()
        with self.connect() as db:
            rows = db.execute("""
                SELECT i.id,i.product,i.source,i.sha256,i.result,i.revision,img.pixels_sha256,
                       r.payload,r.reviewer,r.created_at
                FROM inspections i JOIN images img ON img.sha256=i.sha256
                JOIN reviews r ON r.inspection_id=i.id AND r.revision=i.revision
                WHERE i.product=? AND i.source=? AND i.verdict IN ('defect','normal')
                ORDER BY r.created_at DESC,i.id
                """, (product, source))
            exports, seen = [], set()
            for row in rows:
                if row["sha256"] in blocked or row["pixels_sha256"] in seen:
                    continue
                seen.add(row["pixels_sha256"])
                model = json.loads(row["result"])
                exports.append({"inspection_id": row["id"], "product": row["product"], "source": row["source"],
                                "image_sha256": row["sha256"], "image_path": f"/ms01/v1/inspections/{row['id']}/image",
                                "revision": row["revision"], "reviewer": row["reviewer"],
                                "reviewed_at": row["created_at"],
                                "annotation": json.loads(row["payload"]), "l07_run_id": model["l07_run_id"]})
                if len(exports) == limit:
                    break
            return exports
