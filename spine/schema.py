"""Canonical UAP spine schema: the fixed record shape every adapter maps into.

See HANDOFF_CHECKPOINT_001.md for the frozen design contract. Do not add
fields here to accommodate a single source's shape -- source-specific data
goes in `extra`.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel

TimePrecision = Literal["second", "minute", "hour", "day", "month", "year", "unknown"]
GeocodeConfidence = Literal["high", "medium", "low", "unknown"]

TABLE_NAME = "uap_spine"

DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
    id                      TEXT    NOT NULL PRIMARY KEY,
    event_time              TEXT,
    time_precision          TEXT    NOT NULL,
    latitude                REAL,
    longitude               REAL,
    location_uncertainty_km REAL,
    geocode_method          TEXT    NOT NULL,
    geocode_confidence      TEXT    NOT NULL,
    source                  TEXT    NOT NULL,
    source_record_id        TEXT    NOT NULL,
    original_text           TEXT    NOT NULL,
    fetched_at              TEXT    NOT NULL,
    extra                   TEXT
);
"""

INDEX_DDL = [
    f"CREATE INDEX IF NOT EXISTS idx_{TABLE_NAME}_event_time ON {TABLE_NAME} (event_time);",
    f"CREATE INDEX IF NOT EXISTS idx_{TABLE_NAME}_source ON {TABLE_NAME} (source);",
    f"CREATE INDEX IF NOT EXISTS idx_{TABLE_NAME}_lat_lon ON {TABLE_NAME} (latitude, longitude);",
]


class SpineRecord(BaseModel):
    """One canonical UAP sighting record. Immutable fields (id, source,
    source_record_id, original_text, fetched_at) are locked at write time --
    no updates, ever."""

    id: str
    event_time: Optional[str] = None
    time_precision: TimePrecision = "unknown"
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    location_uncertainty_km: Optional[float] = None
    geocode_method: str = "unknown"
    geocode_confidence: GeocodeConfidence = "unknown"
    source: str
    source_record_id: str
    original_text: str
    fetched_at: str
    extra: Optional[str] = None
