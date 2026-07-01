"""Adapter for HF mirror `cjc0013/Ufo_data_clustered`.

Fetch and ingest are separate on purpose: `fetch_raw` pulls from the network
once and persists to data/raw/, `ingest_hf_mirror` reads only from disk so
re-ingestion never re-hits the network. See HANDOFF_CHECKPOINT_001.md for
the field mapping and the adapter contract this must satisfy.

Adapter isolation: this module knows nothing about other sources, does not
dedupe, does not resolve identity, does not cross-reference, and does not
mutate any field on a second run (each run mints new spine ids).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from spine.schema import SpineRecord
from spine.store import SpineStore

DATASET_ID = "cjc0013/Ufo_data_clustered"
SOURCE_TAG = "hf_mirror_cjc0013"
DEFAULT_RAW_PATH = Path("data/raw/hf_mirror_cjc0013.jsonl")

# Fields consumed directly by the spine mapping; everything else in a raw
# row lands in `extra` verbatim.
_MAPPED_FIELDS = {"uid", "t_utc", "lat", "lon", "text", "src"}


@dataclass
class IngestReport:
    read: int
    written: int
    skipped: int
    errors: int


def fetch_raw(raw_path: Path = DEFAULT_RAW_PATH) -> int:
    """Load DATASET_ID via the `datasets` library and persist raw rows to
    `raw_path` as JSONL. Requires network access to huggingface.co.

    Returns the number of rows written.
    """
    from datasets import load_dataset

    ds = load_dataset(DATASET_ID)
    split = next(iter(ds.values())) if hasattr(ds, "values") else ds

    raw_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(raw_path, "w") as f:
        for row in split:
            f.write(json.dumps(row) + "\n")
            count += 1
    return count


def ingest_hf_mirror(raw_path: Path, store: SpineStore) -> IngestReport:
    """Read raw HF mirror file, emit canonical spine records via store.write().

    Does not query existing spine records, does not dedupe, does not
    cross-reference other sources, and does not fetch from the network.
    """
    fetched_at = datetime.now(timezone.utc).isoformat()

    read = 0
    written = 0
    skipped = 0
    errors = 0

    with open(raw_path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            read += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                errors += 1
                continue

            if "uid" not in row or "text" not in row:
                skipped += 1
                continue

            extra = {k: v for k, v in row.items() if k not in _MAPPED_FIELDS}
            if "src" in row:
                extra["original_src"] = row["src"]

            record = SpineRecord(
                id=str(uuid.uuid4()),
                event_time=row.get("t_utc"),
                time_precision="hour" if row.get("t_utc") else "unknown",
                latitude=row.get("lat"),
                longitude=row.get("lon"),
                location_uncertainty_km=None,
                geocode_method="mirror_geocoded" if row.get("lat") is not None else "unknown",
                geocode_confidence="medium" if row.get("lat") is not None else "unknown",
                source=SOURCE_TAG,
                source_record_id=str(row["uid"]),
                original_text=row.get("text") or "",
                fetched_at=fetched_at,
                extra=json.dumps(extra) if extra else None,
            )
            store.write(record)
            written += 1

    store.conn.commit()
    return IngestReport(read=read, written=written, skipped=skipped, errors=errors)


def fetch_main() -> None:
    count = fetch_raw()
    print(f"fetched {count} rows to {DEFAULT_RAW_PATH}")


def ingest_main() -> None:
    with SpineStore() as store:
        report = ingest_hf_mirror(DEFAULT_RAW_PATH, store)
    print(report)


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        fetch_main()
    else:
        ingest_main()
