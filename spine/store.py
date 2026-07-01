"""SQLite writer and connection helpers for the UAP spine.

Append-only: `write()` and `write_many()` only ever INSERT. There is no
update path -- provenance fields are immutable by construction.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable

from spine.schema import DDL, INDEX_DDL, TABLE_NAME, SpineRecord

DEFAULT_DB_PATH = Path("data/spine.db")

_COLUMNS = list(SpineRecord.model_fields.keys())
_INSERT_SQL = (
    f"INSERT INTO {TABLE_NAME} ({', '.join(_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in _COLUMNS)})"
)


class SpineStore:
    """Thin wrapper around a sqlite3 connection to the spine database."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)

    def create_schema(self) -> None:
        self.conn.execute(DDL)
        for stmt in INDEX_DDL:
            self.conn.execute(stmt)
        self.conn.commit()

    def write(self, record: SpineRecord) -> None:
        values = [getattr(record, col) for col in _COLUMNS]
        self.conn.execute(_INSERT_SQL, values)

    def write_many(self, records: Iterable[SpineRecord]) -> int:
        count = 0
        for record in records:
            self.write(record)
            count += 1
        self.conn.commit()
        return count

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "SpineStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def main() -> None:
    with SpineStore() as store:
        store.create_schema()
    print(f"schema created at {DEFAULT_DB_PATH}")


if __name__ == "__main__":
    main()
