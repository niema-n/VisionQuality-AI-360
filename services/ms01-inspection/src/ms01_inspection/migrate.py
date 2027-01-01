"""Apply or reverse the inspection product constraint while the writer is stopped."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from .store import migrate_product_constraint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("direction", choices=("upgrade", "downgrade"))
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    path = args.database.resolve(strict=True)
    with closing(sqlite3.connect(path, timeout=8)) as db:
        migrate_product_constraint(db, downgrade=args.direction == "downgrade")


if __name__ == "__main__":
    main()
