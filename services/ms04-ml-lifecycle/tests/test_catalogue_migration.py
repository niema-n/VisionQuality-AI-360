"""The catalogue migration preserves entries across rollback and upgrade."""

import sqlite3
from contextlib import closing

from ms04_registry.products import migrate


def test_migrating_twice_preserves_custom_catalogue_entry():
    with closing(sqlite3.connect(":memory:")) as db:
        with db:
            migrate(db)
            db.execute("INSERT INTO products VALUES ('ceramic_cap','Ceramic Cap','experimental','custom')")
            migrate(db, "down")
            assert db.execute("PRAGMA user_version").fetchone() == (0,)
            migrate(db)
            migrate(db)
            assert db.execute("PRAGMA user_version").fetchone() == (1,)
            assert db.execute("SELECT mode FROM products WHERE code='ceramic_cap'").fetchone() == ("experimental",)
