"""Smoke tests for the spine schema, HF mirror adapter, and viz build.

These run against a temp SQLite DB fed by tests/fixtures/sample_hf_rows.jsonl
rather than data/spine.db, so they don't depend on `make fetch` having
succeeded (see README `## Encountered` -- huggingface.co is unreachable in
some sandboxed environments).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from adapters.hf_mirror import SOURCE_TAG, ingest_hf_mirror
from spine.schema import DDL, TABLE_NAME
from spine.store import SpineStore
from viz.build import build as build_viz

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_hf_rows.jsonl"

EXPECTED_COLUMNS = {
    "id": ("TEXT", 1),
    "event_time": ("TEXT", 0),
    "time_precision": ("TEXT", 1),
    "latitude": ("REAL", 0),
    "longitude": ("REAL", 0),
    "location_uncertainty_km": ("REAL", 0),
    "geocode_method": ("TEXT", 1),
    "geocode_confidence": ("TEXT", 1),
    "source": ("TEXT", 1),
    "source_record_id": ("TEXT", 1),
    "original_text": ("TEXT", 1),
    "fetched_at": ("TEXT", 1),
    "extra": ("TEXT", 0),
}


@pytest.fixture()
def store(tmp_path) -> SpineStore:
    s = SpineStore(tmp_path / "spine.db")
    s.create_schema()
    yield s
    s.close()


@pytest.fixture()
def ingested_store(store: SpineStore) -> SpineStore:
    ingest_hf_mirror(FIXTURE_PATH, store)
    return store


def test_schema_matches_ddl(store: SpineStore):
    cur = store.conn.execute(f"PRAGMA table_info({TABLE_NAME})")
    columns = {row[1]: (row[2], row[3]) for row in cur.fetchall()}
    assert set(columns) == set(EXPECTED_COLUMNS)
    for name, (col_type, notnull) in EXPECTED_COLUMNS.items():
        assert columns[name] == (col_type, notnull), f"mismatch on column {name}"

    pk_cols = [row[1] for row in store.conn.execute(f"PRAGMA table_info({TABLE_NAME})") if row[5] == 1]
    assert pk_cols == ["id"]

    indexes = {row[1] for row in store.conn.execute(f"PRAGMA index_list({TABLE_NAME})")}
    assert f"idx_{TABLE_NAME}_event_time" in indexes
    assert f"idx_{TABLE_NAME}_source" in indexes
    assert f"idx_{TABLE_NAME}_lat_lon" in indexes


def test_ingest_populates_rows(ingested_store: SpineStore):
    count = ingested_store.conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
    assert count == 10


def test_original_text_non_null(ingested_store: SpineStore):
    rows = ingested_store.conn.execute(f"SELECT original_text FROM {TABLE_NAME}").fetchall()
    assert rows
    assert all(r[0] is not None and r[0] != "" for r in rows)


def test_source_and_source_record_id_non_null(ingested_store: SpineStore):
    rows = ingested_store.conn.execute(
        f"SELECT source, source_record_id FROM {TABLE_NAME}"
    ).fetchall()
    assert rows
    assert all(r[0] is not None for r in rows)
    assert all(r[1] is not None for r in rows)
    assert all(r[0] == SOURCE_TAG for r in rows)


def test_fetched_at_parses_iso8601(ingested_store: SpineStore):
    rows = ingested_store.conn.execute(f"SELECT fetched_at FROM {TABLE_NAME}").fetchall()
    assert rows
    for (fetched_at,) in rows:
        datetime.fromisoformat(fetched_at)


def test_ids_unique(ingested_store: SpineStore):
    rows = ingested_store.conn.execute(f"SELECT id FROM {TABLE_NAME}").fetchall()
    ids = [r[0] for r in rows]
    assert len(ids) == len(set(ids))


def test_second_ingest_run_appends_not_mutates(ingested_store: SpineStore):
    before = ingested_store.conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
    ingest_hf_mirror(FIXTURE_PATH, ingested_store)
    after = ingested_store.conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
    assert after == before * 2


def test_viz_build_contains_record_count(ingested_store: SpineStore, tmp_path):
    out_path = tmp_path / "index.html"
    build_viz(db_path=ingested_store.db_path, out_path=out_path)
    assert out_path.exists()
    assert out_path.stat().st_size > 0
    html = out_path.read_text()
    total = ingested_store.conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
    assert str(total) in html
