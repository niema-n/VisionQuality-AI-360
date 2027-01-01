"""Persist scoped conversation history while keeping business data turn-local."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from .contracts import Problem

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations(
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS conversation_owner ON conversations(owner, updated_at DESC);
CREATE TABLE IF NOT EXISTS turns(
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    message TEXT NOT NULL,
    reply TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(conversation_id, sequence)
);
"""
VISIBLE = "id, title, created_at, updated_at"


def now():
    return datetime.now(UTC).isoformat()


class Store:
    def __init__(self, path):
        self.path = path
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=4)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    def ready(self):
        with self.connection() as db:
            db.execute("SELECT id FROM conversations LIMIT 1").fetchone()

    def list(self, owner):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                f"SELECT {VISIBLE} FROM conversations WHERE owner=? ORDER BY updated_at DESC, id LIMIT 50", (owner,)
            )]

    def create(self, owner, title):
        identifier, timestamp = str(uuid4()), now()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM conversations WHERE owner=?", (owner,)).fetchone()[0] >= 50:
                raise Problem(409, "conversation_limit_reached")
            db.execute("INSERT INTO conversations VALUES (?,?,?,?,?,0)",
                       (identifier, owner, title, timestamp, timestamp))
        return {"id": identifier, "title": title, "created_at": timestamp, "updated_at": timestamp}

    @staticmethod
    def owned(db, owner, identifier):
        row = db.execute(f"SELECT {VISIBLE}, revision FROM conversations WHERE owner=? AND id=?",
                         (owner, identifier)).fetchone()
        if row is None:
            raise Problem(404, "conversation_not_found")
        return dict(row)

    def history(self, owner, identifier):
        with self.connection() as db:
            db.execute("BEGIN")
            conversation = self.owned(db, owner, identifier)
            conversation.pop("revision")
            rows = db.execute("SELECT sequence,message,reply,created_at FROM turns WHERE conversation_id=? "
                              "ORDER BY sequence", (identifier,))
            return {**conversation, "turns": [{**dict(row), "reply": json.loads(row["reply"])} for row in rows]}

    def context(self, owner, identifier):
        with self.connection() as db:
            db.execute("BEGIN")
            revision = self.owned(db, owner, identifier)["revision"]
            if revision >= 100:
                raise Problem(409, "turn_limit_reached")
            rows = db.execute("SELECT reply FROM turns WHERE conversation_id=? ORDER BY sequence DESC LIMIT 4",
                              (identifier,)).fetchall()
            references = {}
            for row in rows:
                for source in json.loads(row["reply"])["sources"]:
                    route = urlsplit(source["route"])
                    product = parse_qs(route.query).get("product")
                    if source["service"] == "ms05" and product:
                        references.setdefault("produit_recent", product[0])
                    if source["tool"] == "inspection":
                        references.setdefault("inspection_recente", route.path.rsplit("/", 1)[-1])
            return revision, references

    def append(self, owner, identifier, revision, message, result):
        record = result.model_dump(exclude={"facts"}, mode="json")
        if result.facts:
            record["answer"] = "Les données de ce tour sont consultables auprès des sources indiquées."
        timestamp = now()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.owned(db, owner, identifier)["revision"] != revision:
                raise Problem(409, "conversation_advanced")
            db.execute("UPDATE conversations SET revision=revision+1, updated_at=? WHERE id=?", (timestamp, identifier))
            db.execute("INSERT INTO turns VALUES (?,?,?,?,?)",
                       (identifier, revision + 1, message, json.dumps(record, allow_nan=False), timestamp))

    def delete(self, owner, identifier):
        with self.connection() as db:
            if db.execute("DELETE FROM conversations WHERE id=? AND owner=?", (identifier, owner)).rowcount != 1:
                raise Problem(404, "conversation_not_found")
