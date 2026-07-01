# Claude Code Handoff — UAP Spine Checkpoint 001

You are Claude Code, executing on a DGX Spark (aarch64, Ubuntu). This doc is your single source of truth for the build. It is self-contained — do not go looking for other project docs.

## What you are building

The first runnable slice of the UAP anomaly dataset spine: schema, one source adapter, local SQLite store, static HTML visualization, and end-to-end tests. This is Checkpoint 001 of a larger project.

## Meta-instructions (read first)

- Build strictly what this doc specifies. If something below is ambiguous or turns out wrong (e.g. the HF dataset's file format differs from expected, a dep fails on aarch64, etc.), **stop and add a note to the README under an `## Encountered` section**. Do not silently work around surprises. The point of a checkpoint is that surprises are visible on pickup.
- Do not add dependencies beyond what `pyproject.toml` specifies without a note in the README.
- Commit frequently — one commit per make target that passes its test.
- Do not attempt to solve the open forks listed at the bottom of this doc. They are explicitly deferred.
- Do not build features that are not in the "Tonight's deliverable" section. Scope creep is the failure mode here.

---

## Architecture principles (frozen — do not violate)

These are the design contracts of the project. Every implementation decision below is downstream of them.

**1. Spine as canonical schema.** Every source adapter maps into one fixed record shape. If a source doesn't fit, its extras go in an `extra` JSON blob. The spine itself does not change to accommodate new sources.

**2. Append-only, provenance immutable.** Every ingested record locks `source`, `source_record_id`, `original_text`, `fetched_at` at write time. No overwrites, ever. Records about the same real-world event from different sources land as separate rows.

**3. Uncertainty as first-class fields.** Every fuzzy field gets a companion field naming how it was derived and how much to trust it (`time_precision`, `geocode_method`, `geocode_confidence`, `location_uncertainty_km`).

**4. Environmental context = on-demand join, not backfill.** Weather / RF / flight / seismic data is NOT written into spine records. It's a join function against `event_time + lat/lon`, called when needed. Do not build any environmental joining in this checkpoint; it's out of scope.

**5. Adapter isolation.** Each adapter reads exactly one source. Knows nothing about other sources. Does NOT dedupe. Does NOT resolve identity. Does NOT cross-reference.

---

## Tonight's deliverable

A repo, running on the Spark, that:

1. Defines the canonical spine (pydantic + SQL DDL).
2. Ingests source #1 (HF mirror `cjc0013/Ufo_data_clustered`) into a local SQLite database with provenance and uncertainty fields populated.
3. Renders a static HTML page: map of sightings, source breakdown, temporal histogram, one worked-example record with the full provenance chain visible.
4. Ships a README naming NUFORC-raw and Blue Book as the next two adapters, with the open design questions their absence forces.

## Repo layout

```
uap-spine/
├── README.md
├── pyproject.toml               # managed by uv; deps: pydantic, jinja2, tqdm, datasets
├── uv.lock                      # committed — the reproducibility artifact
├── spine/
│   ├── __init__.py
│   ├── schema.py                # pydantic model + DDL
│   └── store.py                 # sqlite writer, connection helpers
├── adapters/
│   ├── __init__.py
│   └── hf_mirror.py             # HF cjc0013/Ufo_data_clustered → spine
├── viz/
│   ├── build.py                 # queries store, renders static HTML
│   ├── templates/
│   │   └── index.html.j2        # leaflet + chartjs, all inline
│   └── out/                     # generated site lands here
├── data/
│   ├── raw/                     # downloaded source files land here
│   └── spine.db                 # sqlite output
├── tests/
│   └── test_end_to_end.py       # smoke tests, see "Test plan"
└── Makefile                     # make schema | ingest | viz | test | all
```

---

## Canonical spine schema

The frozen contract every adapter emits.

| field | type | nullable | notes |
|---|---|---|---|
| `id` | text (uuid4) | no | assigned at ingestion |
| `event_time` | text (ISO8601 UTC) | yes | best-known event time |
| `time_precision` | text | no | one of: `second`, `minute`, `hour`, `day`, `month`, `year`, `unknown` |
| `latitude` | real | yes | |
| `longitude` | real | yes | |
| `location_uncertainty_km` | real | yes | |
| `geocode_method` | text | no | e.g. `source_provided`, `mirror_geocoded`, `city_centroid`, `unknown` |
| `geocode_confidence` | text | no | `high` / `medium` / `low` / `unknown` |
| `source` | text | no | our source tag, e.g. `hf_mirror_cjc0013`, `nuforc_raw`, `bluebook`, `aaro` |
| `source_record_id` | text | no | id in the source's own namespace |
| `original_text` | text | no | verbatim narrative from source |
| `fetched_at` | text (ISO8601 UTC) | no | when we pulled it |
| `extra` | text (JSON) | yes | source-specific extras that don't fit spine |

**Constraints:**
- Primary key: `id`
- Indexes: `event_time`, `source`, `(latitude, longitude)` composite
- **No** unique constraint on `(source, source_record_id)` — blocking re-ingestion at the DB layer would violate append-only. Dedup is downstream.

**Immutable fields (locked at write, no updates ever):** `id`, `source`, `source_record_id`, `original_text`, `fetched_at`.

**Companion field semantics:**
- `time_precision`: how precisely we know when the event happened. If the source says "sometime in 1954," `event_time` might be `1954-06-15T12:00:00Z` (midpoint) with `time_precision = "year"`.
- `geocode_method`: how the lat/lon was arrived at. `source_provided` = source supplied coords directly. `mirror_geocoded` = upstream mirror geocoded from location text. `city_centroid` = we geocoded a city name to its centroid. `unknown` = we don't know.
- `geocode_confidence`: coarse trust level. Use with `location_uncertainty_km` when the source supports estimating a radius.

---

## Storage

SQLite, single file at `data/spine.db`. Zero-config, testable with `sqlite3` CLI, portable. Sufficient for hundreds of thousands of rows.

Do not add Parquet, DuckDB, or Postgres. Do not add a Docker layer. Do not add migrations tooling. Keep it a single SQLite file.

---

## Adapter: HF mirror (`cjc0013/Ufo_data_clustered`)

**Source:** Hugging Face dataset `cjc0013/Ufo_data_clustered`.

### Known limitations (accept as facts, do not re-verify)

- Content is almost entirely NUFORC-lineage. Blue Book and AARO are **absent** (confirmed by lack of any disposition field).
- Shape and duration columns present in raw NUFORC were **dropped** during cleaning. Do not attempt to surface them from this dataset. Future NUFORC-raw adapter will regenerate them.
- Local→UTC timestamp conversion is **unverified**. Treat `t_utc` as `time_precision = "hour"` at best.
- Derived astronomical sidecar columns (e.g. `moon_illum`, `moon_alt_deg`) depend on the tainted timestamp. Do not surface them. Store in `extra` if present, ignore otherwise.
- The ~327k row count likely includes duplicates across upstream mirror sources. This dataset does not dedupe. Neither do we.
- HDBSCAN `cluster_id` / `cluster_prob` reflect **text similarity only**, not event categories. Store in `extra` as-is; do not surface as spine fields.
- The Hugging Face dataset viewer is broken for this dataset (it renders an unrelated airports CSV). Do not use the viewer to verify content. Verify by loading the data programmatically.

### Field mapping

| HF field | Spine field | Companion field(s) |
|---|---|---|
| `uid` | `source_record_id` | — |
| `t_utc` | `event_time` | `time_precision = "hour"` |
| `lat` | `latitude` | `geocode_method = "mirror_geocoded"`, `geocode_confidence = "medium"` |
| `lon` | `longitude` | (same as above) |
| `text` | `original_text` | — |
| `src` | → `extra.original_src` | — (this dataset's own lineage tag, not our `source`) |
| all other fields | → `extra` JSON blob | — |

**Our `source` field for all these records:** constant string `hf_mirror_cjc0013`.

### Adapter contract

```python
def ingest_hf_mirror(raw_path: Path, store: SpineStore) -> IngestReport:
    """Read raw HF mirror file, emit canonical spine records via store.write().
    Returns report: read count, written count, skipped count, error count."""
```

The adapter **must not**:
- Query existing spine records
- Dedupe within the source or across sources
- Cross-reference other adapters or sources
- Mutate any field on a second run (a second run creates new spine ids for the same source records; dedup is a downstream operation)
- Fetch from the network — it reads from `data/raw/` only

### Fetch step (separate from adapter)

Use the `datasets` library to load `cjc0013/Ufo_data_clustered` and persist raw rows to `data/raw/hf_mirror_cjc0013.jsonl` **before** any adapter run. This separates "get data" from "canonicalize data" — the adapter reads from disk, so ingestion is reproducible without re-hitting HF.

The fetch step lives in `adapters/hf_mirror.py` or a small `Makefile` target, whichever is cleaner. Do not co-mingle fetch and ingest logic in the same function.

---

## Visualization

Static HTML page rendered by `viz/build.py`. Reads from `data/spine.db`, writes `viz/out/index.html`. To view: `python -m http.server 8000 --directory viz/out` and open in a browser (or scp to laptop).

**Page contents:**
1. Header: total record count, per-source breakdown table.
2. Leaflet map with clustered markers for all records with usable lat/lon. Marker popup shows: `event_time`, `source`, first 200 chars of `original_text`, `id`.
3. Chart.js temporal histogram: sightings per year.
4. Worked-example section: one hand-picked record rendered as a labeled JSON block showing every provenance and uncertainty field. Purpose: makes the discipline visible at a glance.

Leaflet and Chart.js via CDN, no build step, no server-side rendering at view time. If offline demo is needed later, vendor the JS files — but ship the CDN version by default.

---

## Test plan (each stage independently verifiable)

Run in order. Each command should succeed before moving to the next:

```bash
make schema
sqlite3 data/spine.db ".schema uap_spine"
# expect: DDL matches spine/schema.py

make fetch
ls -lh data/raw/hf_mirror_cjc0013.jsonl
# expect: file exists, non-trivial size

make ingest
sqlite3 data/spine.db "SELECT COUNT(*) FROM uap_spine;"
# expect: > 100000

sqlite3 data/spine.db "SELECT source, COUNT(*) FROM uap_spine GROUP BY source;"
# expect: one row, source = 'hf_mirror_cjc0013'

sqlite3 data/spine.db \
  "SELECT id, event_time, time_precision, source, source_record_id, geocode_method \
   FROM uap_spine LIMIT 1;"
# eyeball: provenance and uncertainty fields populated, not null where required

make viz
ls -la viz/out/index.html
# expect: file exists, > 10 KB

make test
# expect: all tests pass
```

**`tests/test_end_to_end.py` asserts:**
- Schema matches DDL exactly (column names, types, nullability, indexes).
- After ingestion, `original_text` is non-null for every row.
- After ingestion, `source` and `source_record_id` are non-null for every row.
- After ingestion, `fetched_at` parses as ISO8601 UTC for every row.
- After ingestion, `id` is unique across all rows.
- Rendered HTML file exists and contains the total record count in its body.

**`make all`** should chain `schema → fetch → ingest → viz → test`.

---

## Open forks — DO NOT resolve tonight

These are explicitly deferred. Note them briefly in the README so anyone reading the repo knows they're known-open, then move on.

1. **Repo name.** Placeholder: `uap-spine`. Real name deferred.
2. **Source #2 — NUFORC raw.** Will stress geocoding and timezone inference. Next checkpoint.
3. **Source #3 — Blue Book.** Will force the question of whether `disposition` gets promoted to spine or stays in `extra`. Current lean: `extra`.
4. **AARO / DoD PDFs.** Document-centric — will need a different pipeline shape. Later checkpoint.
5. **Cross-source identity resolution.** Will live as a downstream `event_identity` table, never as a spine mutation. Not now.
6. **Storage engine evolution.** SQLite forever until it hurts. Ignore.

---

## README the repo ships with

Short: what the project is, architecture in three sentences, how to run (`make all`), what's built vs. what's next, and a link back to this handoff doc as the design rationale.

Include:
- One-paragraph intro
- Architecture principles (three sentences summarizing the five above)
- Quickstart (`make all`)
- Current state (what Checkpoint 001 delivered)
- Open forks (the six above, one line each)
- `## Encountered` — empty section, populated if you hit surprises

---

## Final reminders

- If any HF field turns out to be named differently than described above, note it in `## Encountered` and use the actual name — don't invent mappings that don't match.
- If the `datasets` library has aarch64 issues, note it and fall back to direct HTTP download of the parquet files from the HF dataset repo.
- If ~327k rows takes an unreasonable time to ingest, note the timing but complete the run — do not truncate silently. Reasonable ingestion time on the Spark should be minutes, not hours.
- The visualization does not need to be pretty. It needs to load fast, show the four required elements, and be legible on a screen.

---

## Tooling

Use **`uv`** for environment and dependency management. Do not use plain `pip`, `poetry`, `pipenv`, or `conda`.

- Bootstrap with `uv init` (or hand-write `pyproject.toml` if simpler for this shape).
- Add each dep with `uv add <name>`; do not hand-edit `pyproject.toml` unless there's a reason `uv add` can't express.
- **Commit `uv.lock`.** The lockfile is the reproducibility artifact and is not optional.
- Makefile targets invoke `uv run python -m <module>` or `uv run <script>` rather than assuming a globally activated venv. Reason: this repo will be picked up across shell/tmux/mosh sessions where a venv may not be active, and `uv run` resolves the environment every time without ceremony.
- Do not add `.python-version` overrides unless the default `uv` picks doesn't work — if you do, note it in `## Encountered`.

**aarch64 caveat:** `uv` itself has aarch64 wheels and installs fine. `datasets` pulls in `pyarrow`, which has historically had aarch64 wheel gaps on some Python versions. If `uv add datasets` fails at the pyarrow step, do NOT thrash on wheel installs — note it in `## Encountered`, then either:
1. Pin an older `pyarrow` that has an aarch64 wheel for the current Python (`uv add "pyarrow<X.Y"`), or
2. Drop the `datasets` dependency and download the raw parquet files directly via `requests` from the HF dataset's file URLs. The adapter reads from `data/raw/` either way — the fetch mechanism is swappable.
