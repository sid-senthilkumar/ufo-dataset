"""Build a static HTML visualization of the spine database.

Reads data/spine.db, writes viz/out/index.html. No server-side rendering
at view time -- serve the output dir with any static file server.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from spine.schema import TABLE_NAME
from spine.store import DEFAULT_DB_PATH

TEMPLATE_DIR = Path(__file__).parent / "templates"
OUT_PATH = Path(__file__).parent / "out" / "index.html"


def _fetch_counts(conn: sqlite3.Connection) -> tuple[int, list[dict]]:
    total = conn.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
    rows = conn.execute(
        f"SELECT source, COUNT(*) AS n FROM {TABLE_NAME} GROUP BY source ORDER BY n DESC"
    ).fetchall()
    return total, [{"source": r[0], "count": r[1]} for r in rows]


def _fetch_markers(conn: sqlite3.Connection, limit: int = 20000) -> list[dict]:
    rows = conn.execute(
        f"""SELECT id, event_time, source, latitude, longitude, original_text
            FROM {TABLE_NAME}
            WHERE latitude IS NOT NULL AND longitude IS NOT NULL
            LIMIT ?""",
        (limit,),
    ).fetchall()
    markers = []
    for r in rows:
        text = (r[5] or "")[:200]
        markers.append(
            {
                "id": r[0],
                "event_time": r[1],
                "source": r[2],
                "lat": r[3],
                "lon": r[4],
                "text": text,
            }
        )
    return markers


def _fetch_yearly_histogram(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        f"""SELECT substr(event_time, 1, 4) AS year, COUNT(*)
            FROM {TABLE_NAME}
            WHERE event_time IS NOT NULL AND length(event_time) >= 4
            GROUP BY year
            ORDER BY year"""
    ).fetchall()
    return {"labels": [r[0] for r in rows], "counts": [r[1] for r in rows]}


def _fetch_worked_example(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute(
        f"""SELECT id, event_time, time_precision, latitude, longitude,
                   location_uncertainty_km, geocode_method, geocode_confidence,
                   source, source_record_id, original_text, fetched_at, extra
            FROM {TABLE_NAME}
            WHERE original_text IS NOT NULL AND length(original_text) > 50
                  AND latitude IS NOT NULL
            LIMIT 1"""
    ).fetchone()
    if row is None:
        return None
    cols = [
        "id", "event_time", "time_precision", "latitude", "longitude",
        "location_uncertainty_km", "geocode_method", "geocode_confidence",
        "source", "source_record_id", "original_text", "fetched_at", "extra",
    ]
    return dict(zip(cols, row))


def build(db_path: Path = DEFAULT_DB_PATH, out_path: Path = OUT_PATH) -> Path:
    conn = sqlite3.connect(db_path)
    try:
        total, source_breakdown = _fetch_counts(conn)
        markers = _fetch_markers(conn)
        histogram = _fetch_yearly_histogram(conn)
        worked_example = _fetch_worked_example(conn)
    finally:
        conn.close()

    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))
    template = env.get_template("index.html.j2")
    html = template.render(
        total=total,
        source_breakdown=source_breakdown,
        markers_json=json.dumps(markers),
        histogram_json=json.dumps(histogram),
        worked_example=worked_example,
        worked_example_json=json.dumps(worked_example, indent=2) if worked_example else None,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html)
    return out_path


def main() -> None:
    path = build()
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
