"""Transactional governance records independent of the MLflow registry."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .products import migrate

ENVIRONMENTS = {"experimental", "production"}
SERVING_ALGORITHMS = {"patchcore", "padim"}
TABLES = """
CREATE TABLE IF NOT EXISTS versions (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, version INTEGER NOT NULL CHECK(version > 0),
    product TEXT NOT NULL, algorithm TEXT NOT NULL, sha256 TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('REGISTERED','EVALUATED','CANDIDATE','APPROVED','DEPLOYED','RETIRED')),
    fixture INTEGER NOT NULL CHECK(fixture IN (0,1)),
    evidence TEXT NOT NULL, UNIQUE(name, version)
);
CREATE TABLE IF NOT EXISTS approvals (
    model_id TEXT NOT NULL REFERENCES versions(id), environment TEXT NOT NULL,
    actor TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY(model_id, environment)
);
CREATE TABLE IF NOT EXISTS deployments (
    product TEXT NOT NULL, environment TEXT NOT NULL, generation INTEGER NOT NULL,
    model_id TEXT REFERENCES versions(id), previous_id TEXT REFERENCES versions(id),
    actor TEXT NOT NULL, reason TEXT NOT NULL, kind TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY(product, environment, generation)
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, model_id TEXT NOT NULL REFERENCES versions(id),
    action TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL
);
"""


class GovernanceError(Exception):
    def __init__(self, code: str, status: int = 409) -> None:
        super().__init__(code)
        self.code, self.status = code, status


def now() -> str:
    return datetime.now(UTC).isoformat()


class Governance:
    def __init__(self, path: Path, *, qualification: bool = False):
        self.path, self.qualification = path, qualification
        with closing(sqlite3.connect(path, timeout=8)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(TABLES)
        with self.connect(write=True) as db:
            migrate(db)

    @contextmanager
    def connect(self, *, write=False):
        db = sqlite3.connect(self.path, timeout=8, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _version(db, model_id):
        row = db.execute("SELECT * FROM versions WHERE id=?", (model_id,)).fetchone()
        if row is None:
            raise GovernanceError("model_not_found", 404)
        return dict(row)

    @staticmethod
    def _event(db, model_id, action, actor, reason):
        db.execute("INSERT INTO history(model_id,action,actor,reason,at) VALUES (?,?,?,?,?)",
                   (model_id, action, actor, reason, now()))

    def _transition(self, db, model, next_state, predecessors, actor, reason):
        if model["status"] not in predecessors:
            raise GovernanceError("invalid_transition")
        db.execute("UPDATE versions SET status=? WHERE id=?", (next_state, model["id"]))
        self._event(db, model["id"], next_state, actor, reason)
        model["status"] = next_state

    def ingest(self, metadata: dict, register: Callable[[dict], int]) -> int:
        """Serialize enrollment across importers and heal an interrupted remote creation."""
        model_id = metadata["l07_run_id"]
        fixture = bool(metadata.get("qualification_fixture")
                       or self.qualification and metadata["product"] == "bottle" and metadata["algorithm"] == "padim")
        encoded = json.dumps(metadata, sort_keys=True, allow_nan=False)
        with self.connect(write=True) as db:
            if db.execute("SELECT 1 FROM products WHERE code=?", (metadata["product"],)).fetchone() is None:
                raise GovernanceError("unknown_product", 404)
            current = db.execute("SELECT * FROM versions WHERE id=?", (model_id,)).fetchone()
            if current and (current["evidence"] != encoded or current["fixture"] != fixture):
                raise GovernanceError("immutable_enrollment_conflict")
            version = register(metadata)
            if current:
                if current["version"] != version:
                    raise GovernanceError("registry_version_conflict")
                return version
            db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?,?)",
                       (model_id, metadata["name"], version, metadata["product"], metadata["algorithm"],
                        metadata["model_sha256"], "REGISTERED", fixture, encoded))
            self._event(db, model_id, "REGISTERED", "registry-import", "Verified training artifact")
            model = self._version(db, model_id)
            self._transition(db, model, "EVALUATED", {"REGISTERED"}, "registry-import",
                             "Verified independent partition")
            if metadata["candidate"] or fixture and self.qualification:
                reason = "Qualification fixture" if fixture else "Experimental scientific candidate"
                self._transition(db, model, "CANDIDATE", {"EVALUATED"}, "registry-import", reason)
            return version

    @staticmethod
    def _public(model):
        data = dict(model)
        data["evidence"] = json.loads(data["evidence"])
        data["fixture"] = bool(data["fixture"])
        return data

    def list(self):
        with self.connect() as db:
            return [self._public(row) for row in db.execute("SELECT * FROM versions ORDER BY product,algorithm")]

    def products(self):
        with self.connect() as db:
            products = [dict(row) for row in db.execute("SELECT * FROM products ORDER BY code")]
            for product in products:
                latest = self._latest(db, product["code"], "experimental")
                product["recognition"] = None
                if latest and latest["model_id"]:
                    model = self._public(self._version(db, latest["model_id"]))
                    if model["status"] == "DEPLOYED" and (not model["fixture"] or self.qualification):
                        product["recognition"] = model["evidence"].get("recognition")
            return products

    def version(self, model_id):
        with self.connect() as db:
            return self._public(self._version(db, model_id))

    def events(self, model_id):
        with self.connect() as db:
            self._version(db, model_id)
            return [dict(row) for row in db.execute(
                "SELECT action,actor,reason,at FROM history WHERE model_id=? ORDER BY id", (model_id,),
            )]

    def approve(self, model_id, environment, actor, reason, authorize):
        with self.connect(write=True) as db:
            model = self._version(db, model_id)
            self._environment(environment)
            if model["status"] != "CANDIDATE":
                raise GovernanceError("invalid_transition")
            authorize()
            self._transition(db, model, "APPROVED", {"CANDIDATE"}, actor, reason)
            db.execute("INSERT INTO approvals VALUES (?,?,?,?,?)", (model_id, environment, actor, reason, now()))
            return self._public(model)

    @staticmethod
    def _environment(environment):
        if environment not in ENVIRONMENTS:
            raise GovernanceError("unknown_environment", 404)
        if environment == "production":
            raise GovernanceError("independent_confirmation_required")

    @staticmethod
    def _latest(db, product, environment):
        if (environment not in ENVIRONMENTS
                or db.execute("SELECT 1 FROM products WHERE code=?", (product,)).fetchone() is None):
            raise GovernanceError("unknown_deployment_target", 404)
        return db.execute(
            "SELECT * FROM deployments WHERE product=? AND environment=? ORDER BY generation DESC LIMIT 1",
            (product, environment),
        ).fetchone()

    def _eligible(self, db, model, environment):
        product = db.execute("SELECT mode FROM products WHERE code=?", (model["product"],)).fetchone()
        if (model["status"] not in {"APPROVED", "DEPLOYED"} or model["algorithm"] not in SERVING_ALGORITHMS
                or product is None or product["mode"] != "experimental"
                or (model["fixture"] and not self.qualification)):
            raise GovernanceError("model_not_eligible")
        approval = db.execute("SELECT actor FROM approvals WHERE model_id=? AND environment=?",
                              (model["id"], environment)).fetchone()
        if approval is None:
            raise GovernanceError("approval_required")
        return approval["actor"]

    def _append(self, db, product, environment, generation, target, previous, kind, actor, reason):
        event = {"product": product, "environment": environment, "generation": generation, "model_id": target,
                 "previous_id": previous, "actor": actor, "reason": reason, "kind": kind, "at": now()}
        db.execute("INSERT INTO deployments VALUES (:product,:environment,:generation,:model_id,:previous_id,"
                   ":actor,:reason,:kind,:at)", event)
        return event

    def select(self, model_id, product, environment, expected, actor, reason, authorize, verify, *, rollback=False):
        self._environment(environment)
        # Read/verify outside the write lock. Re-check all mutable conditions and the live session inside it.
        with self.connect() as db:
            model, previous, generation = self._selection(db, model_id, product, environment, expected, actor, rollback)
        verify(self._public(model))
        with self.connect(write=True) as db:
            model, previous, generation = self._selection(db, model_id, product, environment, expected, actor, rollback)
            authorize()
            if previous:
                old = self._version(db, previous)
                if old["status"] == "DEPLOYED":
                    self._transition(db, old, "APPROVED", {"DEPLOYED"}, actor, "Replaced")
            self._transition(db, model, "DEPLOYED", {"APPROVED"}, actor, reason)
            return self._append(db, product, environment, generation + 1, model_id, previous,
                                "rollback" if rollback else "deployment", actor, reason)

    def _selection(self, db, model_id, product, environment, expected, actor, rollback):
        latest = self._latest(db, product, environment)
        previous, generation = (latest["model_id"], latest["generation"]) if latest else (None, 0)
        if expected != generation:
            raise GovernanceError("generation_conflict")
        if model_id == previous:
            raise GovernanceError("already_selected")
        model = self._version(db, model_id)
        if model["product"] != product:
            raise GovernanceError("product_mismatch")
        if self._eligible(db, model, environment) == actor:
            raise GovernanceError("separation_of_duties", 403)
        if rollback and db.execute("""SELECT 1 FROM deployments WHERE product=? AND environment=? AND model_id=?""",
                                   (product, environment, model_id)).fetchone() is None:
            raise GovernanceError("rollback_target_not_previously_selected")
        return model, previous, generation

    def retire(self, model_id, actor, reason, authorize):
        with self.connect(write=True) as db:
            model = self._version(db, model_id)
            latest = self._latest(db, model["product"], "experimental")
            authorize()
            self._transition(db, model, "RETIRED", {"EVALUATED", "CANDIDATE", "APPROVED", "DEPLOYED"}, actor, reason)
            if latest and latest["model_id"] == model_id:
                self._append(db, model["product"], "experimental", latest["generation"] + 1, None,
                             model_id, "retirement", actor, reason)
            return self._public(model)

    def deployments(self, product, environment):
        with self.connect() as db:
            self._latest(db, product, environment)
            return [dict(row) for row in db.execute(
                "SELECT * FROM deployments WHERE product=? AND environment=? ORDER BY generation DESC",
                (product, environment),
            )]

    def resolve(self, product, environment):
        with self.connect() as db:
            latest = self._latest(db, product, environment)
            allowed = [row[0] for row in db.execute(
                """SELECT DISTINCT d.model_id FROM deployments d JOIN versions v ON v.id=d.model_id
                   JOIN approvals a ON a.model_id=v.id AND a.environment=d.environment
                   WHERE d.product=? AND d.environment=? AND v.status IN ('APPROVED','DEPLOYED')
                   AND (v.fixture=0 OR ?) AND v.algorithm IN ('patchcore','padim')
                   ORDER BY d.model_id""",
                (product, environment, int(self.qualification)),
            )]
            target = None
            if latest and latest["model_id"] in allowed and environment == "experimental":
                model = self._version(db, latest["model_id"])
                target = {key: model[key] for key in ("id", "name", "version", "sha256", "algorithm")}
                serving = json.loads(model["evidence"]).get("serving")
                if serving is not None:
                    target["serving"] = serving
            return {"generation": latest["generation"] if latest else 0, "target": target,
                    "allowed": allowed if environment == "experimental" else []}

    def weight_record(self, model_id):
        with self.connect() as db:
            model = self._version(db, model_id)
            self._eligible(db, model, "experimental")
            if db.execute("SELECT 1 FROM deployments WHERE model_id=? AND environment='experimental'",
                          (model_id,)).fetchone() is None:
                raise GovernanceError("model_not_selected", 403)
            return self._public(model)
