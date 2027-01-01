"""Product catalogue migration and local operator administration."""

import argparse
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

PRODUCT_CODE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


class ProductConflict(ValueError):
    """A catalogue code already belongs to a different product definition."""


def add_product(db, code, name, origin):
    name = name.strip()
    if (not PRODUCT_CODE.fullmatch(code) or code in {"auto", "unknown"} or not 1 <= len(name) <= 100
            or origin not in {"custom", "mvtec_ad"}):
        raise ValueError("Invalid product definition")
    existing = db.execute("SELECT name,mode,origin FROM products WHERE code=?", (code,)).fetchone()
    if existing is None:
        db.execute("INSERT INTO products VALUES (?,?,'experimental',?)", (code, name, origin))
    elif tuple(existing) != (name, "experimental", origin):
        raise ProductConflict("Product already exists with a different policy")
    return {"code": code, "name": name, "mode": "experimental", "origin": origin, "recognition": None}


def migrate(db, direction="up"):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, 1):
        raise ValueError("Unsupported governance schema")
    if direction == "down" and version == 1:
        db.execute("ALTER TABLE products RENAME TO products_preserved")
        db.execute("PRAGMA user_version=0")
    if direction == "up" and version == 0:
        archived = db.execute("SELECT 1 FROM sqlite_master WHERE name='products_preserved'").fetchone()
        if archived:
            db.execute("ALTER TABLE products_preserved RENAME TO products")
        else:
            db.execute("""CREATE TABLE products(code TEXT PRIMARY KEY, name TEXT NOT NULL,
                       mode TEXT NOT NULL CHECK(mode IN ('experimental','diagnostic')),
                       origin TEXT NOT NULL CHECK(origin IN ('custom','mvtec_ad')))""")
            rows = json.loads(Path(__file__).with_name("products.json").read_text(encoding="utf-8"))
            db.executemany("INSERT INTO products VALUES (:code,:name,:mode,:origin)", rows)
        db.execute("PRAGMA user_version=1")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("upgrade")
    sub.add_parser("downgrade")
    add = sub.add_parser("add")
    add.add_argument("code")
    add.add_argument("name")
    add.add_argument("--origin", choices=("custom", "mvtec_ad"), default="custom")
    args = parser.parse_args()
    with closing(sqlite3.connect(args.database, timeout=8)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            migrate(db, "down" if args.action == "downgrade" else "up")
            if args.action == "add":
                add_product(db, args.code, args.name, args.origin)


if __name__ == "__main__":
    main()
