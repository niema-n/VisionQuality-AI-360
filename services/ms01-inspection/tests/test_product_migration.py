"""Exercise rollback with retained data and an unsupported new product."""

import sqlite3
from contextlib import closing

import pytest

from ms01_inspection.store import Store, migrate_product_constraint


def test_product_schema_is_reversible_until_new_product_history_exists(tmp_path):
    path = tmp_path / "workflow.db"
    store = Store(path)
    with store.connect(write=True) as db:
        db.execute("INSERT INTO images VALUES ('hash','pixels',X'00',X'00')")
        db.execute("""INSERT INTO inspections VALUES ('old','owner','key','bottle','qualification',
                   'hash','{}',0,'timestamp',1,'normal')""")
        db.execute("INSERT INTO reviews VALUES ('old',1,'reviewer','{}','timestamp')")
    with closing(sqlite3.connect(path)) as db:
        migrate_product_constraint(db, downgrade=True)
        migrate_product_constraint(db)
        assert db.execute("SELECT inspection_id FROM reviews").fetchone() == ("old",)
        with db:
            db.execute("UPDATE inspections SET product='ceramic_cap'")
        with pytest.raises(sqlite3.IntegrityError):
            migrate_product_constraint(db, downgrade=True)
        assert db.execute("SELECT product FROM inspections").fetchone() == ("ceramic_cap",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
